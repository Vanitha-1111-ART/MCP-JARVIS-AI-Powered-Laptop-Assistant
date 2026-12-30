"""
jarvis_server.py - MCP server #1 ("JARVIS Laptop Assistant").

Exposes approved laptop monitoring, app/web/system control, fenced file
management, and safe Downloads organization tools via FastMCP.

IMPORTANT: Over stdio transport, stdout IS the MCP protocol channel.
Never call print() in this file — writing to stdout corrupts the protocol.
"""
import ctypes
import os
import platform
import shutil
import socket
import subprocess
import time
import webbrowser
from datetime import datetime
from pathlib import Path

import psutil
from fastmcp import FastMCP

import config

mcp = FastMCP("JARVIS Laptop Assistant")


# =====================================================================
# Internal helpers (never exposed as MCP tools; the LLM cannot call these)
# =====================================================================
def _under(path: Path, root: Path) -> bool:
    """Return True if resolved path is inside resolved root."""
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _safe_path(raw: str) -> Path:
    """Resolve a path (following symlinks) and require it to stay inside SAFE_DIRS."""
    p = Path(raw).expanduser().resolve()
    if any(_under(p, root) for root in config.SAFE_DIRS.values()):
        return p
    raise ValueError("That path is outside the folders JARVIS is allowed to access.")


def _roots(location: str) -> list[Path]:
    """Resolve a location keyword ('all', 'downloads', 'documents', 'desktop')."""
    loc = (location or "all").lower().strip()
    if loc == "all":
        return list(config.SAFE_DIRS.values())
    if loc in config.SAFE_DIRS:
        return [config.SAFE_DIRS[loc]]
    raise ValueError(f"Unknown location '{location}'. Use: all, {', '.join(config.SAFE_DIRS)}")


def _file_info(p: Path) -> dict:
    """Return basic metadata for a single file."""
    try:
        st = p.stat()
        return {
            "name": p.name,
            "path": str(p),
            "size_mb": round(st.st_size / (1024**2), 2),
            "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        }
    except OSError:
        return {"name": p.name, "path": str(p)}


def _walk(root: Path, max_depth: int = 6):
    """Walk root up to max_depth levels, skipping noisy or hidden folders."""
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in config.SKIP_DIRS and not d.startswith(".")]
        folder = Path(dirpath)
        if len(folder.parts) - base_depth >= max_depth:
            dirnames[:] = []
        yield folder, filenames


def _resolve_app(name: str) -> tuple[str, str | None]:
    """Map an app name or alias to (official_key, executable_path_or_None)."""
    key = config.ALIASES.get(name.lower().strip(), name.lower().strip())
    if key not in config.APPS:
        return key, None
    for candidate in config.APPS[key]:
        if Path(candidate).exists():
            return key, candidate
        found = shutil.which(candidate)
        if found:
            return key, found
    return key, ""


# =====================================================================
# Module 1: System monitoring (risk: read)
# =====================================================================
@mcp.tool()
def get_cpu_usage() -> dict:
    """Get the current CPU usage percentage and logical/physical core counts."""
    return {
        "ok": True,
        "cpu_percent": psutil.cpu_percent(interval=1),
        "logical_cores": psutil.cpu_count(),
        "physical_cores": psutil.cpu_count(logical=False),
    }


@mcp.tool()
def get_ram_usage() -> dict:
    """Get total, used and available RAM (memory) in GB plus usage percentage."""
    m = psutil.virtual_memory()
    gb = 1024**3
    return {
        "ok": True,
        "total_gb": round(m.total / gb, 2),
        "used_gb": round(m.used / gb, 2),
        "available_gb": round(m.available / gb, 2),
        "percent": m.percent,
    }


@mcp.tool()
def get_battery_status() -> dict:
    """Get battery percentage, charging status, and estimated minutes left."""
    b = psutil.sensors_battery()
    if b is None:
        return {"ok": False, "error": "No battery detected on this device."}
    minutes = None
    if b.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN):
        minutes = round(b.secsleft / 60)
    return {
        "ok": True,
        "percent": round(b.percent),
        "charging": b.power_plugged,
        "minutes_left": minutes,
    }


