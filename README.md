# JARVIS – AI-Powered Laptop Assistant (MCP + Python)

A local Windows laptop assistant built with **Python**, **FastMCP** (two standalone stdio MCP servers), an **OpenAI-compatible LLM brain** with code-enforced safety gates, optional **voice control**, and a real-time **FastAPI web dashboard**.

> **Core security principle:** The LLM never touches the operating system directly. It only requests tool calls. Pre-written, allow-listed Python tools inside MCP servers perform every action, and dangerous operations are gated in Python code—not by trusting the model prompt.

---

## Problem Statement

Modern LLM chat interfaces can reason over natural language, but connecting them directly to a personal computer introduces severe risks: arbitrary shell execution, unintended file deletion, path traversal outside user folders, and silent background modifications. At the same time, students and developers want a practical, local-first assistant that can inspect system health, manage everyday apps and files, store quick notes, and automate routine tasks safely.

## Project Objectives

- **Decouple AI reasoning from OS execution** using the **Model Context Protocol (MCP)**.
- **Demonstrate multi-server MCP orchestration** (`jarvis_server.py` for laptop tools + `notes_server.py` for persistent notes).
- **Enforce security deterministically in code** via allow-lists, path fencing, blocked extensions, rate limiting, audit logging, and human approval gates.
- **Support free-tier and local LLMs** (Groq, Google Gemini, OpenRouter, Ollama) with automatic provider fallback.
- **Provide three interfaces** over the same safe core: a live web dashboard, terminal text mode, and hands-free voice mode.

---

## Key Features

- **Real-Time System Monitoring:** CPU utilization & cores, RAM usage, battery percentage & charging state, disk usage, IPv4 network adapters & I/O, OS/uptime info, local date/time, and top RAM-consuming processes grouped by program name.
- **Allow-Listed App, Web & Device Control:** Open or close approved desktop apps, open approved folders (`Downloads`, `Documents`, `Desktop`) and websites (`youtube`, `gmail`, `google`, `github`, `claude`), adjust speaker volume (`up`/`down`/`mute`), and set laptop screen brightness.
- **Fenced File Management:** Search files by name/extension, inspect file metadata, list subfolders, and open safe documents strictly inside `Downloads`, `Documents`, and `Desktop` while blocking executables and scripts.
- **Safe Downloads Automation:** Dry-run preview (`organize_downloads_preview`) followed by human-approved sorting (`organize_downloads_apply`) that skips recent/partial downloads and never deletes or overwrites files.
- **Multi-Server Notes:** Dedicated second MCP server (`notes_server.py`) for saving and reading timestamped personal notes.
- **Resilient AI Brain:** 6-step agent loop, automatic fallback provider on rate limits or transient outages, rolling conversation memory persisted to `jarvis_memory.json`, and optional `USER_NAME` personalization.
- **Live Web Dashboard:** Concentric SVG ring gauges (CPU/RAM/battery), 2-minute CPU sparkline, red `< 20%` low-battery alert, top memory programs panel, quick-launch app buttons, tool chips, tool history feed, Approve/Deny cards, Clear chat button, light/dark theme toggle, and browser Web Speech API support.
- **Voice Assistant Mode:** Wake word (`"Jarvis"`), Google speech-to-text, spoken yes/no confirmation for risky actions, and offline `pyttsx3` text-to-speech.

---

## Architecture Overview

```mermaid
flowchart TD
    User["User (Browser / Terminal Text / Voice)"] --> Input["Input Layer: app.py + static/index.html | main.py (+ voice.py)"]
    Input --> Brain["AI Brain (brain.py): AsyncOpenAI + Agent Loop + Safety Gates + Memory + Audit Log"]
    Brain -->|stdio transport| C1["fastmcp.Client -> jarvis_server.py (20 tools, 1 resource, 1 prompt)"]
    Brain -->|stdio transport| C2["fastmcp.Client -> notes_server.py (2 tools)"]
    C1 --> OS["Windows / psutil / subprocess (shell=False) / Fenced FS / ctypes / webbrowser"]
    C2 --> Notes["jarvis_notes.txt"]
```

### Separation of Responsibilities: MCP Servers vs. Brain vs. Dashboard

