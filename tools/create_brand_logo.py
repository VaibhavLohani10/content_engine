from PIL import Image, ImageDraw, ImageFont
import math
import os

out = os.path.join('branding', 'logo.png')
os.makedirs(os.path.dirname(out), exist_ok=True)
W = H = 1200
img = Image.new('RGBA', (W, H), (255, 255, 255, 0))
d = ImageDraw.Draw(img)

cx, cy = W / 2, H / 2
r = 520
bg = (13, 44, 94, 255)
d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=bg)

accent = (247, 198, 75, 255)
for x0, y0, r0 in [(150, 150, 120), (1040, 150, 100), (1100, 900, 120)]:
    d.ellipse((x0 - r0, y0 - r0, x0 + r0, y0 + r0), fill=accent)

for sx, sy, scale in [(220, 160, 1.0), (450, 100, 0.9), (970, 220, 1.1), (760, 110, 0.8), (1030, 510, 1.0), (170, 700, 0.9)]:
    star = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = 36 if i % 2 == 0 else 16
        x = sx + math.cos(ang) * rad * scale
        y = sy + math.sin(ang) * rad * scale
        star.append((x, y))
    d.polygon(star, fill=accent)

for box in [(210, 170, 560, 340), (520, 210, 920, 380)]:
    d.ellipse((box[0], box[1], box[2], box[3]), fill=(252, 250, 250, 255))

try:
    font_big = ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf', 260)
    font_med = ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf', 240)
    font_small = ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf', 220)
except Exception:
    font_big = ImageFont.load_default()
    font_med = ImageFont.load_default()
    font_small = ImageFont.load_default()

blue = (13, 44, 94, 255)
coral = (246, 112, 86, 255)
for text, font, color, y in [
    ('English', font_big, blue, 340),
    ('Made', font_big, blue, 510),
    ('Playful', font_small, coral, 690),
]:
    bbox = d.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    tx = (W - tw) / 2
    d.text((tx, y - 90), text, font=font, fill=color)

# add rounded white base cards behind the words to mimic the branding style
for y in [340, 510, 690]:
    d.rounded_rectangle((180, y - 100, 1020, y + 110), radius=60, fill=(255, 255, 255, 255))

# open book shape
book_left = 250
book_right = 950
book_top = 780
book_bottom = 1030
page_color = (245, 242, 240, 255)
for i in range(0, 200, 12):
    x = book_left + i
    d.rounded_rectangle((x, book_top, x + 20, book_bottom), radius=10, fill=page_color, outline=(0, 0, 0, 20))
    d.rounded_rectangle((book_right - i, book_top, book_right - i + 20, book_bottom), radius=10, fill=page_color, outline=(0, 0, 0, 20))
for y in range(book_top, book_bottom, 10):
    d.line((W / 2 - 10, y, W / 2 + 10, y), fill=(227, 190, 50, 255), width=3)
for x in [book_left, book_right]:
    d.line((x, book_top, x, book_bottom), fill=(23, 48, 88, 255), width=10)

for x, y in [(160, 905), (1040, 905)]:
    d.line((x, y, x + 50, y + 30), fill=accent, width=8)
    d.line((x + 50, y + 30, x + 90, y + 20), fill=accent, width=8)

img.save(out)
print(f'created {out}')
