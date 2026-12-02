from PIL import Image, ImageDraw, ImageFont

# 1280x720 canvas; all content inside the central 720x720 square (x 280..1000)
# and inside the central 2:1 band (y 40..680), so square, 2:1 and 16:9 crops all keep it.
S = 2
W, H = 1280, 720
runs = [("v6", 19), ("c40", 18), ("t8k", 18), ("v6b", 15), ("repro", 18),
        ("graph", 19), ("sub", 18), ("deep\ns0", 21), ("deep\ns1", 18)]
bg, fg, accent, muted, gold = "#0f172a", "#f8fafc", "#38bdf8", "#94a3b8", "#fbbf24"
img = Image.new("RGB", (W * S, H * S), bg)
d = ImageDraw.Draw(img)


def font(name, size):
    return ImageFont.truetype(rf"C:\Windows\Fonts\{name}", size * S)


def center(text, y, f, fill, cx=640):
    w = d.textlength(text, font=f)
    d.text((cx * S - w / 2, y * S), text, font=f, fill=fill)


f_title = font("arialbd.ttf", 58)
f_sub = font("arial.ttf", 25)
f_val = font("arialbd.ttf", 24)
f_lab = font("arial.ttf", 21)
f_note = font("arial.ttf", 21)

center("Tokens, Not Tools", 80, f_title, fg)
center("Anatomy of a wall-clock-bound", 158, f_sub, muted)
center("SWE agent on Gemma 4 31B", 190, f_sub, muted)

x0, x1, ybase, ytop = 310, 970, 540, 290
lo, hi = 10, 22
slot = (x1 - x0) / len(runs)
bw = slot * 0.66


def ypos(v):
    return ybase - (v - lo) / (hi - lo) * (ybase - ytop)


for i, (name, v) in enumerate(runs):
    cx = x0 + slot * (i + 0.5)
    d.rectangle([(cx - bw / 2) * S, ypos(v) * S, (cx + bw / 2) * S, ybase * S], fill=accent)
    t = str(v)
    d.text((cx * S - d.textlength(t, font=f_val) / 2, (ypos(v) - 32) * S), t, font=f_val, fill=fg)
    for j, line in enumerate(name.split("\n")):
        d.text((cx * S - d.textlength(line, font=f_lab) / 2, (ybase + 8 + 24 * j) * S), line, font=f_lab, fill=muted)

d.line([(x0 * S, ybase * S), (x1 * S, ybase * S)], fill=muted, width=2 * S)
ym = ypos(18.2)
for x in range(int(x0), int(x1), 14):
    d.line([(x * S, ym * S), ((x + 7) * S, ym * S)], fill=gold, width=2 * S)
center("dashed line = mean 18.2 ± 1.6", 242, f_lab, gold)

center("Tasks solved of 40 per configuration:", 622, f_note, muted)
center("time, tools, thinking, prompts: one band", 646, f_note, muted)

out = r"C:\Users\xnikz\gemma4-agent\paper\cover_1280x720.png"
img.resize((W, H), Image.LANCZOS).save(out)

chk = Image.open(out).convert("RGB")
c = ImageDraw.Draw(chk)
c.rectangle([0, 40, 1279, 679], outline="red", width=3)      # 2:1 crop
c.rectangle([280, 0, 999, 719], outline="lime", width=3)     # square crop
chk.save(r"C:\Users\xnikz\AppData\Local\Temp\claude\582aea45ef00fb67\e862bfa4-ff27-4da2-804b-1d007e116894\scratchpad\crop_check2.png")
print(Image.open(out).size)
