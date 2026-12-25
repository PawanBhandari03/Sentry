"""Runs the SAME photos and SAME questions through V1 and V2 and records tokens, time and accuracy.

Answer keys live in eval/answer_keys.json (written after the photos arrive):
{
  "01_textbook_science.jpg": {
    "subject": "...",
    "turns": [
      {"q": "What is this page about?",            "must_contain_any": ["photosynthesis"]},
      {"q": "What gas do plants take in?",          "must_contain_any": ["carbon dioxide", "co2"]}
    ]
  }
}
A turn is correct if the answer contains at least one of its `must_contain_any` strings
(case-insensitive). No LLM judge, so scoring is the same for V1 and V2.

Usage: python run_eval.py [--versions v1,v2] [--only 01_textbook_science.jpg] [--repeat 1]
Output: runs/results.json and runs/results.csv
"""
import argparse
import csv
import json
import re
import time
from pathlib import Path

import sentry_sdk

from snapsensei.agent import V1, V1_LOW, V2, V3, V4, V5, Config, Session, SnapSensei, init_sentry

ROOT = Path(__file__).parent
PHOTOS = ROOT / "photos"
KEYS = ROOT / "eval" / "answer_keys.json"
OUT = ROOT / "runs"
RESULTS = "results.json"


def correct(answer: str, turn: dict) -> bool:
    # ignore markdown emphasis so "**30** large" matches "30 large"
    a = (answer or "").lower().replace("*", "").replace("_", " ")
    # ignore LaTeX wrapping so "$81\text{ cm}$" matches "81 cm" and "$10\%$" matches "10%"
    a = re.sub(r"\\text\{([^}]*)\}", r"\1", a).replace("\\%", "%").replace("$", "")
    a = " ".join(a.split())
    return any(s.lower() in a for s in turn.get("must_contain_any", []))


