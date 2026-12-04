# -*- coding: utf-8 -*-
"""生成程序图标 g10s.ico（深色遥控器 + 橙色圆环 + 麦克风）。"""
import os
from PIL import Image, ImageDraw

BASE = os.path.dirname(os.path.abspath(__file__))
SIZE = 256
DARK = (26, 26, 30, 255)
ORANGE = (255, 122, 26, 255)
GREY = (200, 200, 205, 255)


def draw(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256.0

    def r(*v):
        return [x * s for x in v]

    # 圆角矩形机身
    d.rounded_rectangle(r(56, 12, 200, 244), radius=46 * s, fill=DARK)
    # 橙色圆环（遥控器的方向环）
    d.ellipse(r(76, 56, 180, 160), outline=ORANGE, width=int(13 * s))
    # 麦克风
    d.rounded_rectangle(r(114, 84, 142, 128), radius=14 * s, fill=ORANGE)
    d.arc(r(101, 96, 155, 146), start=0, end=180, fill=ORANGE, width=int(8 * s))
    d.line(r(128, 146, 128, 160), fill=ORANGE, width=int(8 * s))
    d.line(r(112, 161, 144, 161), fill=ORANGE, width=int(8 * s))
    # 机身下方两个小按键
    d.rounded_rectangle(r(92, 186, 164, 204), radius=9 * s, fill=(70, 70, 78, 255))
    d.rounded_rectangle(r(92, 214, 164, 232), radius=9 * s, fill=(70, 70, 78, 255))
    return img


def main() -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [draw(n) for n in sizes]
    out = os.path.join(BASE, "g10s.ico")
    imgs[-1].save(out, format="ICO", sizes=[(n, n) for n in sizes])
    png = os.path.join(BASE, "g10s.png")
    imgs[-1].save(png)
    print("wrote", out, os.path.getsize(out), "bytes;", png)


if __name__ == "__main__":
    main()