"""Loopback appointment UI. Local inference unless explicitly configured for OpenAI."""
import json
import os
import secrets
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from merchant_auth import current_merchant_id
from routers.runtime import router
from runtime.services import LiveServices

assets = Path(__file__).resolve().parents[1] / "web/node_modules/.preview-v9"
token = secrets.token_urlsafe(32)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
app.include_router(router)


class PreviewServices(LiveServices):
    """The optional introductory AI Reply is always local, even with a cloud key."""
    async def reply(self, persona, instructions, history, *, appointment_provider=None):
        if appointment_provider is not None:
            return await super().reply(persona, instructions, history, appointment_provider=appointment_provider)
        question = "Would you like me to check available times?"
        try:
            draft = await super().reply(persona, instructions, history, appointment_provider="local")
        except Exception:
            return question
        # The intro may ask for permission to check times, never promise a booking.
        allowed = [question, "Shall I check available times?", "Nak saya semak slot yang ada?",
                   "Boleh saya semak slot yang kosong?", "Can I check available slots for you?"]
        return next((q for q in allowed if q.casefold() == draft.strip().casefold()), question)


app.state.runtime_services = PreviewServices


async def local_session(request: Request, x_preview: str = Header("")):
    if request.client.host != "127.0.0.1" or not secrets.compare_digest(x_preview.encode(), token.encode()):
        raise HTTPException(403, "Open the local preview first.")
    if request.url.path == "/api/runtime/appointments":
        return "local-preview"
    try:
        nodes = json.loads((await request.form())["flow_json"])["nodes"]
        if sorted(n["type"] for n in nodes) not in (["appointment", "start"], ["appointment", "llm", "start"]):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "Use Start, optionally one AI Reply, and Appointment.")
    return "local-preview"


app.dependency_overrides[current_merchant_id] = local_session


@app.get("/")
def home():
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="preview" content="{token}"><title>Manglish appointment</title>
<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/app.css"></head>
<body><div id="root"></div><script src="/app.js"></script></body></html>""",
                        headers={"Cache-Control":"no-store","X-Frame-Options":"DENY"})


@app.get("/{asset}")
def static(asset: str):
    if asset not in ("app.js","app.css","style.css"):
        raise HTTPException(404)
    return FileResponse(assets / asset)


if __name__ == "__main__":
    import uvicorn
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    from dotenv import dotenv_values
    try:
        ZoneInfo("Asia/Kuala_Lumpur")
    except ZoneInfoNotFoundError as exc:
        raise SystemExit("Missing Malaysia time zone data. Run python -m pip install -r requirements-appointments.txt in this environment.") from exc
    config = dotenv_values(Path(__file__).with_name(".env"), interpolate=False)
    for key in ("OPENAI_API_KEY", "RUNTIME_LLM_MODEL", "APPOINTMENT_REPLY_PROVIDER", "APPOINTMENT_NLU_PROVIDER"):
        if config.get(key):
            os.environ.setdefault(key, config[key])
    os.environ.setdefault("APPOINTMENT_REPLY_PROVIDER", "local" if os.getenv("APPOINTMENT_LLM_PORT") else "rules")
    os.environ.setdefault("TEST_CALENDAR_DB", str(Path(__file__).with_name("test-calendar.sqlite3.v10")))
    uvicorn.run(app, host="127.0.0.1", port=18090)