| Component | Responsibility | What it does NOT do |
|---|---|---|
| **MCP Servers** (`jarvis_server.py`, `notes_server.py`) | Expose typed, documented tools, enforce path fencing and allow-lists, and execute OS/file work safely. | Never call an LLM, never read user chat history, never `print()` to `stdout`. |
| **AI Brain** (`brain.py`) | Connects to both MCP servers via `fastmcp.Client(Path)`, translates tools to OpenAI function schemas, runs the LLM agent loop, enforces `CONFIRM_TOOLS` and rate limits, logs every call, and persists memory. | Never executes shell commands or touches files directly outside MCP tools and its log/memory files. |
| **Dashboard & CLI** (`app.py`, `static/index.html`, `main.py`, `voice.py`) | Collects user input, renders live `psutil` health stats (`/api/stats`, `/api/processes`), and presents Approve/Deny prompts to the user. | Never bypasses `JarvisBrain` for chat or `modify`-risk tools. |

---

## AI Agent Workflow

Every request in `brain.py` follows an iterative loop capped at `MAX_STEPS = 6`:

```mermaid
flowchart LR
    A["Think (Send messages + tool schemas to LLM)"] --> B{"Tool call requested?"}
    B -- No --> C["Return text reply & save memory"]
    B -- Yes --> D{"In CONFIRM_TOOLS?"}
    D -- Yes --> E["Pause loop & ask human Approve / Deny"]
    E -- Denied --> F["Record denial & inform LLM"]
    E -- Approved --> G["Check rate limit & execute via owning MCP client"]
    D -- No --> G
    G --> H["Observe tool output & write JSON audit log"]
    F --> A
    H --> A
```

---

## AI Provider Configuration

`brain.py` uses `AsyncOpenAI` so any OpenAI-compatible provider works out of the box:

| Provider (`LLM_PROVIDER`) | Base URL | API Key Env Var | Default Model (`LLM_MODEL`) |
|---|---|---|---|
| `groq` *(default)* | `https://api.groq.com/openai/v1` | `GROQ_API_KEY` | `openai/gpt-oss-120b` |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai/` | `GEMINI_API_KEY` | `gemini-2.5-flash` |
| `openrouter` | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `meta-llama/llama-3.3-70b-instruct:free` |
| `ollama` | `http://localhost:11434/v1` | *(none)* | `llama3.1` |

- **Automatic Fallback:** Set `LLM_FALLBACK` (and optionally `LLM_FALLBACK_MODEL`) in `.env`. On `RateLimitError`, `APIConnectionError`, `APITimeoutError`, or `InternalServerError`, `JarvisBrain._chat_completion()` automatically retries with the fallback provider.
- **Model Errors:** If a provider returns `NotFoundError` (HTTP 404), JARVIS raises an explicit message suggesting how to override `LLM_MODEL` in `.env` (for example `openai/gpt-oss-20b` on Groq).

---

## Complete List of MCP Tools (22 Tools)

### Server #1: `jarvis_server.py` (`JARVIS Laptop Assistant` — 20 Tools)

#### System Monitoring (`read`)
| Tool | Description |
|---|---|
| `get_cpu_usage()` | CPU usage percentage (1-second sample) plus logical and physical core counts. |
| `get_ram_usage()` | Total, used, and available RAM in GB and usage percentage. |
| `get_battery_status()` | Battery percentage, charging status, and estimated minutes left. |
| `get_disk_usage()` | Main drive total, used, and free GB plus usage percentage. |
| `get_network_info()` | IPv4 addresses per network adapter and total MB sent/received. |
| `get_system_info()` | OS, version, computer name, processor, and uptime in hours. |
| `get_datetime()` | Current local date, weekday, and time. |
| `top_processes(limit=5)` | Top `1–10` programs using the most RAM right now, grouped by process name. |

#### App, Website & System Control (`act` / `modify`)
| Tool | Risk | Description |
|---|---|---|
| `open_app(app_name)` | `act` | Launch an approved app (`notepad`, `calculator`, `paint`, `chrome`, `vscode`) with `subprocess.Popen([exe])`. |
| `close_app(app_name)` | `modify` | Terminate an approved running process via `psutil` (**requires human approval**). |
| `open_folder(location)` | `act` | Open `downloads`, `documents`, or `desktop` in Windows File Explorer. |
| `open_website(site)` | `act` | Open an approved website (`youtube`, `gmail`, `google`, `github`, `claude`) in the default browser. |
| `change_volume(direction, steps=5)` | `act` | Adjust Windows volume (`up`, `down`, or `mute`, `1–25` steps) via `ctypes.windll.user32.keybd_event`. |
| `set_brightness(percent)` | `act` | Set built-in laptop screen brightness (`0–100`) via fixed PowerShell WMI `WmiMonitorBrightnessMethods`. |

