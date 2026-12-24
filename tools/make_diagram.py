"""Draws blog/diagram.png: where the photo is paid for, V1 naive vs V4 final."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
W, H = 1600, 900
PAPER, INK, MUTED, RED, GREEN, LINE = "#F3EEE4", "#17150F", "#6B6458", "#E2431D", "#1F5A40", "#D8D0C0"
FONTS = "C:/Windows/Fonts/"


def font(name, size):
    try:
        return ImageFont.truetype(FONTS + name, size)
    except OSError:
        return ImageFont.load_default()


H1, H2, BODY, SMALL = font("segoeuib.ttf", 40), font("segoeuib.ttf", 28), font("segoeui.ttf", 24), font("segoeui.ttf", 20)
img = Image.new("RGB", (W, H), PAPER)
d = ImageDraw.Draw(img)


def box(x, y, w, h, title, sub="", photo=False, fill="#FFFFFF"):
    d.rounded_rectangle((x, y, x + w, y + h), 14, fill=fill, outline=RED if photo else LINE, width=3 if photo else 2)
    d.text((x + 18, y + 14), title, font=BODY, fill=INK)
    if sub:
        d.text((x + 18, y + 48), sub, font=SMALL, fill=RED if photo else MUTED)


def arrow(x1, y, x2):
    d.line((x1, y, x2 - 10, y), fill=MUTED, width=3)
    d.polygon([(x2, y), (x2 - 14, y - 8), (x2 - 14, y + 8)], fill=MUTED)


d.text((60, 40), "Where the photo gets paid for", font=H1, fill=INK)
d.text((60, 96), "Each box is one Gemini call, traced in Sentry as a gen_ai.chat span. Red = the photo is in that call.",
       font=BODY, fill=MUTED)


def lane(y, label, tag, color, turns):
    d.text((60, y), label, font=H2, fill=color)
    d.text((60, y + 40), tag, font=SMALL, fill=MUTED)
    for row, (q, calls) in enumerate(turns):
        yy = y + 90 + row * 120
        d.text((60, yy + 26), q, font=BODY, fill=INK)
        x = 300
        for i, (title, sub, photo) in enumerate(calls):
            box(x, yy, 300, 86, title, sub, photo)
            if i < len(calls) - 1:
                arrow(x + 300, yy + 43, x + 340)
            x += 340


lane(150, "V1 naive", "photo attached to every request", RED, [
    ("Question 1", [("agent call", "photo 1,102 tok", True), ("read_page tool", "photo 1,102 tok", True),
                    ("answer call", "photo 1,102 tok", True)]),
    ("Question 2", [("answer call", "photo x2: history + new", True)]),
])
lane(500, "V4 final", "photo read once at full quality, then notes", GREEN, [
    ("Question 1", [("agent call", "text only", False), ("read_page tool", "photo 1,102 tok, once", True),
                    ("answer call", "notes (text)", False)]),
    ("Question 2", [("answer call", "notes (text), no photo", False)]),
])
d.line((60, 470, W - 60, 470), fill=LINE, width=2)
out = ROOT / "blog" / "diagram.png"
out.parent.mkdir(exist_ok=True)
img.save(out)
print(out)
