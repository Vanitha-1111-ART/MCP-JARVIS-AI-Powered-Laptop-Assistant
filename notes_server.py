"""
notes_server.py - MCP server #2 ("JARVIS Notes").

A separate MCP server dedicated to saving and reading short user notes in
jarvis_notes.txt, proving JARVIS can orchestrate multiple MCP servers.

IMPORTANT: Never use print() here — stdout is the stdio MCP protocol wire.
"""
from datetime import datetime

from fastmcp import FastMCP

import config

mcp = FastMCP("JARVIS Notes")


@mcp.tool()
def save_note(text: str) -> dict:
    """Save a short personal note or reminder (e.g. 'my exam is on Friday')."""
    # Collapse newlines and extra whitespace so every note stays one clean line
    clean = " ".join((text or "").split())[:500]
    if not clean:
        return {"ok": False, "error": "Note text cannot be empty."}
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"{timestamp} | {clean}"
    try:
        config.NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
        with config.NOTES_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        return {"ok": True, "saved": line}
    except OSError as e:
        return {"ok": False, "error": f"Could not save note: {e}"}


@mcp.tool()
def read_notes(limit: int = 10) -> dict:
    """Read back the most recent saved notes (limit 1-50)."""
    cap = max(1, min(int(limit), 50))
    if not config.NOTES_FILE.exists():
        return {"ok": True, "count": 0, "notes": []}
    try:
        lines = [
            line.strip()
            for line in config.NOTES_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        recent = lines[-cap:]
        return {"ok": True, "count": len(recent), "notes": recent}
    except OSError as e:
        return {"ok": False, "error": f"Could not read notes: {e}"}


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
