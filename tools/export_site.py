"""Export saved eval runs into docs/data.json for the static replay site (docs/index.html).

Usage: python tools/export_site.py [--photos]
  --photos  also write small JPEG copies of the page photos into docs/pages/ (only after the
            photos have been cleared for publishing).
Reads runs/final.json (+ eval/answer_keys.json) and, if present, runs/holdout.json
(+ eval/holdout_keys.json). Nothing private is exported: no conversation ids, no user ids.
"""
import json, sys, statistics
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

VERSIONS = {
    "v1-naive":     ("V1 naive", "Photo attached to every model call, default resolution."),
    "v1-low":       ("V1 low", "Same as V1, photo sent at media_resolution LOW."),
    "v2-optimized": ("V2", "Read the photo once at LOW into notes; follow-ups use the notes."),
    "v3-fixed":     ("V3", "V2 with a thorough reading prompt."),
    "v4-final":     ("V4", "Read the photo once at full quality into detailed notes; follow-ups text-only."),
    "v5-fallback":  ("V5", "V4, plus: if Gemini refuses to transcribe the page (RECITATION), re-read it in its own words."),
}
FINAL = "v5-fallback"


def num(x, f=int):
    try:
        return f(x)
    except (TypeError, ValueError):
        return 0


def load(results, keys):
    rows = json.loads((ROOT / results).read_text(encoding="utf-8"))
    ks = json.loads((ROOT / keys).read_text(encoding="utf-8"))
    return rows, ks


def summarise(rows):
    """Per-run averages per version, over photos that finished in every version (like the web app)."""
    failed = {r["photo"] for r in rows if r.get("error")}
    count = defaultdict(int)
    for r in rows:
        count[(r["photo"], r["version"])] += 1
    full = max(count.values(), default=0)
    vs = {r["version"] for r in rows}
    done = {p for p in {r["photo"] for r in rows} if all(count[(p, v)] == full for v in vs)}
    rows = [r for r in rows if r["photo"] in done and r["photo"] not in failed]
    out = {}
    for v in VERSIONS:
        rs = [r for r in rows if r["version"] == v]
        if not rs:
            continue
        reps = len({r["rep"] for r in rs}) or 1
        t2 = [num(r["seconds"], float) for r in rs if str(r["turn"]) == "2"]
        out[v] = {
            "photos": len({r["photo"] for r in rs}),
            "runs": reps,
            "correct": sum(r["correct"] in (True, "True") for r in rs),
            "questions": len(rs),
            "input_tokens": round(sum(num(r["input_tokens"]) for r in rs) / reps),
            "image_tokens": round(sum(num(r["image_tokens"]) for r in rs) / reps),
            "output_tokens": round(sum(num(r["output_tokens"]) for r in rs) / reps),
            "model_calls": round(sum(num(r["model_calls"]) for r in rs) / reps),
            "seconds": round(sum(num(r["seconds"], float) for r in rs) / reps, 1),
            "followup_median_s": round(statistics.median(t2), 1) if t2 else None,
        }
    return out


def conversations(rows, ks, holdout):
    by = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
    for r in rows:
        by[r["photo"]][r["version"]][str(r["rep"])][str(r["turn"])] = r
    photos = []
    for photo in sorted(by):
        k = ks.get(photo, {})
        entry = {
            "id": photo.rsplit(".", 1)[0], "subject": k.get("subject", ""), "holdout": holdout,
            "questions": [t["q"] for t in k.get("turns", [])],
            "runs": {},
        }
        for v, reps in by[photo].items():
            entry["runs"][v] = []
            for rep in sorted(reps):
                turns = []
                for t in sorted(reps[rep]):
                    r = reps[rep][t]
                    turns.append({
                        "answer": r.get("answer") or "", "correct": r["correct"] in (True, "True"),
                        "error": bool(r.get("error")),
                        "input": num(r["input_tokens"]), "image": num(r["image_tokens"]),
                        "output": num(r["output_tokens"]), "calls": num(r["model_calls"]),
                        "retries": num(r.get("retries")), "seconds": num(r["seconds"], float),
                    })
                entry["runs"][v].append(turns)
        photos.append(entry)
    return photos


def main():
    data = {"model": "gemini-3.5-flash-lite",
            "versions": {v: {"label": a, "about": b} for v, (a, b) in VERSIONS.items()}, "final": FINAL}
    rows, ks = load("runs/final.json", "eval/answer_keys.json")
    data["summary"] = summarise(rows)
    photos = conversations(rows, ks, False)
    if (ROOT / "runs/holdout.json").exists():
        hrows, hks = load("runs/holdout.json", "eval/holdout_keys.json")
        data["holdout_summary"] = summarise(hrows)
        photos += conversations(hrows, hks, True)
    data["photos"] = photos
    DOCS.mkdir(exist_ok=True)
    (DOCS / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"docs/data.json: {len(photos)} photos, {(DOCS / 'data.json').stat().st_size // 1024} KB")

    if "--photos" in sys.argv:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = None
        (DOCS / "pages").mkdir(exist_ok=True)
        for p in photos:
            src = ROOT / "photos" / f"{p['id']}.jpg"
            im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
            w, h = im.size
            im = im.crop((0, 0, w, int(h * 0.92)))  # drop the bottom strip: book footers name the book
            im.thumbnail((900, 900))
            im.save(DOCS / "pages" / f"{p['id']}.jpg", quality=80)  # saved without EXIF
        print("docs/pages/: photos written")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