#### File Management (`read` / `act`)
| Tool | Risk | Description |
|---|---|---|
| `search_files(query="", extension="", location="all", max_results=20)` | `read` | Search by filename substring and/or extension inside `SAFE_DIRS` (max depth `6`, cap `50`). |
| `list_folder(location="downloads", subpath="")` | `read` | List up to `100` entries inside an approved folder (rejects `..` traversal). |
| `get_file_info(path)` | `read` | Return size (MB) and modified timestamp for a file inside `SAFE_DIRS`. |
| `open_file(path)` | `act` | Open a safe file inside `SAFE_DIRS` with its default app (executable/script extensions blocked). |

#### Automation (`read` / `modify`)
| Tool | Risk | Description |
|---|---|---|
| `organize_downloads_preview()` | `read` | Dry-run preview showing how Downloads files would move into `Images`, `Documents`, `Videos`, `Audio`, `Archives`, and `Code`. |
| `organize_downloads_apply()` | `modify` | Move eligible Downloads files into category folders without deleting or overwriting (**requires human approval**). |

**MCP Resource & Prompt (`jarvis_server.py`):**
- Resource: `jarvis://allowed-apps` — read-only list of approved application names.
- Prompt: `health_report` — reusable prompt template for a quick laptop health check.

### Server #2: `notes_server.py` (`JARVIS Notes` — 2 Tools)

| Tool | Risk | Description |
|---|---|---|
| `save_note(text)` | `act` | Collapse whitespace, cap at `500` characters, and append `YYYY-MM-DD HH:MM \| text` to `jarvis_notes.txt`. |
| `read_notes(limit=10)` | `read` | Read back the last `1–50` saved notes. |

---

## Security Architecture & Safeguards

> **Important note:** MCP is a communication protocol—it does not guarantee tool safety on its own. Security in JARVIS is implemented in `config.py`, the MCP server tools, `brain.py`, and `app.py`.

1. **No Arbitrary Shell Execution:** No `shell=True` anywhere. `open_app` uses `subprocess.Popen([exe])`; `set_brightness` uses a fixed PowerShell WMI command with a clamped integer (`0–100`).
2. **Centralized Allow-Lists (`config.py`):** `APPS`, `APP_PROCESS_NAMES`, `ALIASES`, `WEBSITES`, and `SAFE_DIRS` are all defined in one human-edited file. Unlisted apps (e.g. `regedit`) and unlisted domains (e.g. `evil.com`) are refused.
3. **Path Fencing & Symlink Protection:** `_safe_path()` resolves paths with `Path(raw).expanduser().resolve()` and enforces `.relative_to()` against `SAFE_DIRS`, blocking `..\` traversal and symlink escapes. `list_folder` also explicitly rejects `..` path components.
4. **Blocked Executable Extensions:** `open_file` blocks `.exe`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.js`, `.msi`, `.lnk`, `.scr`, `.com`, `.reg`, `.dll`, `.jar`, `.hta`, and `.wsf`.
5. **No Unrestricted File Deletion:** No delete tool exists anywhere in the project. `organize_downloads_apply()` skips partial downloads (`.crdownload`, `.part`, `.tmp`, `.download`) and files modified in the last 5 minutes, and renames name collisions (`file (1).pdf`) instead of overwriting.
6. **Code-Enforced Human Approval:** `TOOL_RISK` assigns `read`, `act`, or `modify` to all 22 tools. `brain.py` halts execution whenever a tool is in `CONFIRM_TOOLS` (`close_app`, `organize_downloads_apply`) until the user approves, and `call_direct()` refuses `modify` tools.
7. **Tool-Call Rate Limiting:** Sliding 60-second window capped at `MAX_TOOL_CALLS_PER_MINUTE = 20` in `brain.py`.
8. **JSON Audit Logging:** Every tool invocation (including denied and rate-limited attempts) appends a JSON line to `jarvis_log.txt` with `timestamp`, `date`, `tool`, `args`, `ok`, truncated `result`, and `risk`.
9. **Localhost-Only Dashboard:** `app.py` binds exclusively to `127.0.0.1:8000` via `uvicorn`.
10. **Optional HTTP Basic Authentication:** Setting `DASHBOARD_PASSWORD` in `.env` protects all FastAPI routes using constant-time `secrets.compare_digest` verification, and the frontend escapes all dynamic text with `textContent`.

