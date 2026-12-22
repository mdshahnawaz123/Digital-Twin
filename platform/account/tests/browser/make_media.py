"""Turn the captured pictures into the small files the front page serves: python3 make_media.py <captured folder>"""
import shutil
import sys
from pathlib import Path

from PIL import Image

src, out = Path(sys.argv[1]), Path(__file__).resolve().parents[2] / "app" / "static" / "site"
out.mkdir(parents=True, exist_ok=True)


def save(name, width, target=None, crop=None, **kw):
    im = Image.open(src / f"{name}.png").convert("RGB")
    if crop:      # shares of the picture: left, top, right, bottom
        im = im.crop(tuple(round(v * s) for v, s in zip(crop, (im.width, im.height, im.width, im.height))))
    im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    f = out / (target or f"{name}.webp")
    im.save(f, **({"quality": 80, "method": 6} | kw))
    print(f"{f.name}: {im.width}x{im.height}, {f.stat().st_size // 1024} KB")


save("money", 1400)
save("money-phone", 780)
save("client-phone", 600)
save("report-4", 1400, "floor-plan.webp", crop=(0.035, 0.28, 0.985, 0.685))
for i in range(1, 7):
    save(f"report-{i}", 1400)
save("og", 1200, "og.jpg", quality=82)
shutil.copy(src / "sample-report.pdf", out / "sample-report.pdf")
