"""Summarise an eval results file into the numbers used in the post.

    python tools/analyze.py runs/final.json [--keys eval/answer_keys.json]

Totals are per run (averaged over repeats). Accuracy counts every turn of every run.
"page-only" accuracy leaves out questions the model can answer without reading the page.
"""
import argparse
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
ORDER = ["v1-naive", "v1-low", "v2-optimized", "v3-fixed", "v4-final"]


def main():
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--keys", default="eval/answer_keys.json")
    a = ap.parse_args()
    rows = json.loads(Path(a.results).read_text(encoding="utf-8"))
    keys = json.loads((ROOT / a.keys).read_text(encoding="utf-8"))
    page_only = {(p, i + 1): t.get("page_only", True) for p, v in keys.items() for i, t in enumerate(v["turns"])}

    versions = [v for v in ORDER if any(r["version"] == v for r in rows)]
    print("| version | correct | page-only correct | input tok/run | photo tok/run | output tok/run "
          "| model calls/run | follow-up median s | follow-up avg input tok | retries | errors |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for v in versions:
        rs = [r for r in rows if r["version"] == v]
        reps = len({r["rep"] for r in rs})
        po = [r for r in rs if page_only.get((r["photo"], r["turn"]), True)]
        t2 = [r for r in rs if r["turn"] > 1 and not r["error"]]
        per = lambda k: round(sum(r[k] for r in rs) / reps)
        print(f"| {v} | {sum(r['correct'] for r in rs)}/{len(rs)} | {sum(r['correct'] for r in po)}/{len(po)} "
              f"| {per('input_tokens'):,} | {per('image_tokens'):,} | {per('output_tokens'):,} | {per('model_calls')} "
              f"| {median(r['seconds'] for r in t2):.1f} | {round(sum(r['input_tokens'] for r in t2) / len(t2)):,} "
              f"| {sum(r.get('retries', 0) for r in rs)} | {sum(bool(r['error']) for r in rs)} |")

    print("\nMisses (photo, version, rep, turn: answer start):")
    for r in rows:
        if not r["correct"]:
            print(f"- {r['photo']} {r['version']} rep{r['rep']} t{r['turn']}: "
                  f"{(r['error'] or r['answer'])[:140].replace(chr(10), ' ')}")


if __name__ == "__main__":
    main()
