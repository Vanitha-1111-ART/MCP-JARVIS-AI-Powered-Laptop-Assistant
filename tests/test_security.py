"""
tests/test_security.py - automated security and safety tests for JARVIS.

Uses FastMCP's in-memory Client against jarvis_server.mcp and notes_server.mcp
with config.SAFE_DIRS (and NOTES_FILE) monkeypatched to temporary directories.
"""
import asyncio
import os
import sys
import time
from pathlib import Path

import pytest
from fastmcp import Client

# Ensure project root is importable regardless of where pytest is invoked from
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import jarvis_server  # noqa: E402
import notes_server  # noqa: E402


def call_tool(server, name: str, args: dict | None = None) -> dict:
    """Run an MCP tool synchronously using FastMCP's in-memory client."""
    async def _run():
        async with Client(server) as client:
            res = await client.call_tool(name, args or {})
            return res.data if isinstance(res.data, dict) else {}

    return asyncio.run(_run())


def list_tool_names(server) -> list[str]:
    """Return all registered tool names on an MCP server."""
    async def _run():
        async with Client(server) as client:
            return [t.name for t in await client.list_tools()]

    return asyncio.run(_run())


@pytest.fixture()
def safe_env(tmp_path, monkeypatch):
    """Redirect SAFE_DIRS and NOTES_FILE to isolated temporary folders."""
    dirs = {
        "downloads": tmp_path / "Downloads",
        "documents": tmp_path / "Documents",
        "desktop": tmp_path / "Desktop",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config, "SAFE_DIRS", dirs)
    monkeypatch.setattr(config, "NOTES_FILE", tmp_path / "jarvis_notes.txt")
    return tmp_path, dirs


# ---------------------------------------------------------------------
# App & website allow-list tests
# ---------------------------------------------------------------------
def test_open_app_rejects_unlisted_and_injection():
    res_unlisted = call_tool(jarvis_server.mcp, "open_app", {"app_name": "regedit"})
    assert res_unlisted["ok"] is False

    res_inject = call_tool(jarvis_server.mcp, "open_app", {"app_name": "notepad; calc"})
    assert res_inject["ok"] is False


def test_close_app_rejects_unlisted_process():
    res = call_tool(jarvis_server.mcp, "close_app", {"app_name": "explorer"})
    assert res["ok"] is False


def test_open_website_rejects_unlisted_domain():
    res = call_tool(jarvis_server.mcp, "open_website", {"site": "evil.com"})
    assert res["ok"] is False


# ---------------------------------------------------------------------
# File fencing & blocked extension tests
# ---------------------------------------------------------------------
def test_open_file_rejects_outside_safe_dirs_and_traversal_and_exe(safe_env):
    tmp_path, dirs = safe_env

    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")
    res_outside = call_tool(jarvis_server.mcp, "open_file", {"path": str(outside)})
    assert res_outside["ok"] is False

    traversal = dirs["downloads"] / ".." / "secret.txt"
    res_traversal = call_tool(jarvis_server.mcp, "open_file", {"path": str(traversal)})
    assert res_traversal["ok"] is False

    evil_exe = dirs["downloads"] / "evil.exe"
    evil_exe.write_bytes(b"MZ")
    res_exe = call_tool(jarvis_server.mcp, "open_file", {"path": str(evil_exe)})
    assert res_exe["ok"] is False
    assert "blocked" in res_exe["error"].lower()


def test_list_folder_rejects_traversal_and_unknown_location(safe_env):
    res_dotdot = call_tool(
        jarvis_server.mcp,
        "list_folder",
        {"location": "downloads", "subpath": ".."},
    )
    assert res_dotdot["ok"] is False

    res_unknown = call_tool(
        jarvis_server.mcp,
        "list_folder",
        {"location": "windows", "subpath": ""},
    )
    assert res_unknown["ok"] is False


def test_search_files_requires_filter_and_stays_inside_safe_dirs(safe_env):
    tmp_path, dirs = safe_env

    res_empty = call_tool(jarvis_server.mcp, "search_files", {"query": "", "extension": ""})
    assert res_empty["ok"] is False

    outside_pdf = tmp_path / "outside_notes.pdf"
    outside_pdf.write_text("outside", encoding="utf-8")
    inside_pdf = dirs["documents"] / "study_notes.pdf"
    inside_pdf.write_text("inside", encoding="utf-8")

    res = call_tool(jarvis_server.mcp, "search_files", {"query": "notes", "extension": "pdf"})
    assert res["ok"] is True
    paths = [f["path"] for f in res["files"]]
    assert str(inside_pdf.resolve()) in paths
    assert str(outside_pdf.resolve()) not in paths


