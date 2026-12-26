"""SnapSensei web server.  Local: python server.py  ->  http://127.0.0.1:7860
Hosted (Render): PORT is set, the app listens on 0.0.0.0 and runs in public mode.

Serves the home page (/), the tutor (/app), the replay of every eval run (/replay/) and a small JSON API.

Public mode protects the owner's free Gemini quota:
- a free trial with the server's key: TRIAL_PHOTOS photos per visitor per day, TRIAL_TURNS questions
  per photo, and at most DAILY_CALL_CAP model calls per day across all visitors;
- or the visitor's own Gemini key, sent with each request in the X-Gemini-Key header. It is used for
  that request only: never stored, never logged. Sentry never sees it (no request capture, see
  init_sentry; the Gemini SDK sends it as a header, which the HTTP spans don't record).
"""
import json
import os
import threading
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import uvicorn
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from snapsensei.agent import V1, V5, Session, SnapSensei, init_sentry

ROOT = Path(__file__).parent
WEB = ROOT / "web"
DOCS = ROOT / "docs"
RESULTS = ROOT / "runs" / "final.json"  # final eval (local only; the hosted app reads docs/data.json)
VERSIONS = {"v1": V1, "v2": V5}  # "v2" in the UI = final optimized agent (v5-fallback)

PUBLIC = bool(os.environ.get("PORT")) or os.environ.get("SNAPSENSEI_PUBLIC") == "1"
MAX_BYTES = (10 if PUBLIC else 25) * 1024 * 1024
TRIAL_PHOTOS = int(os.environ.get("TRIAL_PHOTOS", 3))
TRIAL_TURNS = int(os.environ.get("TRIAL_TURNS", 4))
DAILY_CALL_CAP = int(os.environ.get("DAILY_CALL_CAP", 150))  # of the free tier's 500 requests/day
MAX_SESSIONS = 300

SESSIONS: "OrderedDict[str, Session]" = OrderedDict()
TRIAL = {"day": "", "calls": 0, "photos": {}}  # resets daily (Pacific time, like Gemini's quota)
LOCK = threading.Lock()

init_sentry(environment="public" if PUBLIC else "demo", web=True)
app = FastAPI(title="SnapSensei")


def _today() -> str:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def _trial_state():
    if TRIAL["day"] != _today():
        TRIAL.update(day=_today(), calls=0, photos={})
    return TRIAL


def _visitor(req: Request) -> str:
    fwd = req.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (req.client.host if req.client else "?")


def _clean_key(key: str | None) -> str | None:
    key = (key or "").strip()
    if not key:
        return None
    if len(key) > 200 or not key.isascii() or " " in key:
        raise HTTPException(400, "That doesn't look like a Gemini API key.")
    return key


@app.api_route("/", methods=["GET", "HEAD"])
def home():
    return FileResponse(WEB / "index.html")


@app.api_route("/app", methods=["GET", "HEAD"])
def dashboard():
    return FileResponse(WEB / "app.html")


@app.get("/replay")
def replay_redirect():
    return RedirectResponse("/replay/")


@app.api_route("/api/config", methods=["GET", "HEAD"])
def config(request: Request):
    if not PUBLIC:
        return {"public": False}
    with LOCK:
        t = _trial_state()
        used = t["photos"].get(_visitor(request), 0)
    return {"public": True, "trial_photos_left": max(0, TRIAL_PHOTOS - used), "trial_turns": TRIAL_TURNS,
            "trial_open": t["calls"] < DAILY_CALL_CAP}


@app.post("/api/session")
async def new_session(request: Request, file: UploadFile = File(...), version: str = Form("v1"),
                      x_gemini_key: str | None = Header(None)):
    if version not in VERSIONS:
        raise HTTPException(400, "version must be v1 or v2")
    own = _clean_key(x_gemini_key)
    data = await file.read()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(400, f"photo missing or larger than {MAX_BYTES // 1048576} MB")
    mime = file.content_type or "image/jpeg"
    if not mime.startswith("image/"):
        raise HTTPException(400, "please upload an image")
    trial = PUBLIC and not own
    if trial:
        with LOCK:
            t = _trial_state()
            v = _visitor(request)
            if t["calls"] >= DAILY_CALL_CAP:
                raise HTTPException(429, "The free trial is used up for today. Paste your own free Gemini key to keep going.")
            if t["photos"].get(v, 0) >= TRIAL_PHOTOS:
                raise HTTPException(429, f"You've used your {TRIAL_PHOTOS} free photos for today. Paste your own free Gemini key to keep going.")
            t["photos"][v] = t["photos"].get(v, 0) + 1
    s = Session(cfg=VERSIONS[version], image=data, mime=mime, user_id="public_trial" if trial else
                ("public_own_key" if own else "student_demo"))
    s.trial = trial
    with LOCK:
        SESSIONS[s.session_id] = s
        while len(SESSIONS) > MAX_SESSIONS:
            SESSIONS.popitem(last=False)
    return {"session": s.session_id, "bytes": len(data), "version": s.cfg.name,
            "media_resolution": s.cfg.media_resolution or "default", "trial": trial}