@mcp.tool()
def get_disk_usage() -> dict:
    """Get total, used and free disk space in GB and usage percentage of the main drive."""
    d = psutil.disk_usage(Path.home().anchor or "/")
    gb = 1024**3
    return {
        "ok": True,
        "total_gb": round(d.total / gb, 1),
        "used_gb": round(d.used / gb, 1),
        "free_gb": round(d.free / gb, 1),
        "percent": d.percent,
    }


@mcp.tool()
def get_network_info() -> dict:
    """Get the computer's IPv4 addresses per adapter and total MB sent/received."""
    adapters = {}
    for name, addrs in psutil.net_if_addrs().items():
        ips = [a.address for a in addrs if a.family == socket.AF_INET]
        if ips:
            adapters[name] = ips
    io = psutil.net_io_counters()
    mb = 1024**2
    return {
        "ok": True,
        "adapters": adapters,
        "sent_mb": round(io.bytes_sent / mb, 1),
        "received_mb": round(io.bytes_recv / mb, 1),
    }


@mcp.tool()
def get_system_info() -> dict:
    """Get general system info: OS, version, computer name, processor, and uptime in hours."""
    uptime_h = (time.time() - psutil.boot_time()) / 3600
    return {
        "ok": True,
        "os": f"{platform.system()} {platform.release()}",
        "version": platform.version(),
        "computer_name": platform.node(),
        "processor": platform.processor(),
        "uptime_hours": round(uptime_h, 1),
    }


@mcp.tool()
def get_datetime() -> dict:
    """Get the current local date, weekday, and time."""
    now = datetime.now()
    return {
        "ok": True,
        "date": now.strftime("%Y-%m-%d"),
        "weekday": now.strftime("%A"),
        "time": now.strftime("%I:%M %p").lstrip("0"),
    }


@mcp.tool()
def top_processes(limit: int = 5) -> dict:
    """Get the top programs using the most RAM right now, grouped by program name."""
    cap = max(1, min(int(limit), 10))
    by_name: dict[str, int] = {}
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            name = proc.info.get("name") or "unknown"
            mem = proc.info.get("memory_info")
            if mem:
                by_name[name] = by_name.get(name, 0) + mem.rss
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    ranked = sorted(by_name.items(), key=lambda kv: kv[1], reverse=True)[:cap]
    mb = 1024**2
    return {
        "ok": True,
        "processes": [{"name": name, "ram_mb": round(rss / mb, 1)} for name, rss in ranked],
    }


# =====================================================================
# Module 2: App, website & system control (allow-listed, NO shell)
# =====================================================================
@mcp.tool()
def open_app(app_name: str) -> dict:
    """Open an approved application. Approved: notepad, calculator, paint, chrome, vscode."""
    key, exe = _resolve_app(app_name)
    if exe is None:
        return {
            "ok": False,
            "error": f"'{app_name}' is not on the approved list.",
            "approved_apps": sorted(config.APPS),
        }
    if exe == "":
        return {"ok": False, "error": f"{key} is approved but could not be found on this PC."}
    try:
        # List form with default shell=False prevents command injection
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "opened": key}
    except OSError as e:
        return {"ok": False, "error": str(e)}


@mcp.tool()
def close_app(app_name: str) -> dict:
    """Close an approved running application. Requires human approval before running."""
    key = config.ALIASES.get(app_name.lower().strip(), app_name.lower().strip())
    if key not in config.APP_PROCESS_NAMES:
        return {
            "ok": False,
            "error": f"'{app_name}' is not on the approved list.",
            "approved_apps": sorted(config.APP_PROCESS_NAMES),
        }
    targets = set(config.APP_PROCESS_NAMES[key])
    closed = 0
    errors = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if pname in targets:
                proc.terminate()
                closed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess) as e:
            errors.append(str(e))
    if closed == 0:
        msg = f"{key} is not running." if not errors else f"Could not close {key}: {errors[0]}"
        return {"ok": False, "error": msg}
    return {"ok": True, "closed": key, "processes_terminated": closed}


