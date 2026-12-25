"""SnapSensei agent: a homework tutor that reads a photo of a page, explains it,
answers follow-ups and quizzes the student. Fully traced with Sentry Agent Tracing.

Two configurations are compared in the post:
  V1 "naive"     : photo attached to EVERY model request, default media resolution.
  V2 "optimized" : photo is read ONCE by the read_page tool, later turns use the saved notes,
                   media_resolution is configurable.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import sentry_sdk
from dotenv import load_dotenv
from google import genai
from google.genai import types
from sentry_sdk import set_user
from sentry_sdk.ai.utils import set_conversation_id
from sentry_sdk.integrations.google_genai import GoogleGenAIIntegration

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

MODEL = os.environ.get("SNAPSENSEI_MODEL", "gemini-3.5-flash-lite")
AGENT_NAME = "SnapSensei"
MAX_STEPS = 6

SYSTEM = (
    "You are SnapSensei, a friendly homework tutor. The student has photographed a page. "
    "Use read_page to see what is on the page. Explain clearly and answer follow-up questions. "
    "When asked for a quiz use make_quiz; when the student answers a quiz question use "
    "grade_answer and then save_progress. Keep answers short and accurate."
)


def init_sentry(environment: str = "dev", web: bool = False) -> None:
    kw = {}
    if web:
        # keep the agent run as the root of each trace (no wrapping "POST /api/chat" transaction)
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
        kw["disabled_integrations"] = [FastApiIntegration(), StarletteIntegration()]
    sentry_sdk.init(
        dsn=os.environ["SENTRY_DSN"],
        environment=environment,
        traces_sample_rate=1.0,
        server_name=os.environ.get("SNAPSENSEI_SERVER_NAME", "snapsensei-local"),  # never the real hostname
        # No stack-frame locals: the hosted demo holds visitors' own Gemini keys in local variables.
        data_collection={"gen_ai": {"inputs": True, "outputs": True}, "stack_frame_variables": False},
        integrations=[GoogleGenAIIntegration()],
        before_send=_scrub_keys,
        before_send_span=_scrub_keys,
        **kw,
    )


_GOOGLE_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


def _scrub_keys(item, _hint=None):
    """Belt and braces: replace anything shaped like a Google API key before it leaves the process."""
    def walk(x):
        if isinstance(x, str):
            return _GOOGLE_KEY.sub("[gemini-key]", x)
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x
    try:
        return walk(item) if isinstance(item, (dict, list)) else item
    except Exception:
        return item


QUICK_READ = ("Transcribe this page faithfully: all text, formulas, exercises, table values. "
              "Then add one line: SUBJECT: <subject>.")
THOROUGH_READ = (
    "Transcribe EVERYTHING visible on this page so that someone who cannot see the photo can answer any "
    "question about it. Include, each under its own heading: (1) main body text; (2) side-bar / margin / "
    "header / footer / page-number text; (3) text inside boxes, tables, charts, diagrams and captions "
    "(axis titles, labels, legends); (4) formulas and every written step of any worked solution; "
    "(5) anything HANDWRITTEN, underlined, highlighted or circled, exactly as written. "
    "Copy numbers and non-English text exactly. Do not summarise. Do not invent text that is not visible. "
    "At the very end, on its own line, write: (my guess, not printed on the page) subject: <subject>."
)
# V5 fallback: Gemini can refuse to copy a printed page word for word (finish_reason RECITATION) and
# return no text at all. Then read it again in the model's own words, keeping the facts exact.
PARAPHRASE_READ = (
    "Describe this page in your own words so that someone who cannot see it can answer any question about "
    "it. Cover every heading, side box, caption, figure label, table value, formula, exercise and anything "
    "handwritten. Keep all numbers, names, dates, units and key terms exactly as printed, but do not copy "
    "long sentences word for word. At the very end, on its own line, write: "
    "(my guess, not printed on the page) subject: <subject>."
)


@dataclass
class Config:
    name: str = "v1-naive"
    media_resolution: str | None = None  # None | "LOW" | "MEDIUM" | "HIGH"
    image_every_turn: bool = True        # True = naive: attach photo to every request
    cache_notes: bool = False            # True = read_page reads the photo only once
    thorough_read: bool = False          # True = read prompt also covers margins, handwriting, labels
    read_fallback: bool = False          # True = empty read (e.g. RECITATION) -> re-read in own words; else tool error


V1 = Config("v1-naive", media_resolution=None, image_every_turn=True, cache_notes=False)
V1_LOW = Config("v1-low", media_resolution="LOW", image_every_turn=True, cache_notes=False)
V2 = Config("v2-optimized", media_resolution="LOW", image_every_turn=False, cache_notes=True)
V3 = Config("v3-fixed", media_resolution="LOW", image_every_turn=False, cache_notes=True, thorough_read=True)
# V4: read once at DEFAULT resolution (LOW lost small side-bar text: 4/8 vs 8/8 reads), follow-ups text-only
V4 = Config("v4-final", media_resolution=None, image_every_turn=False, cache_notes=True, thorough_read=True)
# V5: V4 + fallback. The holdout showed read_page returning "" with status ok when Gemini stopped with
# RECITATION on printed textbook pages; the agent then told the student the photo was unclear.
V5 = Config("v5-fallback", media_resolution=None, image_every_turn=False, cache_notes=True,
            thorough_read=True, read_fallback=True)


@dataclass
class Stats:
    model_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    input_tokens: int = 0
    image_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    seconds: float = 0.0
    retries: int = 0
    t0: float = 0.0
    steps: list = field(default_factory=list)  # timeline: model calls and tool calls of one turn

    def add_usage(self, u) -> None:
        self.model_calls += 1
        self.input_tokens += u.prompt_token_count or 0
        self.output_tokens += u.candidates_token_count or 0
        self.thinking_tokens += u.thoughts_token_count or 0
        for m in (u.prompt_tokens_details or []):
            if str(m.modality).endswith("IMAGE"):
                self.image_tokens += m.token_count or 0


@dataclass
class Session:
    cfg: Config
    image: bytes | None = None
    mime: str = "image/jpeg"
    session_id: str = field(default_factory=lambda: "sess_" + uuid.uuid4().hex[:10])
    user_id: str = "student_demo"
    history: list = field(default_factory=list)
    notes: str | None = None
    progress: list = field(default_factory=list)
    quiz: list = field(default_factory=list)
    totals: dict = field(default_factory=lambda: {"turns": 0, "input": 0, "image": 0, "output": 0, "seconds": 0.0})


class SnapSensei:
    def __init__(self, cfg: Config = V1, model: str = MODEL, api_key: str | None = None):
        self.cfg = cfg
        self.model = model
        # api_key: a visitor's own Gemini key (hosted demo); used for this call only, never stored
        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"],
                                   http_options=types.HttpOptions(timeout=120_000))  # ms; a hung call must fail, not freeze
        self._tool_stack: list[str] = []

    # ---- model plumbing -------------------------------------------------
    def _gen_config(self, tools: bool, system: str | None = None) -> types.GenerateContentConfig:
        kw = {"system_instruction": system or SYSTEM, "temperature": 0.2}
        if self.cfg.media_resolution:
            kw["media_resolution"] = f"MEDIA_RESOLUTION_{self.cfg.media_resolution}"
        if tools:
            kw["tools"] = [types.Tool(function_declarations=TOOL_DECLS)]
            kw["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(disable=True)
        return types.GenerateContentConfig(**kw)

    def _call(self, stats: Stats, contents, tools: bool, system: str | None = None):
        r = None
        t_start = time.time()
        for attempt in range(4):  # free tier returns 503/429 under load; retries are visible in Sentry
            try:
                r = self.client.models.generate_content(
                    model=self.model, contents=contents, config=self._gen_config(tools, system))
                break
            except Exception as exc:
                msg = str(exc)
                if attempt == 3 or not any(c in msg for c in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "timed out", "Timeout")):
                    raise
                stats.retries += 1
                # free tier: 15 requests/minute. Gemini says how long to wait ("Please retry in 15.8s")
                m = re.search(r"retry in ([\d.]+)s", msg)
                time.sleep(float(m.group(1)) + 1 if m else 3 * (attempt + 1))
        u = r.usage_metadata
        if u:
            before_img = stats.image_tokens
            stats.add_usage(u)
            stats.steps.append({
                "kind": "model", "label": "model call", "depth": len(self._tool_stack),
                "t": round((t_start - stats.t0) * 1000), "ms": round((time.time() - t_start) * 1000),
                "input": u.prompt_token_count or 0, "image": stats.image_tokens - before_img,
                "output": u.candidates_token_count or 0,
            })
        return r

    def _image_part(self, s: Session) -> types.Part:
        return types.Part.from_bytes(data=s.image, mime_type=s.mime)

    # ---- tools (each runs inside an execute_tool span) ---------------------
    def _run_tool(self, s: Session, stats: Stats, name: str, args: dict) -> dict:
        with sentry_sdk.start_span(
            name=f"execute_tool {name}",
            attributes={
                "sentry.op": "gen_ai.execute_tool",
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.agent.name": AGENT_NAME,
                "gen_ai.tool.name": name,
                "gen_ai.tool.call.arguments": json.dumps(args),
            },
        ) as span:
            stats.tool_calls += 1
            t_tool = time.time()
            step = {"kind": "tool", "label": f"tool: {name}", "depth": len(self._tool_stack),
                    "t": round((t_tool - stats.t0) * 1000), "ms": 0, "error": False}
            stats.steps.append(step)
            self._tool_stack.append(name)
            try:
                if name == "read_page":
                    out = self._tool_read_page(s, stats)
                elif name == "make_quiz":
                    out = self._tool_make_quiz(s, stats, int(args.get("n_questions", 3)))
                elif name == "grade_answer":
                    out = self._tool_grade(stats, args)
                elif name == "save_progress":
                    s.progress.append({"topic": args.get("topic"), "correct": bool(args.get("correct"))})
                    out = {"saved": True, "total_saved": len(s.progress)}
                else:
                    raise ValueError(f"unknown tool {name}")
                span.set_attribute("gen_ai.tool.call.result", json.dumps(out)[:4000])
                if isinstance(out, dict) and out.get("fallback"):
                    span.set_attribute("snapsensei.read_fallback", out["fallback"])
                return out
            except Exception as exc:
                stats.tool_errors += 1
                step["error"] = True
                span.status = "error"
                span.set_attribute("error.type", type(exc).__name__)
                return {"error": f"{type(exc).__name__}: {exc}"}
            finally:
                step["ms"] = round((time.time() - t_tool) * 1000)
                self._tool_stack.pop()

    def _tool_read_page(self, s: Session, stats: Stats) -> dict:
        if self.cfg.cache_notes and s.notes:
            return {"page_text": s.notes, "cached": True}
        if not s.image:
            return {"error": "no photo uploaded"}
        r = self._call(
            stats,
            [self._image_part(s), THOROUGH_READ if self.cfg.thorough_read else QUICK_READ],
            tools=False,
            system="You transcribe photos of textbook pages and homework accurately.",
        )
        text = r.text or ""
        out = {"cached": False}
        if not text.strip() and self.cfg.read_fallback:
            reason = str(r.candidates[0].finish_reason).split(".")[-1] if r.candidates else "NO_CANDIDATE"
            r2 = self._call(stats, [self._image_part(s), PARAPHRASE_READ], tools=False,
                            system="You describe photos of textbook pages and homework accurately.")
            text = r2.text or ""
            out["fallback"] = f"{reason} -> own-words read" + ("" if text.strip() else " (also empty)")
            if not text.strip():
                # fail loudly: an empty transcript must not look like a successful tool call
                raise RuntimeError(f"read_page got no text from the model ({out['fallback']})")
        s.notes = text
        out["page_text"] = text
        return out

    def _tool_make_quiz(self, s: Session, stats: Stats, n: int) -> dict:
        if not s.notes:
            self._tool_read_page(s, stats)
        r = self._call(
            stats,
            f"Page content:\n{s.notes}\n\nWrite {n} short quiz questions with answers, as JSON list "
            '[{"question": "...", "answer": "..."}]. JSON only.',
            tools=False, system="You write accurate short quizzes.")
        text = (r.text or "").strip().strip("`")
        if text.startswith("json"):
            text = text[4:]
        try:
            s.quiz = json.loads(text)
        except Exception:
            s.quiz = [{"question": text, "answer": ""}]
        # the student only sees the questions
        return {"questions": [q.get("question") for q in s.quiz], "count": len(s.quiz)}

    def _tool_grade(self, stats: Stats, a: dict) -> dict:
        r = self._call(
            stats,
            f"Question: {a.get('question')}\nCorrect answer: {a.get('correct_answer')}\n"
            f"Student answer: {a.get('student_answer')}\nIs the student right? Reply as JSON "
            '{"correct": true/false, "feedback": "one sentence"}. JSON only.',
            tools=False, system="You grade student answers fairly.")
        text = (r.text or "").strip().strip("`")
        if text.startswith("json"):
            text = text[4:]
        try:
            return json.loads(text)
        except Exception:
            return {"correct": False, "feedback": text[:200]}

    # ---- one student turn = one agent run ----------------------------------
    def ask(self, s: Session, user_text: str) -> tuple[str, Stats]:
        stats = Stats()
        t0 = time.time()
        stats.t0 = t0
        self._tool_stack = []
        first_turn = not s.history
        sentry_sdk.new_trace()  # one trace per student turn (before: a whole eval run shared one trace)
        set_conversation_id(s.session_id)
        set_user({"id": s.user_id})

        # build the user message
        parts = [types.Part(text=user_text)]
        if s.image and (self.cfg.image_every_turn or False):
            parts.insert(0, self._image_part(s))
        elif s.image and first_turn:
            parts.insert(0, types.Part(text="[The student attached a photo. Use read_page to see it.]"))
        s.history.append(types.Content(role="user", parts=parts))
        if self.cfg.image_every_turn and s.image:
            # naive behaviour: older turns keep their photo too (it is in history already)
            pass

        in_msgs = [{"role": "user", "parts": [{"type": "text", "content": user_text}]}]
        with sentry_sdk.start_span(
            name=f"invoke_agent {AGENT_NAME}",
            attributes={
                "sentry.op": "gen_ai.invoke_agent",
                "gen_ai.operation.name": "invoke_agent",
                "gen_ai.agent.name": AGENT_NAME,
                "gen_ai.request.model": self.model,
                "gen_ai.input.messages": json.dumps(in_msgs),
                "snapsensei.config": self.cfg.name,
                "snapsensei.media_resolution": self.cfg.media_resolution or "default",
                "snapsensei.image_every_turn": self.cfg.image_every_turn,
                "snapsensei.turn_index": sum(1 for c in s.history if c.role == "user"),
                "snapsensei.image_bytes": len(s.image) if s.image else 0,
            },
        ) as span:
            answer = ""
            for step in range(MAX_STEPS):
                r = self._call(stats, s.history, tools=True)
                cand = r.candidates[0].content if r.candidates else None
                if cand is None:
                    answer = "(empty response)"
                    break
                s.history.append(cand)
                calls = [p.function_call for p in cand.parts if p.function_call]
                if not calls:
                    answer = "".join(p.text or "" for p in cand.parts if p.text)
                    break
                resp_parts = []
                for fc in calls:
                    out = self._run_tool(s, stats, fc.name, dict(fc.args or {}))
                    resp_parts.append(types.Part.from_function_response(name=fc.name, response=out))
                s.history.append(types.Content(role="user", parts=resp_parts))
            else:
                answer = "(stopped: too many steps)"

            stats.seconds = time.time() - t0
            span.set_attribute("gen_ai.output.messages", json.dumps(
                [{"role": "assistant", "parts": [{"type": "text", "content": answer}]}]))
            span.set_attribute("gen_ai.usage.input_tokens", stats.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", stats.output_tokens)
            # No "token" in these names: Sentry's default data scrubber treats any key containing
            # "token" as a secret and drops it (the first runs lost both fields this way).
            span.set_attribute("snapsensei.photo_input", stats.image_tokens)
            span.set_attribute("snapsensei.text_input", stats.input_tokens - stats.image_tokens)
            span.set_attribute("snapsensei.model_calls", stats.model_calls)
            span.set_attribute("snapsensei.tool_calls", stats.tool_calls)
        return answer, stats


def _decl(name, desc, props, required):
    return types.FunctionDeclaration(
        name=name, description=desc,
        parameters_json_schema={"type": "object", "properties": props, "required": required})


TOOL_DECLS = [
    _decl("read_page", "Look at the student's photo and return the page text, formulas and subject.", {}, []),
    _decl("make_quiz", "Create a short quiz from the page. Returns the questions.",
          {"n_questions": {"type": "integer"}}, []),
    _decl("grade_answer", "Check a student's quiz answer against the correct answer.",
          {"question": {"type": "string"}, "correct_answer": {"type": "string"},
           "student_answer": {"type": "string"}},
          ["question", "correct_answer", "student_answer"]),
    _decl("save_progress", "Record whether the student got a topic right.",
          {"topic": {"type": "string"}, "correct": {"type": "boolean"}}, ["topic", "correct"]),
]
