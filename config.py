"""
config.py - ONE place for every safety rule in JARVIS.

If an app, website, folder, or risk rule is not listed here, JARVIS cannot use it.
To allow a new app, site, or folder, a human edits THIS file — never the AI.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent
HOME = Path.home()
LOCALAPPDATA = Path(os.getenv("LOCALAPPDATA", HOME / "AppData" / "Local"))

# ---------- Folders JARVIS may search / list / open files from ----------
SAFE_DIRS = {
    "downloads": HOME / "Downloads",
    "documents": HOME / "Documents",
    "desktop": HOME / "Desktop",
}

# Folders we never walk into while searching (huge, hidden, or system-internal)
SKIP_DIRS = {
    "venv",
    ".venv",
    "node_modules",
    "__pycache__",
    "site-packages",
    ".git",
    "$RECYCLE.BIN",
}

# ---------- Applications JARVIS may launch ----------
# Official app name -> candidate executable paths (first existing/PATH match is used)
APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(LOCALAPPDATA / "Google" / "Chrome" / "Application" / "chrome.exe"),
    ],
    "vscode": [
        str(LOCALAPPDATA / "Programs" / "Microsoft VS Code" / "Code.exe"),
        r"C:\Program Files\Microsoft VS Code\Code.exe",
    ],
}

# Lowercase process names allowed for close_app (must match official app key)
APP_PROCESS_NAMES = {
    "notepad": ["notepad.exe"],
    "calculator": ["calculatorapp.exe", "calculator.exe", "calc.exe"],
    "paint": ["mspaint.exe", "paintstudio.view.exe"],
    "chrome": ["chrome.exe"],
    "vscode": ["code.exe"],
}

# Spoken / typed variations -> official allow-list name
ALIASES = {
    "calc": "calculator",
    "mspaint": "paint",
    "ms paint": "paint",
    "google chrome": "chrome",
    "browser": "chrome",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "vs-code": "vscode",
}

# ---------- Websites JARVIS may open ----------
WEBSITES = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "claude": "https://claude.ai",
}

# ---------- Files that must never be launched via open_file ----------
BLOCKED_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".lnk",
    ".scr", ".com", ".reg", ".dll", ".jar", ".hta", ".wsf",
}

# ---------- Download organizer categories ----------
FILE_CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".ppt", ".pptx", ".xls", ".xlsx", ".csv"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Code": {".py", ".ipynb", ".html", ".css", ".json"},
}
PARTIAL_DOWNLOAD_EXT = {".crdownload", ".part", ".tmp", ".download"}

# ---------- Tool risk levels & human-approval gate ----------
# read   : only inspects data, changes nothing
# act    : small, easily reversible action
# modify : can alter or close user data -> human approval enforced in brain.py
TOOL_RISK = {
    # System monitoring
    "get_cpu_usage": "read",
    "get_ram_usage": "read",
    "get_battery_status": "read",
    "get_disk_usage": "read",
    "get_network_info": "read",
    "get_system_info": "read",
    "get_datetime": "read",
    "top_processes": "read",
    # App, web & system control
    "open_app": "act",
    "close_app": "modify",
    "open_folder": "act",
    "open_website": "act",
    "change_volume": "act",
    "set_brightness": "act",
    # File management
    "search_files": "read",
    "list_folder": "read",
    "get_file_info": "read",
    "open_file": "act",
    # Automation
    "organize_downloads_preview": "read",
    "organize_downloads_apply": "modify",
    # Notes (second MCP server)
    "save_note": "act",
    "read_notes": "read",
}

# Enforced in brain.py code, NOT by trusting the LLM prompt
CONFIRM_TOOLS = {name for name, risk in TOOL_RISK.items() if risk == "modify"}

# Rate limit to stop runaway tool-calling loops
MAX_TOOL_CALLS_PER_MINUTE = 20

# ---------- Runtime-generated files (inside project folder) ----------
LOG_FILE = BASE_DIR / "jarvis_log.txt"
MEMORY_FILE = BASE_DIR / "jarvis_memory.json"
NOTES_FILE = BASE_DIR / "jarvis_notes.txt"
