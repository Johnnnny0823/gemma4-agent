from PIL import Image, ImageDraw, ImageFont

S = 2560 / 560
W, H = 560, 315
runs = [("v6", 19), ("c40", 18), ("t8k", 18), ("v6b", 15), ("repro", 18),
        ("graph", 19), ("sub", 18), ("deep\ns0", 21), ("deep\ns1", 18)]
bg, fg, accent, muted, gold = "#0f172a", "#f8fafc", "#38bdf8", "#94a3b8", "#fbbf24"

img = Image.new("RGB", (int(W * S), int(H * S)), bg)
d = ImageDraw.Draw(img)


def font(name, size):
    return ImageFont.truetype(rf"C:\Windows\Fonts\{name}", int(size * S))


f_title, f_sub = font("arialbd.ttf", 27), font("arial.ttf", 11.5)
f_val, f_lab, f_note = font("arialbd.ttf", 10.5), font("arial.ttf", 9.5), font("arial.ttf", 9.5)

d.text((40 * S, 30 * S), "Tokens, Not Tools", font=f_title, fill=fg)
d.text((40 * S, 68 * S), "Anatomy of a wall-clock-bound SWE agent on Gemma 4 31B", font=f_sub, fill=muted)

# bar chart area
x0, x1, ybase, ytop = 44, 516, 250, 118
lo, hi = 10, 22.5
n = len(runs)
slot = (x1 - x0) / n
bw = slot * 0.62


def ypos(v):
    return ybase - (v - lo) / (hi - lo) * (ybase - ytop)


for i, (name, v) in enumerate(runs):
    cx = x0 + slot * (i + 0.5)
    d.rectangle([(cx - bw / 2) * S, ypos(v) * S, (cx + bw / 2) * S, ybase * S], fill=accent)
    t = str(v)
    tw = d.textlength(t, font=f_val)
    d.text((cx * S - tw / 2, (ypos(v) - 15) * S), t, font=f_val, fill=fg)
    for j, line in enumerate(name.split("\n")):
        lw = d.textlength(line, font=f_lab)
        d.text((cx * S - lw / 2, (ybase + 4 + 11 * j) * S), line, font=f_lab, fill=muted)

d.line([(x0 * S, ybase * S), (x1 * S, ybase * S)], fill=muted, width=int(S))
ym = ypos(18.2)
for x in range(int(x0), int(x1), 8):
    d.line([(x * S, ym * S), ((x + 4) * S, ym * S)], fill=gold, width=int(S))
lab = "mean 18.2 ± 1.6"
d.text((x1 * S - d.textlength(lab, font=f_lab), 92 * S), lab, font=f_lab, fill=gold)

d.text((40 * S, 277 * S), "Tasks solved of 40: time, tools, thinking and prompts all land in one band",
       font=f_note, fill=muted)

out = r"C:\Users\xnikz\gemma4-agent\paper\cover_1280x720.png"
img.resize((1280, 720), Image.LANCZOS).save(out)
print(Image.open(out).size)