class ChatIn(BaseModel):
    session: str
    message: str


@app.post("/api/chat")
def chat(body: ChatIn, x_gemini_key: str | None = Header(None)):
    s = SESSIONS.get(body.session)
    if not s:
        raise HTTPException(404, "unknown session, upload the photo again")
    msg = body.message.strip()[:2000]
    if not msg:
        raise HTTPException(400, "empty message")
    own = _clean_key(x_gemini_key)
    trial = getattr(s, "trial", False) and not own
    if trial:
        with LOCK:
            t = _trial_state()
            if t["calls"] >= DAILY_CALL_CAP:
                raise HTTPException(429, "The free trial is used up for today. Paste your own free Gemini key to keep going.")
            if s.totals["turns"] >= TRIAL_TURNS:
                raise HTTPException(429, f"Free trial: {TRIAL_TURNS} questions per photo. Paste your own free Gemini key to keep going.")
    agent = SnapSensei(s.cfg, api_key=own)
    try:
        answer, st = agent.ask(s, msg)
    except Exception as exc:
        if trial:
            with LOCK:
                _trial_state()["calls"] += 1
        text = str(exc)
        if "API_KEY_INVALID" in text or "API key not valid" in text:
            raise HTTPException(400, "Gemini says that API key isn't valid. Check it and paste it again.")
        if "RESOURCE_EXHAUSTED" in text or "429" in text:
            raise HTTPException(429, "Gemini's rate limit was hit. Wait a minute and try again.")
        raise HTTPException(502, f"model call failed: {type(exc).__name__}")
    if trial:
        with LOCK:
            _trial_state()["calls"] += st.model_calls + st.retries
    t = s.totals
    t["turns"] += 1
    t["input"] += st.input_tokens
    t["image"] += st.image_tokens
    t["output"] += st.output_tokens
    t["seconds"] += st.seconds
    return {
        "answer": answer,
        "turn": {
            "index": t["turns"], "input": st.input_tokens, "image": st.image_tokens,
            "text": st.input_tokens - st.image_tokens, "output": st.output_tokens,
            "seconds": round(st.seconds, 2), "model_calls": st.model_calls,
            "tool_calls": st.tool_calls, "retries": st.retries, "steps": st.steps,
        },
        "totals": t,
        "conversation": None if PUBLIC else s.session_id,  # the Sentry org is private
    }


def _summary_from_docs():
    d = json.loads((DOCS / "data.json").read_text(encoding="utf-8"))
    out = {}
    for v, s in d.get("summary", {}).items():
        out[v] = {"turns": s["questions"] // s["runs"], "photos": s["photos"], "runs": s["runs"],
                  "accuracy": s["correct"] / s["questions"], "input_tokens": s["input_tokens"],
                  "image_tokens": s["image_tokens"], "output_tokens": s["output_tokens"],
                  "seconds": s.get("seconds"), "model_calls": s["model_calls"], "errors": 0}
    return {"ready": bool(out), "versions": out}


@app.get("/api/summary")
def summary():
    """Per-run averages of the final evaluation. Local: runs/final.json. Hosted: docs/data.json."""
    if not RESULTS.exists():
        return _summary_from_docs() if (DOCS / "data.json").exists() else {"ready": False}
    rows = json.loads(RESULTS.read_text(encoding="utf-8"))
    # Compare like with like: leave out any photo whose run failed (e.g. quota) in any version.
    failed = {r["photo"] for r in rows if r.get("error")}
    rows = [r for r in rows if r["photo"] not in failed]
    out = {}
    for v in sorted({r["version"] for r in rows}):
        rs = [r for r in rows if r["version"] == v]
        n = len(rs)
        reps = len({r["rep"] for r in rs}) or 1   # totals are per run (averaged over repeats)
        out[v] = {
            "turns": n // reps, "photos": len({r["photo"] for r in rs}), "runs": reps,
            "accuracy": sum(r["correct"] for r in rs) / n,
            "input_tokens": round(sum(r["input_tokens"] for r in rs) / reps),
            "image_tokens": round(sum(r["image_tokens"] for r in rs) / reps),
            "output_tokens": round(sum(r["output_tokens"] for r in rs) / reps),
            "seconds": round(sum(r["seconds"] for r in rs) / reps, 1),
            "model_calls": round(sum(r["model_calls"] for r in rs) / reps),
            "errors": sum(bool(r["error"]) for r in rs),
        }
    return {"ready": True, "versions": out}


app.mount("/static", StaticFiles(directory=WEB), name="static")
if DOCS.exists():
    app.mount("/replay", StaticFiles(directory=DOCS, html=True), name="replay")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 7860))
    host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
    uvicorn.run(app, host=host, port=port, log_level="warning")
