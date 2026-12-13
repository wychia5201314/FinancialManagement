"""Made-up SimplyGo history screens (for tests and trying out)."""

import io

LINES = [
    ("Transactions", "title"),
    ("Card balance $12.35", "small"),
    ("Thu, 11 Dec 2026", "head"),
    ("Bus 190                     -$1.28", "row"),
    ("Opp Blk 123 > Orchard Stn", "small"),
    ("08:15 AM", "small"),
    ("MRT                         -$1.79", "row"),
    ("Orchard > Bukit Panjang", "small"),
    ("06:30 PM", "small"),
    ("Top-up                     +$20.00", "row"),
    ("12:02 PM", "small"),
    ("Wed, 10 Dec 2026", "head"),
    ("Bus 972                     -$0.99", "row"),
    ("Bt Panjang Int > Choa Chu Kang", "small"),
    ("07:58 AM", "small"),
]


def text() -> str:
    return "\n".join(t for t, _ in LINES)


def png() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    base = "/usr/share/fonts/truetype/dejavu/DejaVuSans"
    fonts = {
        "title": ImageFont.truetype(f"{base}-Bold.ttf", 44),
        "head": ImageFont.truetype(f"{base}-Bold.ttf", 34),
        "row": ImageFont.truetype(f"{base}.ttf", 36),
        "small": ImageFont.truetype(f"{base}.ttf", 30),
    }
    img = Image.new("RGB", (1080, 120 + 78 * len(LINES)), "white")
    d = ImageDraw.Draw(img)
    y = 60
    for t, style in LINES:
        if style == "row":
            name, amount = t.split()[0:-1], t.split()[-1]
            d.text((60, y), " ".join(name), fill=(20, 20, 20), font=fonts["row"])
            d.text((1020, y), amount, fill=(20, 20, 20), font=fonts["row"], anchor="ra")
        else:
            d.text(
                (60, y), t, fill=(90, 90, 90) if style == "small" else (0, 0, 0), font=fonts[style]
            )
        y += 78
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
