"""生成手机端 PWA / 主屏幕图标：src/static/ 下的 icon-192/512、maskable、apple-touch-icon、favicon.ico。

用法：venv\\Scripts\\python.exe src\\make_app_icons.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "static"
OUT.mkdir(parents=True, exist_ok=True)

BASE = 1024
C1, C2 = (9, 28, 32), (26, 92, 80)          # 与页面 hero 深青绿同色系
WHITE = (244, 250, 248, 255)
TEXT = (169, 198, 192, 255)
ORANGE = (240, 161, 58, 255)


def _gradient():
    grad = Image.new("RGB", (BASE, BASE), C1)
    px = grad.load()
    for y in range(BASE):
        t = y / (BASE - 1)
        col = tuple(int(round(C1[i] + (C2[i] - C1[i]) * t)) for i in range(3))
        for x in range(BASE):
            px[x, y] = col
    return grad


def _draw_glyph(draw, scale=1.0, cx=BASE / 2, cy=BASE / 2):
    """在 1024 基准上画“打开的文献 + 橙色勾选角标”，按 scale 围绕中心缩放。"""
    def P(x, y):
        return (cx + (x - BASE / 2) * scale, cy + (y - BASE / 2) * scale)

    def box(x0, y0, x1, y1):
        return (*P(x0, y0), *P(x1, y1))

    def rr(x0, y0, x1, y1, r, fill):
        draw.rounded_rectangle(box(x0, y0, x1, y1), radius=max(2, int(r * scale)), fill=fill)

    # 书页
    rr(236, 286, 486, 760, 42, WHITE)
    rr(538, 286, 788, 760, 42, WHITE)
    # 文字线
    for i, y in enumerate((366, 430, 494, 558)):
        rr(286, y, 448 if i < 3 else 386, y + 26, 13, TEXT)
        rr(576, y, 738 if i < 3 else 676, y + 26, 13, TEXT)
    # 橙色勾选角标（白边 + 白勾）
    cx0, cy0 = P(778, 752)
    r_out, r_in = 122 * scale, 98 * scale
    draw.ellipse((cx0 - r_out, cy0 - r_out, cx0 + r_out, cy0 + r_out), fill=WHITE)
    draw.ellipse((cx0 - r_in, cy0 - r_in, cx0 + r_in, cy0 + r_in), fill=ORANGE)
    pts = [P(728, 754), P(764, 790), P(826, 716)]
    draw.line(pts, fill=(255, 255, 255, 255), width=max(3, int(26 * scale)), joint="curve")
    for px, py in (pts[0], pts[-1]):
        r = max(2, int(13 * scale))
        draw.ellipse((px - r, py - r, px + r, py + r), fill=(255, 255, 255, 255))


def _any_icon():
    """圆角透明底（PWA any 用途、主屏幕图标）。"""
    grad = _gradient().convert("RGBA")
    mask = Image.new("L", (BASE, BASE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, BASE - 1, BASE - 1), radius=232, fill=255)
    img = Image.new("RGBA", (BASE, BASE), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    _draw_glyph(ImageDraw.Draw(img))
    return img


def _full_bleed(scale=1.0):
    """满版方图（maskable / apple-touch-icon / favicon）：iOS 与安卓会自动裁圆角。"""
    img = _gradient().convert("RGBA")
    _draw_glyph(ImageDraw.Draw(img), scale=scale)
    return img


def main():
    any_icon = _any_icon()
    any_icon.resize((512, 512), Image.LANCZOS).save(OUT / "icon-512.png")
    any_icon.resize((192, 192), Image.LANCZOS).save(OUT / "icon-192.png")
    _full_bleed(0.68).resize((512, 512), Image.LANCZOS).save(OUT / "icon-512-maskable.png")
    _full_bleed(0.86).resize((180, 180), Image.LANCZOS).save(OUT / "apple-touch-icon.png")
    fav = _full_bleed(0.92)
    fav.save(OUT / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    for p in sorted(OUT.iterdir()):
        print(p.name, p.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
