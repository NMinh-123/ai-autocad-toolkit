"""Sinh app.ico đơn giản (khung bản vẽ + tia AI) bằng Pillow, để không phải lưu file nhị phân trong repo."""
import sys

from PIL import Image, ImageDraw


def draw(n: int) -> Image.Image:
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = max(2, n // 6)
    d.rounded_rectangle([0, 0, n - 1, n - 1], radius=r, fill=(180, 95, 60, 255))
    m, w = n * 0.2, max(1, n // 14)
    d.rectangle([m, m, n - m, n - m], outline=(255, 255, 255, 255), width=w)          # khung bản vẽ
    d.line([m, n - m, n - m, m], fill=(255, 255, 255, 255), width=w)                  # đường chéo
    c, s = n * 0.68, n * 0.13
    d.polygon([(c, c - s), (c + s * 0.3, c - s * 0.3), (c + s, c), (c + s * 0.3, c + s * 0.3),
               (c, c + s), (c - s * 0.3, c + s * 0.3), (c - s, c), (c - s * 0.3, c - s * 0.3)],
              fill=(255, 236, 200, 255))                                              # tia AI
    return im


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "app.ico"
    sizes = [16, 24, 32, 48, 64, 128, 256]
    draw(256).save(out, sizes=[(s, s) for s in sizes])
    print("icon:", out)