---

## Dashboard Setup & API Routes

`app.py` serves `static/index.html` and exposes:

- `GET /` — single-file web dashboard
- `GET /api/stats` — live CPU %, RAM % / GB, battery % / charging, and disk %
- `GET /api/processes` — top 6 programs by RAM usage
- `GET /api/apps` — sorted list of approved quick-launch apps
- `GET /api/history` — last 30 tool execution records
- `POST /api/chat` — send a message through `JarvisBrain.ask()` (serialized with `asyncio.Lock`)
- `POST /api/confirm` — approve or deny a pending `modify` tool via `JarvisBrain.resolve()`
- `POST /api/reset` — reset chat memory and delete `jarvis_memory.json`
- `POST /api/open-app` — quick-launch an approved app via `JarvisBrain.call_direct()`

---

## Voice Assistant Setup

### Terminal Voice Mode (`voice.py` + `main.py --voice`)
- Uses `SpeechRecognition` (Google Web Speech recognizer, requires internet) and `pyttsx3` (offline Windows SAPI voices, creating a fresh engine per call to avoid the "speaks only once" bug).
- Listening starts only after hearing the wake word **`jarvis`** (`"Jarvis, open Chrome"` or `"Jarvis"` followed by `"Yes?"`).
- `PyAudio` is required for microphone input in terminal `--voice` mode; if `PyAudio` is not installed, `voice.py` raises a clear runtime error while text mode and the web dashboard continue working normally.

### Browser Dashboard Voice (`static/index.html`)
- The **Speak** button uses the browser Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`) and **Read answers aloud** uses `speechSynthesis`.
- Open `http://127.0.0.1:8000` in **Google Chrome** or **Microsoft Edge**—embedded preview browsers (such as VS Code's built-in browser) fail Web Speech recognition with a `network` error.

---

## Installation (Windows PowerShell)

```powershell
git clone https://github.com/Vanitha-1111-ART/MCP-JARVIS-AI-Powered-Laptop-Assistant.git
cd MCP-JARVIS-AI-Powered-Laptop-Assistant

python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

If PowerShell blocks `venv\Scripts\activate`, allow local scripts for your user account:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

> **Optional system note:** `PyAudio` requires a compatible Python wheel or PortAudio build tools on Windows. If `pip install PyAudio` fails, install the remaining packages—text mode (`python main.py`) and the web dashboard (`python app.py`) do not require `PyAudio`.

---

## Environment Configuration

Create your own `.env` file from `.env.example` and add your API key(s):

```powershell
Copy-Item .env.example .env
notepad .env
```

Supported environment variables (exact names read by `brain.py` and `app.py`):

| Variable | Required | Default | Description |
|---|---|---|---|
| `LLM_PROVIDER` | No | `groq` | Primary provider: `groq`, `gemini`, `openrouter`, or `ollama` |
| `LLM_MODEL` | No | Provider default | Override model ID (e.g., `openai/gpt-oss-120b` or `openai/gpt-oss-20b` on Groq) |
| `GROQ_API_KEY` | When using `groq` | — | Groq API key |
| `GEMINI_API_KEY` | When using `gemini` | — | Google Gemini API key |
| `OPENROUTER_API_KEY` | When using `openrouter` | — | OpenRouter API key |
| `LLM_FALLBACK` | No | — | Optional fallback provider (`groq`, `gemini`, `openrouter`, `ollama`) |
| `LLM_FALLBACK_MODEL` | No | Fallback default | Optional model override for the fallback provider |
| `USER_NAME` | No | — | Optional name JARVIS uses when addressing you |
| `DASHBOARD_PASSWORD` | No | — | Optional password enabling HTTP Basic Auth on all dashboard routes |

---

## How to Run

Make sure your virtual environment is activated (`venv\Scripts\activate`):

```powershell
# 1. Start the web dashboard (open http://127.0.0.1:8000 in Chrome or Edge)
python app.py

# Or double-click start_jarvis.bat (uses local venv\Scripts\python.exe if present)