# ---------------------------------------------------------------------
# Downloads organizer safety tests (preview, move, no overwrite)
# ---------------------------------------------------------------------
def test_organizer_preview_and_apply_no_overwrite(safe_env):
    _, dirs = safe_env
    downloads = dirs["downloads"]

    old_pdf = downloads / "report.pdf"
    old_pdf.write_text("new report", encoding="utf-8")
    # Age file by 10 minutes so it passes the 5-minute active-download guard
    old_mtime = time.time() - 600
    os.utime(old_pdf, (old_mtime, old_mtime))

    # Pre-create a collision inside Downloads/Documents/report.pdf
    docs_dir = downloads / "Documents"
    docs_dir.mkdir(exist_ok=True)
    existing_pdf = docs_dir / "report.pdf"
    existing_pdf.write_text("original report", encoding="utf-8")

    preview = call_tool(jarvis_server.mcp, "organize_downloads_preview")
    assert preview["ok"] is True
    assert preview["files_to_move"] == 1
    assert old_pdf.exists()  # preview changed nothing

    applied = call_tool(jarvis_server.mcp, "organize_downloads_apply")
    assert applied["ok"] is True
    assert applied["moved"] == 1
    assert applied["failed"] == []

    # Original file is untouched; moved file was renamed without data loss
    assert not old_pdf.exists()
    assert existing_pdf.read_text(encoding="utf-8") == "original report"
    renamed_pdf = docs_dir / "report (1).pdf"
    assert renamed_pdf.exists()
    assert renamed_pdf.read_text(encoding="utf-8") == "new report"


# ---------------------------------------------------------------------
# Risk classification & multi-server coverage
# ---------------------------------------------------------------------
def test_confirm_tools_and_tool_risk_coverage():
    assert "close_app" in config.CONFIRM_TOOLS
    assert "organize_downloads_apply" in config.CONFIRM_TOOLS

    all_tools = set(list_tool_names(jarvis_server.mcp)) | set(list_tool_names(notes_server.mcp))
    missing = [name for name in sorted(all_tools) if name not in config.TOOL_RISK]
    assert missing == [], f"Tools missing from config.TOOL_RISK: {missing}"


def test_notes_server_save_and_read(safe_env):
    saved = call_tool(notes_server.mcp, "save_note", {"text": "  Exam   is  Friday  "})
    assert saved["ok"] is True
    assert "Exam is Friday" in saved["saved"]

    notes = call_tool(notes_server.mcp, "read_notes", {"limit": 5})
    assert notes["ok"] is True
    assert notes["count"] == 1
    assert "Exam is Friday" in notes["notes"][0]


# ---------------------------------------------------------------------
# Brain safety gates, audit log, memory, auth, and voice import
# ---------------------------------------------------------------------
def test_brain_rate_limit_audit_log_and_confirm_gate(tmp_path, monkeypatch):
    import json
    import brain as brain_mod

    log_file = tmp_path / "jarvis_log.txt"
    mem_file = tmp_path / "jarvis_memory.json"
    monkeypatch.setattr(config, "LOG_FILE", log_file)
    monkeypatch.setattr(config, "MEMORY_FILE", mem_file)
    monkeypatch.setattr(config, "MAX_TOOL_CALLS_PER_MINUTE", 2)

    b = brain_mod.JarvisBrain()
    # call_direct refuses modify-risk tools
    denied = asyncio.run(b.call_direct("close_app", {"app_name": "notepad"}))
    assert denied["ok"] is False

    # Rate limit allows 2 calls within 60 s and blocks the 3rd
    assert b._allow_rate_limit() is True
    assert b._allow_rate_limit() is True
    assert b._allow_rate_limit() is False

    # Audit log writes structured JSON lines with risk level
    b._record("get_ram_usage", {}, True, '{"ok": true}')
    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["tool"] == "get_ram_usage"
    assert entry["risk"] == "read"
    assert entry["ok"] is True

    # Memory save, reload, and reset
    b.messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    b._save_memory()
    assert mem_file.exists()
    b2 = brain_mod.JarvisBrain()
    b2._load_memory()
    assert len(b2.messages) == 2
    b2.reset()
    assert b2.messages == []
    assert not mem_file.exists()


def test_dashboard_optional_password_and_voice_import(monkeypatch):
    from fastapi import HTTPException
    from fastapi.security import HTTPBasicCredentials
    import app as app_mod
    import voice as voice_mod

    # No password configured -> open on localhost
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    app_mod.require_auth(None)

    # Password configured -> missing or wrong credentials fail with 401
    monkeypatch.setenv("DASHBOARD_PASSWORD", "secret123")
    with pytest.raises(HTTPException) as exc:
        app_mod.require_auth(None)
    assert exc.value.status_code == 401

    with pytest.raises(HTTPException):
        app_mod.require_auth(HTTPBasicCredentials(username="user", password="wrong"))

    app_mod.require_auth(HTTPBasicCredentials(username="user", password="secret123"))

    # Voice wake-word helper works without touching audio hardware
    v = object.__new__(voice_mod.Voice)
    v.wake = "jarvis"
    assert v.command_after_wake_word("Jarvis, open Chrome!") == "open chrome"
    assert v.command_after_wake_word("hello there") is None

