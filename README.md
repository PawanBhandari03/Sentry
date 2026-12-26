# SnapSensei

**What does a photo cost inside an AI agent? Measured with Sentry.**

A homework tutor agent that reads a photo of a textbook page or a notebook, answers questions about it and quizzes you. Every model call, tool call and token is traced with **Sentry Agent Tracing**, and that trace is how the agent got **67% cheaper, 15x faster on follow-ups and just as accurate**.

![Python](https://img.shields.io/badge/python-3.11-blue) ![Gemini](https://img.shields.io/badge/model-gemini--3.5--flash--lite-orange) ![Sentry](https://img.shields.io/badge/traced%20with-Sentry-362D59) ![DEV challenge](https://img.shields.io/badge/DEV%20x%20Sentry-%23sentrychallenge-black)

- Demo video (1:52): https://youtu.be/MOG-5xMJauQ
- Live demo: https://snapsensei.onrender.com (free trial, or paste your own Gemini key)
- Replay every real run side by side: https://snapsensei.onrender.com/replay/
- Built for the [DEV x Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)

## The idea

A phone photo of one page costs about **1,100 input tokens** on Gemini. A naive agent attaches the photo to every model call, so it pays that bill again and again. Sentry made the bill visible, one span at a time, and the versions below are what I changed because of what it showed.

```mermaid
flowchart LR
    Q([Student question]) --> A["invoke_agent SnapSensei<br/>(one trace per question)"]
    A --> C1["chat: model decides"]
    C1 --> T["execute_tool read_page<br/>photo read once into notes"]
    T --> C2["chat: answer from notes<br/>(text only)"]
    C2 --> R([Answer])
    A -.->|grouped by session| S[(Sentry Conversation)]
    T -.->|read_fallback attribute| D[[Sentry dashboard]]
```

## Versions compared

| Version | Photo handling |
|---|---|
| `v1-naive` | Photo attached to every model request, default resolution |
| `v1-low` | Same, with `media_resolution=LOW` (266 tokens instead of ~1,100) |
| `v2-optimized` | LOW resolution; the photo is read **once** by `read_page`, and follow-ups use the saved notes |
| `v3-fixed` | V2 plus a more thorough `read_page` prompt (margins, side-bars, charts, handwriting) |
| `v4-final` | Read once at **default** resolution with the thorough prompt; follow-ups are text-only |
| `v5-fallback` | V4, plus: if Gemini refuses to transcribe the page (`finish_reason: RECITATION`, empty text), `read_page` re-reads it in its own words and records `snapsensei.read_fallback` on the tool span. **This is the app's Optimized mode.** |

```mermaid
flowchart LR
    V1["V1 naive<br/>photo on every call<br/>68/68"] --> V2["V2 low-res read once<br/>63/68, side box lost"]
    V2 --> V3["V3 fixed prompt<br/>67/68"]
    V3 --> V4["V4 full quality<br/>68/68, but 35/40 on unseen pages"]
    V4 --> V5["V5 RECITATION fallback<br/>68/68 and 39/40"]
```

### What V5 does when Gemini refuses to copy a page

```mermaid
sequenceDiagram
    participant U as Student
    participant A as Agent
    participant G as Gemini
    participant S as Sentry
    U->>A: photo + question
    A->>G: read_page (transcribe everything)
    G-->>A: status ok, empty text, finish_reason RECITATION
    A->>S: chat span shows the empty read
    A->>G: read the page again in your own words
    G-->>A: notes
    A->>S: tool span, snapsensei.read_fallback
    A->>G: answer from notes (text only)
    G-->>U: answer
```

## Results

17 page photos x 2 questions, each version run twice, per run:

| Version | Correct | Input tokens | Photo tokens | Follow-up (median) |
|---|---|---|---|---|
| V1 naive | 68/68 | 179,688 | 133,240 | 13.5 s |
| V5 final | 68/68 | 59,226 (-67%) | 18,717 (-86%) | 0.9 s |

Holdout, 10 photos the agent had never seen: V1 39/40, V4 35/40 (all 5 misses were RECITATION refusals), V5 39/40. Every run is on the replay site (`/replay/` of the live demo).

The configs are in `snapsensei/agent.py`.

## How it is traced

- `sentry_sdk.init(...)` with `GoogleGenAIIntegration`. Every Gemini request becomes a `gen_ai.chat` span with tokens and cost.
- Each student question is one `gen_ai.invoke_agent` span, started on a new trace (`sentry_sdk.new_trace()`).
- Each tool is a `gen_ai.execute_tool` span (`read_page`, `make_quiz`, `grade_answer`, `save_progress`).
- `set_conversation_id(...)` groups a whole homework session in Sentry's **Conversations** view.
- Custom attributes: `snapsensei.config`, `snapsensei.media_resolution`, `snapsensei.photo_input` and `snapsensei.text_input` (photo and text input tokens), `snapsensei.model_calls`, `snapsensei.turn_index`, `snapsensei.read_fallback`. These names avoid the word "token" on purpose: Sentry's default data scrubber drops any attribute whose key contains it.
- Image parts appear in Sentry as `[redacted content of type "image/jpeg"]`.

```mermaid
flowchart TB
    subgraph Spans
      IA[gen_ai.invoke_agent] --> CH[gen_ai.chat x N]
      IA --> TL[gen_ai.execute_tool]
    end
    CH --> AT["snapsensei.photo_input / text_input"]
    TL --> FB[snapsensei.read_fallback]
    Spans --> CV[Conversation view]
    AT --> DB[Dashboard: input tokens, photo tokens, calls, cost by version]
    FB --> DB
```

## Run it

You need Python 3.11+, a Sentry DSN and a Gemini API key (the free tier works).

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill in SENTRY_DSN and GEMINI_API_KEY
```

- **Web app:** `python server.py`, then open http://127.0.0.1:7860. Upload a page photo, pick Naive or Optimized, and chat. The right panel shows the per-turn token split (photo vs text) and a timeline of model and tool calls.
- **Quick test** without your own photo: `python smoke_test.py v1` (or `v2`). It draws a stand-in page and runs 3 turns.
- **Evaluation:** put photos in `photos/` and answer keys in `eval/answer_keys.json`, then run:

  ```bash
  python run_eval.py --versions v1,v1low,v2,v3,v4,v5 --repeat 2 --out final.json
  ```

  This writes `runs/final.json` and `runs/final.csv`. A turn counts as correct if the answer contains one of the expected strings. `--rescore` re-grades saved answers without calling the model.

The test photos are not in this repository.

## Files

```
snapsensei/agent.py   agent loop, tools, Sentry spans, version configs
server.py             FastAPI backend for the web app
web/                  home page + dashboard (HTML/CSS/JS)
run_eval.py           same photos + same questions through each version
tools/export_site.py  exports saved runs to docs/ (the replay site)
docs/                 static replay site, also served at /replay/
render.yaml           one-click Render deploy (free trial + bring-your-own Gemini key)
smoke_test.py         3-turn test on a generated page
eval/answer_keys.json questions and expected facts per photo
```
