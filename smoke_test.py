"""Smoke test: one traced conversation on a stand-in page (no real photos needed).
Usage: python smoke_test.py [v1|v2] [path-to-photo]
"""
import io
import sys

import sentry_sdk
from PIL import Image, ImageDraw, ImageFont

from snapsensei.agent import V1, V2, Session, SnapSensei, init_sentry


def stand_in_page() -> bytes:
    img = Image.new("RGB", (3000, 2250), (245, 240, 230))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 70)
    except Exception:
        font = ImageFont.load_default()
    lines = ["Chapter 4: Quadratic Equations", "",
             "A quadratic equation has the form ax^2 + bx + c = 0.",
             "Roots: x = (-b +/- sqrt(b^2 - 4ac)) / 2a",
             "Example: x^2 - 5x + 6 = 0 gives x = 2 and x = 3.",
             "Exercise 4.1: Solve 2x^2 + 3x - 2 = 0."]
    for i, t in enumerate(lines):
        d.text((150, 200 + i * 110), t, fill=(20, 20, 20), font=font)
    b = io.BytesIO()
    img.save(b, "JPEG", quality=90)
    return b.getvalue()


if __name__ == "__main__":
    which = (sys.argv[1] if len(sys.argv) > 1 else "v1").lower()
    cfg = V1 if which == "v1" else V2
    init_sentry(environment="smoke-test")
    agent = SnapSensei(cfg)
    s = Session(cfg=cfg)
    if len(sys.argv) > 2:
        s.image = open(sys.argv[2], "rb").read()
    else:
        s.image = stand_in_page()
    for q in ["What is this page about?", "Solve exercise 4.1 step by step.", "Quiz me with 2 questions."]:
        ans, st = agent.ask(s, q)
        print(f"\nQ: {q}\nA: {ans[:300]}\n   -> calls={st.model_calls} tools={st.tool_calls} "
              f"in={st.input_tokens} (image={st.image_tokens}) out={st.output_tokens} {st.seconds:.1f}s")
    sentry_sdk.flush(timeout=15)
    print("\nflushed to Sentry; conversation:", s.session_id)
