"""Картинки экономики. Рисуются кодом через Pillow (бесплатно, без нейросети), морской стиль.

Если Pillow не установлен, функции возвращают None, и бот отвечает текстом."""

import math
from functools import lru_cache
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:  # без Pillow просто нет картинок
    Image = None


ASSETS = Path(__file__).parent / "assets"
W, H = 1000, 560
SKY, SEA, DEEP = (125, 211, 252), (14, 116, 178), (8, 47, 89)


@lru_cache(maxsize=8)
def _font(size: int, bold: bool = True):
    return ImageFont.truetype(str(ASSETS / ("font-bold.otf" if bold else "font.otf")), size)


@lru_cache(maxsize=32)
def _icon(name: str, size: int):
    path = ASSETS / f"{name}.png"
    if not path.exists():
        return None
    img = Image.open(path).convert("RGBA")
    scale = size / max(img.size)
    return img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def _sea_background() -> "Image.Image":
    """Небо сверху, море снизу, солнце и несколько волн."""
    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        a, b = (SKY, SEA) if t < 0.6 else (SEA, DEEP)
        k = t / 0.6 if t < 0.6 else (t - 0.6) / 0.4
        px.line([(0, y), (W, y)], fill=tuple(round(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((W - 230, -150, W + 30, 110), fill=(255, 250, 225, 170))
    glow = glow.filter(ImageFilter.GaussianBlur(40))
    img.paste(glow, (0, 0), glow)
    sun = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sun).ellipse((W - 150, -70, W - 10, 70), fill=(255, 251, 235, 255))
    sun = sun.filter(ImageFilter.GaussianBlur(3))
    img.paste(sun, (0, 0), sun)
    clouds = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(clouds)
    for cx0, cy0, k in ((560, 40, 1.0), (380, 110, 0.7)):
        for dx, dy, rr in ((0, 10, 26), (28, 0, 34), (62, 8, 28), (90, 16, 20)):
            rr = rr * k
            cd.ellipse((cx0 + dx * k - rr, cy0 + dy * k - rr, cx0 + dx * k + rr, cy0 + dy * k + rr),
                       fill=(255, 255, 255, 120))
    clouds = clouds.filter(ImageFilter.GaussianBlur(2))
    img.paste(clouds, (0, 0), clouds)
    waves = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    wd = ImageDraw.Draw(waves)
    for n, (base, amp, alpha) in enumerate(((H - 150, 12, 40), (H - 100, 16, 55), (H - 50, 10, 70))):
        points = [(x, base + amp * math.sin(x / 70 + n * 1.7)) for x in range(0, W + 10, 10)]
        wd.polygon(points + [(W, H), (0, H)], fill=(255, 255, 255, alpha))
    img.paste(waves, (0, 0), waves)
    return img


def _text(d, xy, text, size, fill=(255, 255, 255), bold=True, shadow=True):
    font = _font(size, bold)
    if shadow:
        d.text((xy[0] + 2, xy[1] + 3), text, font=font, fill=(3, 37, 76, 120))
    d.text(xy, text, font=font, fill=fill)
    return d.textlength(text, font=font)


def _clean(text: str) -> str:
    """Шрифт карточки не умеет эмодзи и экзотические символы: убираем их, чтобы не было квадратиков."""
    return " ".join("".join(ch for ch in text or "" if ord(ch) < 0x2190 and ch.isprintable()).split())


def _fit(d, text: str, size: int, width: int, bold: bool = True) -> tuple[str, int]:
    """Уменьшает шрифт (и обрезает), чтобы длинная кличка влезла."""
    while size > 22 and d.textlength(text, font=_font(size, bold)) > width:
        size -= 2
    while d.textlength(text, font=_font(size, bold)) > width and len(text) > 3:
        text = text[:-2] + "…"
    return text, size
