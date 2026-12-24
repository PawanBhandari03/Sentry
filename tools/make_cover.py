"""Draws blog/cover.png (1000x420, DEV cover size): a page made of token tiles."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
W, H = 1000, 420
PAPER, INK, MUTED, RED = "#F3EEE4", "#17150F", "#6B6458", "#E2431D"


def font(name, size):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/" + name, size)
    except OSError:
        return ImageFont.load_default()


img = Image.new("RGB", (W, H), PAPER)
d = ImageDraw.Draw(img)

# left: a "page" drawn as a 29 x 38 grid of tiles (1,102 tiles = 1,102 tokens)
cols, rows, t, gap = 29, 38, 7, 2
x0, y0 = 60, (H - rows * (t + gap)) // 2
for r in range(rows):
    for c in range(cols):
        line = (r % 4) in (1, 2) and 2 <= c <= 26 - (r * 5 % 11)
        color = RED if line else "#E4DCCD"
        d.rectangle((x0 + c * (t + gap), y0 + r * (t + gap), x0 + c * (t + gap) + t, y0 + r * (t + gap) + t), fill=color)

tx = 380
d.text((tx, 70), "Pixels are tokens", font=font("segoeuib.ttf", 56), fill=INK)
d.text((tx, 150), "A photo of a homework page costs", font=font("segoeui.ttf", 30), fill=MUTED)
d.text((tx, 190), "1,102 tokens", font=font("segoeuib.ttf", 64), fill=RED)
d.text((tx, 275), "before you ask anything. My agent paid it", font=font("segoeui.ttf", 30), fill=MUTED)
d.text((tx, 315), "again on every call. Sentry showed me.", font=font("segoeui.ttf", 30), fill=MUTED)
out = ROOT / "blog" / "cover.png"
img.save(out)
print(out)