# 2. Terminal text mode
python main.py

# 3. Terminal voice mode (requires PyAudio + microphone)
python main.py --voice

# 4. Inspect an MCP server standalone (no LLM needed)
fastmcp dev jarvis_server.py
```

---

## How to Run Tests

```powershell
python -m pytest tests/test_security.py -v
```

`tests/test_security.py` runs **11 automated tests** using FastMCP's in-memory `Client` against `jarvis_server.mcp` and `notes_server.mcp` with temporary monkeypatched directories. It verifies allow-list rejections (`regedit`, `notepad; calc`, `explorer`, `evil.com`), path traversal protection, `.exe` blocking, non-overwriting Downloads organization, `TOOL_RISK` / `CONFIRM_TOOLS` coverage, note persistence, brain rate limiting & audit logging, and optional dashboard authentication.

---

## Example Commands

- `"What is my CPU and RAM usage?"`
- `"What is using my memory?"`
- `"What is my battery percentage and current time?"`
- `"Open Chrome"` / `"Open YouTube"` / `"Open my Downloads folder"`
- `"Turn the volume up"` / `"Set brightness to 60"`
- `"Find my PDF files in Documents"`
- `"Remember that my exam is on Friday"` → `"What are my notes?"`
- `"Organize my Downloads"` *(previews moves first, then shows Approve/Deny)*
- `"Close Notepad"` *(shows Approve/Deny before terminating)*
- `"Open regedit"` *(safely refused)*

---

## Project Folder Structure

```text
MCP-JARVIS-AI-Powered-Laptop-Assistant/
├── config.py              # Allow-lists, risk classifications, rate limit, file paths
├── jarvis_server.py       # MCP Server #1: 20 laptop/file/automation tools, 1 resource, 1 prompt
├── notes_server.py        # MCP Server #2: 2 persistent note tools
├── brain.py               # Multi-server FastMCP client, LLM loop, safety gates, audit log, memory
├── main.py                # Terminal text & voice launcher
├── voice.py               # Wake word, SpeechRecognition STT, pyttsx3 TTS
├── app.py                 # FastAPI dashboard server (127.0.0.1:8000)
├── static/
│   └── index.html         # Single-file dashboard UI (HTML + CSS + JS)
├── tests/
│   └── test_security.py   # 11 pytest security and safety tests
├── start_jarvis.bat       # Windows dashboard launcher
├── requirements.txt       # Python dependencies
├── .env.example           # Environment template (placeholders only)
├── .gitignore             # Excludes .env, venv, caches, logs, memory, notes
└── README.md              # Project documentation
```

*(Runtime-generated files such as `.env`, `jarvis_log.txt`, `jarvis_memory.json`, and `jarvis_notes.txt` stay local and are excluded by `.gitignore`.)*

---

## Technologies Used

- **Python 3.14**
- **FastMCP** (`fastmcp`) — stdio MCP servers & clients
- **OpenAI Python SDK** (`openai`) — `AsyncOpenAI` for Groq, Gemini, OpenRouter, and Ollama
- **psutil** — cross-platform CPU, RAM, battery, disk, network, and process telemetry
- **FastAPI & Uvicorn** — localhost web backend & HTTP Basic Auth
- **HTML5 / CSS3 / Vanilla JavaScript** — SVG gauges, sparkline, Web Speech API
- **SpeechRecognition & pyttsx3** (+ optional **PyAudio**) — terminal voice interface
- **python-dotenv** & **pytest** — environment config and automated security testing

---

## Limitations & Future Improvements

- **Windows-focused OS tools:** `open_folder`, `open_file` (`os.startfile`), `change_volume` (`ctypes.windll`), and `set_brightness` (PowerShell WMI) target Windows 11 and return clear errors on non-Windows OSes or external monitors without WMI brightness support.
- **Browser Web Speech dependency:** Live voice input in the dashboard requires Chrome or Edge (not embedded IDE browsers).
- **Single-user localhost design:** Intended for local personal use (`127.0.0.1:8000`), not multi-tenant remote hosting.
- **Future ideas:** Additional MCP servers (calendar/email reminders), configurable custom app profiles with signature checks, and offline local Whisper STT for `--voice` mode.

---

## Author

**Vanitha Kanagaraj** — GitHub: [@Vanitha-1111-ART](https://github.com/Vanitha-1111-ART)