def save(rows):
    OUT.mkdir(exist_ok=True)
    (OUT / RESULTS).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if rows:
        with open(OUT / RESULTS.replace(".json", ".csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), restval="")
            w.writeheader()
            w.writerows(rows)


def run(versions: list[Config], only: str | None, repeat: int, append: bool = False, resume: bool = False):
    keys = json.loads(KEYS.read_text(encoding="utf-8"))
    rows = []
    if resume and (OUT / RESULTS).exists():  # keep finished conversations, redo unfinished ones
        old = json.loads((OUT / RESULTS).read_text(encoding="utf-8"))
        n_turns = {p: len(v["turns"]) for p, v in keys.items()}
        cnt = {}
        for r in old:
            if r["error"]:  # a conversation with any failed turn is redone
                cnt[(r["photo"], r["version"], r["rep"])] = -999
            cnt[(r["photo"], r["version"], r["rep"])] = cnt.get((r["photo"], r["version"], r["rep"]), 0) + 1
        done_convs = {k for k, c in cnt.items() if c == n_turns.get(k[0])}
        rows = [r for r in old if (r["photo"], r["version"], r["rep"]) in done_convs]
        print(f"resume: {len(done_convs)} finished conversations kept", flush=True)
    finished = {(r["photo"], r["version"], r["rep"]) for r in rows}
    failed_streak = 0
    for photo, spec in keys.items():
        if only and photo != only:
            continue
        data = (PHOTOS / photo).read_bytes()
        for cfg in versions:
            for rep in range(repeat):
                if (photo, cfg.name, rep) in finished:
                    continue
                s = Session(cfg=cfg, image=data, user_id=f"eval_{cfg.name}")
                s.mime = "image/png" if photo.lower().endswith(".png") else "image/jpeg"
                agent = SnapSensei(cfg)
                for i, turn in enumerate(spec["turns"], 1):
                    try:
                        ans, st = agent.ask(s, turn["q"])
                        err = ""
                    except Exception as exc:  # keep going, record the failure honestly
                        ans, st, err = "", None, f"{type(exc).__name__}: {str(exc)[:120]}"
                    ok = correct(ans, turn) if not err else False
                    row = {
                        "photo": photo, "version": cfg.name, "rep": rep, "turn": i,
                        "question": turn["q"], "correct": ok, "error": err,
                        "input_tokens": st.input_tokens if st else 0,
                        "image_tokens": st.image_tokens if st else 0,
                        "output_tokens": st.output_tokens if st else 0,
                        "model_calls": st.model_calls if st else 0,
                        "tool_calls": st.tool_calls if st else 0,
                        "tool_errors": st.tool_errors if st else 0,
                        "retries": st.retries if st else 0,
                        "seconds": round(st.seconds, 2) if st else 0,
                        "conversation": s.session_id, "answer": ans[:500],
                    }
                    rows.append(row)
                    print(f"{photo:34} {cfg.name:13} t{i} ok={ok!s:5} in={row['input_tokens']:6} "
                          f"img={row['image_tokens']:5} {row['seconds']:5.1f}s {err}", flush=True)
                    time.sleep(1)
                save(rows)  # after every finished conversation
                failed_streak = failed_streak + 1 if all(r["error"] for r in rows[-len(spec["turns"]):]) else 0
                if failed_streak >= 3:  # e.g. the free tier's daily request limit: stop instead of burning through
                    print("3 conversations in a row failed completely; stopping. Re-run with --resume later.", flush=True)
                    summarize(rows)
                    sentry_sdk.flush(timeout=30)
                    return
    OUT.mkdir(exist_ok=True)
    if append and (OUT / RESULTS).exists():  # keep other versions' rows, replace these versions
        done = {(r["version"], r["photo"]) for r in rows}  # replace only the (version, photo) pairs just run
        old = json.loads((OUT / RESULTS).read_text(encoding="utf-8"))
        rows = [r for r in old if (r["version"], r["photo"]) not in done] + rows
    save(rows)
    summarize(rows)
    sentry_sdk.flush(timeout=30)


def summarize(rows):
    print("\n=== SUMMARY (per version) ===")
    for v in sorted({r["version"] for r in rows}):
        rs = [r for r in rows if r["version"] == v]
        n = len(rs)
        print(f"{v:13} turns={n:3} accuracy={sum(r['correct'] for r in rs)/n:6.1%} "
              f"input_tokens={sum(r['input_tokens'] for r in rs):7} image_tokens={sum(r['image_tokens'] for r in rs):7} "
              f"output_tokens={sum(r['output_tokens'] for r in rs):6} seconds={sum(r['seconds'] for r in rs):7.1f} "
              f"errors={sum(bool(r['error']) for r in rs)}")


def rescore():
    """Re-grade saved answers with the current keys/grader (no model calls)."""
    keys = json.loads(KEYS.read_text(encoding="utf-8"))
    rows = json.loads((OUT / RESULTS).read_text(encoding="utf-8"))
    for r in rows:
        turn = keys[r["photo"]]["turns"][r["turn"] - 1]
        r["correct"] = correct(r["answer"], turn) if not r["error"] else False
    (OUT / RESULTS).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(OUT / RESULTS.replace(".json", ".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), restval="")
        w.writeheader()
        w.writerows(rows)
    summarize(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rescore", action="store_true")
    ap.add_argument("--out", help="results file name in runs/, e.g. final.json")
    ap.add_argument("--append", action="store_true", help="keep rows of versions not being run")
    ap.add_argument("--resume", action="store_true", help="skip conversations already finished in --out")
    ap.add_argument("--keys", help="answer keys file, default eval/answer_keys.json")
    ap.add_argument("--versions", default="v1,v2")
    ap.add_argument("--only")
    ap.add_argument("--repeat", type=int, default=1)
    a = ap.parse_args()
    if a.out:
        RESULTS = a.out
    if a.keys:
        KEYS = ROOT / a.keys
    if a.rescore:
        rescore()
        raise SystemExit
    cfgs = {"v1": V1, "v1low": V1_LOW, "v2": V2, "v3": V3, "v4": V4, "v5": V5}
    init_sentry(environment="eval")
    run([cfgs[v] for v in a.versions.split(",")], a.only, a.repeat, a.append, a.resume)