@mcp.tool()
def open_folder(location: str) -> dict:
    """Open an approved folder in File Explorer. Approved: downloads, documents, desktop."""
    loc = location.lower().strip()
    if loc not in config.SAFE_DIRS:
        return {"ok": False, "error": f"Not allowed. Choose: {', '.join(config.SAFE_DIRS)}"}
    path = config.SAFE_DIRS[loc]
    if not path.exists():
        return {"ok": False, "error": f"{path} does not exist."}
    if not hasattr(os, "startfile"):
        return {"ok": False, "error": "Opening folders in Explorer is only supported on Windows."}
    os.startfile(path)
    return {"ok": True, "opened": str(path)}


@mcp.tool()
def open_website(site: str) -> dict:
    """Open an approved website in the browser. Approved: youtube, gmail, google, github, claude."""
    key = site.lower().strip()
    if key not in config.WEBSITES:
        return {
            "ok": False,
            "error": f"'{site}' is not on the approved websites list.",
            "approved_websites": sorted(config.WEBSITES),
        }
    url = config.WEBSITES[key]
    webbrowser.open(url)
    return {"ok": True, "opened": key, "url": url}


@mcp.tool()
def change_volume(direction: str, steps: int = 5) -> dict:
    """Adjust Windows speaker volume: direction must be 'up', 'down', or 'mute' (steps 1-25)."""
    d = direction.lower().strip()
    if d not in {"up", "down", "mute"}:
        return {"ok": False, "error": "direction must be 'up', 'down', or 'mute'."}
    if not hasattr(ctypes, "windll"):
        return {"ok": False, "error": "Volume control is only supported on Windows."}

    count = 1 if d == "mute" else max(1, min(int(steps), 25))
    vk_codes = {"mute": 0xAD, "down": 0xAE, "up": 0xAF}
    vk = vk_codes[d]
    keyeventf_keyup = 0x0002
    user32 = ctypes.windll.user32
    for _ in range(count):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, keyeventf_keyup, 0)
    return {"ok": True, "direction": d, "steps": count}


@mcp.tool()
def set_brightness(percent: int) -> dict:
    """Set laptop screen brightness from 0 to 100 percent (built-in laptop displays only)."""
    if platform.system() != "Windows":
        return {"ok": False, "error": "Brightness control is only supported on Windows."}
    level = max(0, min(100, int(percent)))
    # Fixed PowerShell WMI command using a clamped integer (no user string interpolation)
    ps_cmd = (
        "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
        f".WmiSetBrightness(1, {level})"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "error": f"Could not adjust brightness: {e}"}
    if res.returncode != 0:
        return {
            "ok": False,
            "error": "Could not set screen brightness. This usually only works on built-in laptop screens, not external monitors.",
        }
    return {"ok": True, "brightness": level}


# =====================================================================
# Module 3: File management (fenced to SAFE_DIRS)
# =====================================================================
@mcp.tool()
def search_files(
    query: str = "",
    extension: str = "",
    location: str = "all",
    max_results: int = 20,
) -> dict:
    """Search files by name substring and/or extension (e.g. 'pdf' or '.py') in approved folders."""
    ext = extension.lower().strip()
    if ext and not ext.startswith("."):
        ext = "." + ext
    q = query.lower().strip()
    if not q and not ext:
        return {"ok": False, "error": "Give part of a file name or an extension."}
    try:
        roots = _roots(location)
    except ValueError as e:
        return {"ok": False, "error": str(e)}

    cap = max(1, min(int(max_results), 50))
    found, seen = [], set()
    for root in roots:
        if not root.exists():
            continue
        for folder, files in _walk(root):
            for f in files:
                p = folder / f
                if p in seen:
                    continue
                if q and q not in f.lower():
                    continue
                if ext and p.suffix.lower() != ext:
                    continue
                seen.add(p)
                found.append(_file_info(p))
                if len(found) >= cap:
                    return {"ok": True, "count": len(found), "files": found, "truncated": True}
    return {"ok": True, "count": len(found), "files": found, "truncated": False}


