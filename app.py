"""
app.py - FastAPI backend for the JARVIS web dashboard.

Run:   python app.py
Open:  http://127.0.0.1:8000

Bound to 127.0.0.1 only so no other device on the network can reach it.
If DASHBOARD_PASSWORD is set in .env, HTTP Basic auth protects every route.
"""
import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

import psutil
import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

import config
from brain import JarvisBrain

load_dotenv(config.BASE_DIR / ".env")

brain = JarvisBrain()
lock = asyncio.Lock()  # Serialize conversation turns safely
security = HTTPBasic(auto_error=False)


def require_auth(credentials: HTTPBasicCredentials | None = Depends(security)):
    """Enforce optional HTTP Basic auth when DASHBOARD_PASSWORD is configured."""
    expected = (os.getenv("DASHBOARD_PASSWORD") or "").strip()
    if not expected:
        return
    if credentials is None or not secrets.compare_digest(
        credentials.password.encode("utf-8"),
        expected.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": 'Basic realm="JARVIS"'},
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    await brain.connect()
    yield
    await brain.close()


app = FastAPI(lifespan=lifespan, dependencies=[Depends(require_auth)])


class Chat(BaseModel):
    message: str


class Confirm(BaseModel):
    approve: bool


class OpenApp(BaseModel):
    name: str


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/stats")
def stats():
    """Live CPU, RAM, battery, and disk figures read directly via psutil."""
    mem = psutil.virtual_memory()
    bat = psutil.sensors_battery()
    gb = 1024**3
    return {
        "cpu": psutil.cpu_percent(interval=None),
        "ram": mem.percent,
        "ram_used_gb": round(mem.used / gb, 1),
        "ram_total_gb": round(mem.total / gb, 1),
        "battery": round(bat.percent) if bat else None,
        "charging": bat.power_plugged if bat else None,
        "disk": psutil.disk_usage(Path.home().anchor or "/").percent,
    }


@app.get("/api/processes")
def processes():
    """Top 6 programs using the most RAM right now, grouped by process name."""
    by_name: dict[str, int] = {}
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            name = proc.info.get("name") or "unknown"
            mem = proc.info.get("memory_info")
            if mem:
                by_name[name] = by_name.get(name, 0) + mem.rss
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    ranked = sorted(by_name.items(), key=lambda kv: kv[1], reverse=True)[:6]
    mb = 1024**2
    return [{"name": name, "ram_mb": round(rss / mb, 1)} for name, rss in ranked]


@app.get("/api/apps")
def apps():
    return sorted(config.APPS)


@app.get("/api/history")
def history():
    return list(reversed(brain.log[-30:]))


@app.post("/api/chat")
async def chat(body: Chat):
    async with lock:
        try:
            return asdict(await brain.ask(body.message))
        except Exception as e:  # noqa: BLE001
            return {"text": f"Something went wrong: {e}", "pending": None, "events": []}


@app.post("/api/confirm")
async def confirm(body: Confirm):
    async with lock:
        try:
            return asdict(await brain.resolve(body.approve))
        except Exception as e:  # noqa: BLE001
            return {"text": f"Something went wrong: {e}", "pending": None, "events": []}


@app.post("/api/reset")
async def reset():
    async with lock:
        brain.reset()
        return {"ok": True}


@app.post("/api/open-app")
async def open_app(body: OpenApp):
    async with lock:
        return await brain.call_direct("open_app", {"app_name": body.name})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
