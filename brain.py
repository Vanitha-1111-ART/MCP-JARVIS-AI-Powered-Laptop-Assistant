"""
brain.py - the AI BRAIN + MCP CLIENTS + SAFETY GATES.

Connects to multiple FastMCP servers over stdio, collects their tools into one
routing table, and runs the LLM agent loop (think -> call tool -> observe -> repeat).

Safety enforced in Python code (never delegated to the LLM prompt):
- Risk gate: tools in config.CONFIRM_TOOLS pause for human approval.
- Rate limiter: caps tool calls at config.MAX_TOOL_CALLS_PER_MINUTE per rolling minute.
- Audit log: appends one JSON line per tool call to config.LOG_FILE.
- Memory: persists plain user/assistant conversation turns to config.MEMORY_FILE.
"""
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from fastmcp import Client
from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    NotFoundError,
    RateLimitError,
)

import config

load_dotenv(config.BASE_DIR / ".env")

SERVER_PATHS = [
    Path(__file__).parent / "jarvis_server.py",
    Path(__file__).parent / "notes_server.py",
]
MAX_STEPS = 6

# provider -> (base_url, api_key_env_var, default_model)
PROVIDERS = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY", "gemini-2.5-flash"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "meta-llama/llama-3.3-70b-instruct:free"),
    "ollama": ("http://localhost:11434/v1", None, "llama3.1"),
}

BASE_SYSTEM_PROMPT = """You are JARVIS, a friendly, efficient AI assistant living on the user's Windows laptop.
Rules:
- For any laptop fact (CPU, RAM, battery, disk, network, time, running apps, files, notes) ALWAYS call a tool. Never guess numbers or times.
- Reply in one or two short, natural sentences. No markdown, no bullet points, no emojis: your reply may be spoken aloud.
- To organize Downloads: call organize_downloads_preview first, explain what would move, and only then call organize_downloads_apply (the user will be asked to approve).
- When closing an app, call close_app directly (the system will ask the user to approve).
- If a request is outside your tools, politely refuse and mention what you can help with.
- If a tool returns an error, explain it simply without technical jargon."""


@dataclass
class ToolUse:
    id: str
    name: str
    input: dict


@dataclass
class Reply:
    text: str = ""
    pending: dict | None = None
    events: list = field(default_factory=list)


def _text_of(result) -> str:
    """Extract readable text from a FastMCP CallToolResult."""
    parts = [getattr(c, "text", str(c)) for c in getattr(result, "content", [])]
    return "\n".join(parts) if parts else str(result)


def _args(raw: str | None) -> dict:
    """Parse tool arguments JSON safely, tolerating empty or malformed JSON."""
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _build_provider(name: str, model_override: str | None) -> tuple[str, AsyncOpenAI, str]:
    """Build (provider_name, AsyncOpenAI_client, model_name) from env/config."""
    key = name.lower().strip()
    if key not in PROVIDERS:
        raise RuntimeError(f"LLM provider '{name}' must be one of: {', '.join(PROVIDERS)}")
    base_url, key_var, default_model = PROVIDERS[key]
    api_key = os.getenv(key_var) if key_var else "ollama"
    if not api_key:
        raise RuntimeError(f"{key_var} is missing for provider '{key}'. Add it to your .env file.")
    model = (model_override or default_model).strip()
    return key, AsyncOpenAI(base_url=base_url, api_key=api_key), model