@mcp.tool()
def list_folder(location: str = "downloads", subpath: str = "") -> dict:
    """List files and subfolders inside an approved folder (downloads, documents, desktop)."""
    loc = location.lower().strip()
    if loc not in config.SAFE_DIRS:
        return {"ok": False, "error": f"Unknown location '{location}'. Choose: {', '.join(config.SAFE_DIRS)}"}
    if ".." in Path(subpath).parts:
        return {"ok": False, "error": "Folder traversal ('..') is not allowed."}
    base = config.SAFE_DIRS[loc]
    target = (base / subpath).resolve()
    if not _under(target, base) or not target.is_dir():
        return {"ok": False, "error": "Folder not found or not allowed."}
    entries = []
    for p in sorted(target.iterdir())[:100]:
        entries.append({"name": p.name, "type": "folder" if p.is_dir() else "file"})
    return {"ok": True, "folder": str(target), "count": len(entries), "entries": entries}


@mcp.tool()
def get_file_info(path: str) -> dict:
    """Get file size (MB) and last-modified time for a file inside an approved folder."""
    try:
        p = _safe_path(path)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not p.is_file():
        return {"ok": False, "error": "File not found."}
    info = _file_info(p)
    info["ok"] = True
    return info


@mcp.tool()
def open_file(path: str) -> dict:
    """Open a safe document/image from an approved folder. Programs and scripts are blocked."""
    try:
        p = _safe_path(path)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if not p.is_file():
        return {"ok": False, "error": "File not found."}
    if p.suffix.lower() in config.BLOCKED_EXTENSIONS:
        return {"ok": False, "error": f"{p.suffix} files are blocked for safety."}
    if not hasattr(os, "startfile"):
        return {"ok": False, "error": "Opening files with default app is only supported on Windows."}
    os.startfile(p)
    return {"ok": True, "opened": str(p)}


# =====================================================================
# Module 4: Automation - organize Downloads (preview, then approved apply)
# =====================================================================
def _category(p: Path) -> str | None:
    ext = p.suffix.lower()
    for cat, exts in config.FILE_CATEGORIES.items():
        if ext in exts:
            return cat
    return None


def _plan_downloads() -> list[tuple[Path, Path]]:
    base = config.SAFE_DIRS["downloads"]
    plan: list[tuple[Path, Path]] = []
    if not base.exists():
        return plan
    now = time.time()
    for p in base.iterdir():
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() in config.PARTIAL_DOWNLOAD_EXT:
            continue
        # Skip files modified in the last 5 minutes in case a download is still active
        if now - p.stat().st_mtime < 300:
            continue
        cat = _category(p)
        if cat:
            plan.append((p, base / cat))
    return plan


@mcp.tool()
def organize_downloads_preview() -> dict:
    """Preview how Downloads would be organized into category subfolders. Changes nothing."""
    plan = _plan_downloads()
    return {
        "ok": True,
        "files_to_move": len(plan),
        "sample": [f"{src.name} -> {dest.name}/" for src, dest in plan[:25]],
        "note": "Nothing was moved. Ask the user to approve before running organize_downloads_apply.",
    }


@mcp.tool()
def organize_downloads_apply() -> dict:
    """Move Downloads files into category subfolders. Never deletes or overwrites. Needs approval."""
    moved, failed = 0, []
    for src, dest_dir in _plan_downloads():
        try:
            dest_dir.mkdir(exist_ok=True)
            dest = dest_dir / src.name
            n = 1
            # Never overwrite an existing file on name collision
            while dest.exists():
                dest = dest_dir / f"{src.stem} ({n}){src.suffix}"
                n += 1
            shutil.move(str(src), str(dest))
            moved += 1
        except OSError as e:
            failed.append(f"{src.name}: {e}")
    return {"ok": len(failed) == 0, "moved": moved, "failed": failed}


# =====================================================================
# MCP Resources and Prompts
# =====================================================================
@mcp.resource("jarvis://allowed-apps")
def allowed_apps() -> str:
    """Read-only list of applications JARVIS is allowed to open."""
    return ", ".join(sorted(config.APPS))


@mcp.prompt()
def health_report() -> str:
    """Reusable prompt template for a quick laptop health check."""
    return (
        "Check CPU, RAM, battery and disk using the tools, then give me a "
        "short health summary with one practical suggestion."
    )


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
