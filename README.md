# SnapSensei

A homework tutor agent that reads a photo of a textbook page or notebook, answers questions about it, and quizzes you. Every model call, tool call and token is traced with **Sentry Agent Tracing**.

It was built to answer one question: **what does a photo cost inside an agent loop?** A phone photo of a page costs about 1,100 input tokens on Gemini. A naive agent pays that again on every model call in the conversation.

Built for the [DEV × Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).

## Versions compared

| Version | Photo handling |
|---|---|
| `v1-naive` | Photo attached to every model request, default resolution |
| `v1-low` | Same, with `media_resolution=LOW` (266 tokens instead of ~1,100) |
| `v2-optimized` | LOW resolution; the photo is read **once** by `read_page`, and follow-ups use the saved notes |
| `v3-fixed` | V2 plus a more thorough `read_page` prompt (margins, side-bars, charts, handwriting) |
| `v4-final` | Read once at **default** resolution with the thorough prompt; follow-ups are text-only |

The configs are in `snapsensei/agent.py`.

## How it is traced

- `sentry_sdk.init(...)` with `GoogleGenAIIntegration`. Every Gemini request becomes a `gen_ai.chat` span with tokens and cost.
- Each student question is one `gen_ai.invoke_agent` span, started on a new trace (`sentry_sdk.new_trace()`).
- Each tool is a `gen_ai.execute_tool` span (`read_page`, `make_quiz`, `grade_answer`, `save_progress`).
- `set_conversation_id(...)` groups a whole homework session in Sentry's **Conversations** view.
- Custom attributes: `snapsensei.config`, `snapsensei.media_resolution`, `snapsensei.photo_input` and `snapsensei.text_input` (photo and text input tokens), `snapsensei.model_calls`, `snapsensei.turn_index`. These names avoid the word "token" on purpose: Sentry's default data scrubber drops any attribute whose key contains it.
- Image parts appear in Sentry as `[redacted content of type "image/jpeg"]`.

## Run it

You need Python 3.11+, a Sentry DSN and a Gemini API key (the free tier works).

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill in SENTRY_DSN and GEMINI_API_KEY
```

- **Web app** (localhost only): `python server.py`, then open http://127.0.0.1:7860. Upload a page photo, pick Naive or Optimized, and chat. The right panel shows the per-turn token split (photo vs text) and a timeline of model and tool calls.
- **Quick test** without your own photo: `python smoke_test.py v1` (or `v4`). It draws a stand-in page and runs 3 turns.
- **Evaluation:** put photos in `photos/` and answer keys in `eval/answer_keys.json`, then run:

  ```bash
  python run_eval.py --versions v1,v1low,v2,v3,v4 --repeat 2 --out final.json
  ```

  This writes `runs/final.json` and `runs/final.csv`. A turn counts as correct if the answer contains one of the expected strings. `--rescore` re-grades saved answers without calling the model.

The test photos are not in this repository.

## Files

```
snapsensei/agent.py   agent loop, tools, Sentry spans, version configs
server.py             FastAPI backend for the web app
web/                  home page + dashboard (HTML/CSS/JS)
run_eval.py           same photos + same questions through each version
smoke_test.py         3-turn test on a generated page
eval/answer_keys.json questions and expected facts per photo
```