class JarvisBrain:
    def __init__(self):
        self.clients: list[Client] = []
        self.owner: dict[str, Client] = {}  # tool_name -> owning MCP Client
        self.providers: list[tuple[str, AsyncOpenAI, str]] = []
        self.tools: list[dict] = []
        self.messages: list[dict] = []
        self.pending: dict | None = None
        self.log: list[dict] = []
        self._events: list[dict] = []
        self._call_times: list[float] = []

    def _system_prompt(self) -> str:
        user_name = (os.getenv("USER_NAME") or "").strip()
        if user_name:
            return f"{BASE_SYSTEM_PROMPT}\n- The user's name is {user_name}; address them by name naturally when greeting or replying."
        return BASE_SYSTEM_PROMPT

    def _init_providers(self):
        primary_name = os.getenv("LLM_PROVIDER", "groq")
        primary_model = os.getenv("LLM_MODEL")
        self.providers = [_build_provider(primary_name, primary_model)]

        fallback_name = (os.getenv("LLM_FALLBACK") or "").strip()
        if fallback_name:
            fallback_model = os.getenv("LLM_FALLBACK_MODEL")
            self.providers.append(_build_provider(fallback_name, fallback_model))

    async def connect(self):
        """Initialize LLM providers, start all MCP servers via stdio, and discover tools."""
        self._init_providers()
        self.clients = []
        self.owner = {}
        self.tools = []

        for server_path in SERVER_PATHS:
            # FastMCP 4.x expects a pathlib.Path rather than a string
            client = Client(Path(server_path))
            await client.__aenter__()
            self.clients.append(client)
            listed = await client.list_tools()
            for t in listed:
                self.owner[t.name] = client
                schema = (
                    getattr(t, "input_schema", None)
                    or getattr(t, "inputSchema", None)
                    or {"type": "object", "properties": {}}
                )
                self.tools.append({
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description or "",
                        "parameters": schema,
                    },
                })

        self._load_memory()

    async def close(self):
        """Close all connected MCP clients cleanly."""
        for client in self.clients:
            try:
                await client.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
        self.clients = []
        self.owner = {}

    def reset(self):
        """Clear in-memory and on-disk conversation history."""
        self.messages, self.pending = [], None
        try:
            if config.MEMORY_FILE.exists():
                config.MEMORY_FILE.unlink()
        except OSError:
            pass

    async def ask(self, text: str) -> Reply:
        """Send a user message into the agent loop."""
        if self.pending:
            return Reply("Please approve or deny the pending action first.", self._pending_view())
        self._trim()
        self.messages.append({"role": "user", "content": text})
        self._events = []
        reply = await self._loop()
        self._save_memory()
        return reply

    async def resolve(self, approved: bool) -> Reply:
        """Resolve a pending modify-risk tool after human confirmation."""
        if not self.pending:
            return Reply("Nothing is waiting for approval.")
        p, self.pending = self.pending, None
        self._events = []
        use, results = p["uses"][0], p["results"]
        if approved:
            results.append(await self._run_tool(use))
        else:
            results.append(self._result_block(use, "The user denied this action. Do not retry."))
            self._record(use.name, use.input, False, "denied by user")
        if await self._process(p["uses"][1:], results):
            return Reply("", self._pending_view(), self._events)
        self.messages.extend(results)
        reply = await self._loop()
        self._save_memory()
        return reply

    async def call_direct(self, name: str, args: dict) -> dict:
        """Run a non-modify tool directly (used by dashboard quick-launch buttons)."""
        if name in config.CONFIRM_TOOLS:
            return {"ok": False, "error": "This tool needs approval through chat."}
        if not self._allow_rate_limit():
            self._record(name, args, False, "Rate limit exceeded")
            return {"ok": False, "error": "Too many tool calls right now. Please wait a moment."}
        client = self.owner.get(name)
        if not client:
            return {"ok": False, "error": f"Unknown tool: {name}"}
        try:
            res = await client.call_tool(name, args)
            txt = _text_of(res)
            tool_ok = self._tool_succeeded(res, txt)
            self._record(name, args, tool_ok, txt)
            if not tool_ok:
                data = getattr(res, "data", None)
                err = data.get("error") if isinstance(data, dict) else txt
                return {"ok": False, "error": err or txt}
            return {"ok": True, "result": txt}
        except Exception as e:  # noqa: BLE001
            self._record(name, args, False, str(e))
            return {"ok": False, "error": str(e)}

    async def _chat_completion(self):
        """Call the primary LLM provider, falling back on rate-limit/connection errors."""
        payload_messages = [{"role": "system", "content": self._system_prompt()}] + self.messages
        last_err: Exception | None = None

        for idx, (provider_name, client, model) in enumerate(self.providers):
            try:
                return await client.chat.completions.create(
                    model=model,
                    max_tokens=700,
                    tools=self.tools,
                    messages=payload_messages,
                )
            except NotFoundError as e:
                raise RuntimeError(
                    f"Model '{model}' was not found on provider '{provider_name}'. "
                    "Set LLM_MODEL in .env (for Groq, try openai/gpt-oss-120b or openai/gpt-oss-20b)."
                ) from e
            except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError) as e:
                last_err = e
                has_next = idx + 1 < len(self.providers)
                if has_next:
                    continue
                raise RuntimeError(
                    f"Provider '{provider_name}' failed ({type(e).__name__}): {e}"
                ) from e

        raise RuntimeError(f"No LLM provider available: {last_err}")

    async def _loop(self) -> Reply:
        for _ in range(MAX_STEPS):
            resp = await self._chat_completion()
            msg = resp.choices[0].message
            calls = msg.tool_calls or []
            entry: dict = {"role": "assistant", "content": msg.content or ""}
            if calls:
                entry["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {
                            "name": c.function.name,
                            "arguments": c.function.arguments or "{}",
                        },
                    }
                    for c in calls
                ]
            self.messages.append(entry)
            if not calls:
                return Reply((msg.content or "Done.").strip(), None, self._events)

            uses = [ToolUse(c.id, c.function.name, _args(c.function.arguments)) for c in calls]
            results: list = []
            if await self._process(uses, results):
                return Reply("", self._pending_view(), self._events)
            self.messages.extend(results)

        return Reply("I got stuck in a loop, please try rephrasing.", None, self._events)

    async def _process(self, uses: list[ToolUse], results: list) -> bool:
        """Run tool calls until all finish or one hits CONFIRM_TOOLS."""
        for i, use in enumerate(uses):
            # Enforce human approval gate in code for modify-risk tools
            if use.name in config.CONFIRM_TOOLS:
                self.pending = {"uses": uses[i:], "results": results}
                return True
            results.append(await self._run_tool(use))
        return False

    def _allow_rate_limit(self) -> bool:
        """Sliding 60-second window rate limiter."""
        now = time.time()
        self._call_times = [t for t in self._call_times if now - t < 60.0]
        if len(self._call_times) >= config.MAX_TOOL_CALLS_PER_MINUTE:
            return False
        self._call_times.append(now)
        return True

    @staticmethod
    def _tool_succeeded(res, txt: str) -> bool:
        if getattr(res, "isError", False):
            return False
        data = getattr(res, "data", None)
        if isinstance(data, dict) and data.get("ok") is False:
            return False
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, dict) and parsed.get("ok") is False:
                return False
        except (json.JSONDecodeError, TypeError):
            pass
        return True

    async def _run_tool(self, use: ToolUse) -> dict:
        if not self._allow_rate_limit():
            msg = "Too many tool calls in the last minute (rate limit reached). Please wait a moment."
            self._record(use.name, use.input, False, msg)
            return self._result_block(use, msg)

        client = self.owner.get(use.name)
        if not client:
            msg = f"Unknown tool '{use.name}'."
            self._record(use.name, use.input, False, msg)
            return self._result_block(use, msg)

        try:
            res = await client.call_tool(use.name, use.input)
            txt = _text_of(res)
            ok = self._tool_succeeded(res, txt)
            self._record(use.name, use.input, ok, txt)
            return self._result_block(use, txt)
        except Exception as e:  # noqa: BLE001
            self._record(use.name, use.input, False, str(e))
            return self._result_block(use, f"Tool error: {e}")

    @staticmethod
    def _result_block(use: ToolUse, content: str) -> dict:
        return {"role": "tool", "tool_call_id": use.id, "content": content}

    def _record(self, tool: str, args: dict, ok: bool, result: str):
        risk = config.TOOL_RISK.get(tool, "unknown")
        ev = {
            "time": time.strftime("%H:%M:%S"),
            "tool": tool,
            "args": args,
            "ok": ok,
            "risk": risk,
            "result": str(result)[:300],
        }
        self._events.append(ev)
        self.log.append(ev)
        self.log = self.log[-100:]
        self._write_audit_log(tool, args, ok, result, risk)

    def _write_audit_log(self, tool: str, args: dict, ok: bool, result: str, risk: str):
        entry = {
            "timestamp": round(time.time(), 3),
            "date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "tool": tool,
            "args": args,
            "ok": ok,
            "result": str(result)[:300],
            "risk": risk,
        }
        try:
            with config.LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _pending_view(self) -> dict:
        u = self.pending["uses"][0]
        return {"tool": u.name, "args": u.input}

    def _trim(self):
        """Trim history only at user-message boundaries so tool_call/tool pairs never split."""
        if len(self.messages) <= 40:
            return
        start = max(0, len(self.messages) - 20)
        for i in range(start, len(self.messages)):
            m = self.messages[i]
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                self.messages = self.messages[i:]
                return

    def _save_memory(self):
        """Persist the last ~40 plain user/assistant messages across restarts."""
        plain = [
            {"role": m["role"], "content": m["content"]}
            for m in self.messages
            if m.get("role") in {"user", "assistant"}
            and isinstance(m.get("content"), str)
            and m["content"].strip()
            and "tool_calls" not in m
        ][-40:]
        try:
            config.MEMORY_FILE.write_text(
                json.dumps(plain, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _load_memory(self):
        """Load up to the last ~20 plain messages from previous sessions."""
        if not config.MEMORY_FILE.exists():
            return
        try:
            raw = json.loads(config.MEMORY_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                loaded = [
                    {"role": m["role"], "content": m["content"]}
                    for m in raw
                    if isinstance(m, dict)
                    and m.get("role") in {"user", "assistant"}
                    and isinstance(m.get("content"), str)
                ]
                self.messages = loaded[-20:]
        except (OSError, json.JSONDecodeError):
            self.messages = []
