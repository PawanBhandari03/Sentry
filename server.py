"""SnapSensei web server (localhost only).  Run: python server.py  ->  http://127.0.0.1:7860
Serves the home page (/), the dashboard (/app) and a small JSON API used by the dashboard.
"""
import json
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from snapsensei.agent import V1, V4, Session, SnapSensei, init_sentry

ROOT = Path(__file__).parent
WEB = ROOT / "web"
RESULTS = ROOT / "runs" / "final.json"  # final eval (all versions, repeated runs)
VERSIONS = {"v1": V1, "v2": V4}  # "v2" in the UI = final optimized agent (v4-final)
SESSIONS: dict[str, Session] = {}
MAX_BYTES = 25 * 1024 * 1024

init_sentry(environment="demo", web=True)
app = FastAPI(title="SnapSensei")


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


@app.get("/app")
def dashboard():
    return FileResponse(WEB / "app.html")


@app.post("/api/session")
async def new_session(file: UploadFile = File(...), version: str = Form("v1")):
    if version not in VERSIONS:
        raise HTTPException(400, "version must be v1 or v2")
    data = await file.read()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(400, "photo missing or larger than 25 MB")
    mime = file.content_type or "image/jpeg"
    if not mime.startswith("image/"):
        raise HTTPException(400, "please upload an image")
    s = Session(cfg=VERSIONS[version], image=data, mime=mime)
    SESSIONS[s.session_id] = s
    return {"session": s.session_id, "bytes": len(data), "version": s.cfg.name,
            "media_resolution": s.cfg.media_resolution or "default"}


class ChatIn(BaseModel):
    session: str
    message: str


@app.post("/api/chat")
def chat(body: ChatIn):
    s = SESSIONS.get(body.session)
    if not s:
        raise HTTPException(404, "unknown session, upload the photo again")
    if not body.message.strip():
        raise HTTPException(400, "empty message")
    agent = SnapSensei(s.cfg)
    try:
        answer, st = agent.ask(s, body.message.strip())
    except Exception as exc:
        raise HTTPException(502, f"model call failed: {type(exc).__name__}: {str(exc)[:160]}")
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
        "conversation": s.session_id,
    }


@app.get("/api/summary")
def summary():
    """Per-run averages of the final evaluation (runs/final.json). Empty until the run exists."""
    if not RESULTS.exists():
        return {"ready": False}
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

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=7860, log_level="warning")
