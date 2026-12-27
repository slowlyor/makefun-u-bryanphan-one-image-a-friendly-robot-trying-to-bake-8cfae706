#!/usr/bin/env python3
"""A friendly robot trying to bake bread.

Deterministic, standard-library-only illustration rendered with signed
distance functions (one coverage sample per pixel, smooth edges) and
written as a 1024x1024 PNG to /output/entry.png.
"""
import math
import os
import struct
import zlib

W = H = 1024


def hx(s):
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


INK = hx("3b2a3a")
CREAM = hx("fff6e3")
WHITE = hx("ffffff")


class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)

    def blend(self, x, y, color, a):
        if a <= 0.0 or x < 0 or y < 0 or x >= W or y >= H:
            return
        if a > 1.0:
            a = 1.0
        i = (y * W + x) * 3
        ia = 1.0 - a
        self.px[i] = int(color[0] * a + self.px[i] * ia)
        self.px[i + 1] = int(color[1] * a + self.px[i + 1] * ia)
        self.px[i + 2] = int(color[2] * a + self.px[i + 2] * ia)

    def gradient(self, top, bottom, y0=0, y1=H):
        for y in range(y0, y1):
            t = (y - y0) / max(1, y1 - y0 - 1)
            row = bytes(int(top[c] + (bottom[c] - top[c]) * t)
                        for c in range(3)) * W
            self.px[y * W * 3:(y + 1) * W * 3] = row

    def shape(self, bbox, sdf, color, alpha=1.0, outline=None, ow=5.0):
        """Fill where sdf(x,y) < 0; optional inner outline band of width ow."""
        x0 = max(0, int(math.floor(bbox[0])))
        y0 = max(0, int(math.floor(bbox[1])))
        x1 = min(W - 1, int(math.ceil(bbox[2])))
        y1 = min(H - 1, int(math.ceil(bbox[3])))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = sdf(x + 0.5, y + 0.5)
                cov = 0.5 - d
                if cov <= 0.0:
                    continue
                if outline is not None and d > -ow:
                    # soften the inner edge of the outline band
                    t = min(1.0, (d + ow) / 2.0 + 0.5)
                    self.blend(x, y, color, alpha * min(1.0, cov))
                    self.blend(x, y, outline, alpha * min(1.0, cov) * t)
                else:
                    self.blend(x, y, color, alpha * min(1.0, cov))

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, outline=None,
                ow=5.0, rot=0.0):
        cr, sr = math.cos(rot), math.sin(rot)
        m = min(rx, ry)

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            u = (dx * cr + dy * sr) / rx
            v = (-dx * sr + dy * cr) / ry
            return (math.hypot(u, v) - 1.0) * m

        r = max(rx, ry) + 2
        self.shape((cx - r, cy - r, cx + r, cy + r), sdf, color, alpha,
                   outline, ow)

    def circle(self, cx, cy, r, color, **kw):
        self.ellipse(cx, cy, r, r, color, **kw)

    def rrect(self, x0, y0, x1, y1, rad, color, alpha=1.0, outline=None,
              ow=5.0):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hx_, hy_ = (x1 - x0) / 2 - rad, (y1 - y0) / 2 - rad

        def sdf(x, y):
            qx = abs(x - cx) - hx_
            qy = abs(y - cy) - hy_
            ax, ay = max(qx, 0.0), max(qy, 0.0)
            return math.hypot(ax, ay) + min(max(qx, qy), 0.0) - rad

        self.shape((x0 - 2, y0 - 2, x1 + 2, y1 + 2), sdf, color, alpha,
                   outline, ow)

    def capsule(self, ax, ay, bx, by, r, color, alpha=1.0, outline=None,
                ow=4.0):
        vx, vy = bx - ax, by - ay
        vv = vx * vx + vy * vy or 1.0

        def sdf(x, y):
            t = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / vv))
            return math.hypot(x - (ax + vx * t), y - (ay + vy * t)) - r

        self.shape((min(ax, bx) - r - 2, min(ay, by) - r - 2,
                    max(ax, bx) + r + 2, max(ay, by) + r + 2),
                   sdf, color, alpha, outline, ow)

    def poly(self, pts, color, alpha=1.0, outline=None, ow=5.0):
        def sdf(x, y):
            inside = False
            dmin = 1e9
            n = len(pts)
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                vx, vy = bx - ax, by - ay
                vv = vx * vx + vy * vy or 1.0
                t = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / vv))
                d = math.hypot(x - (ax + vx * t), y - (ay + vy * t))
                if d < dmin:
                    dmin = d
                if (ay > y) != (by > y):
                    if x < ax + (y - ay) * vx / vy:
                        inside = not inside
            return -dmin if inside else dmin

        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        self.shape((min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2),
                   sdf, color, alpha, outline, ow)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=1.0):
        steps = max(8, int(abs(a1 - a0) * r / 6))
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            p = (cx + r * math.cos(a), cy + r * math.sin(a))
            if prev:
                self.capsule(prev[0], prev[1], p[0], p[1], width, color,
                             alpha)
            prev = p

    def save_png(self, path):
        raw = bytearray()
        stride = W * 3
        for y in range(H):
            raw.append(0)
            raw += self.px[y * stride:(y + 1) * stride]

        def chunk(tag, data):
            c = struct.pack(">I", len(data)) + tag + data
            return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
               + chunk(b"IEND", b""))
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "wb") as f:
            f.write(png)
        return len(png)


# --- tiny 5x7 bitmap font for the speech bubble and the flour sack ---
FONT = {
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "!": ["..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."],
    " ": ["....."] * 7,
}


def text(cv, s, cx, cy, scale, color):
    w = len(s) * 6 * scale - scale
    x = cx - w / 2
    y = cy - 7 * scale / 2
    for ch in s:
        glyph = FONT.get(ch, FONT[" "])
        for gy, row in enumerate(glyph):
            for gx, bit in enumerate(row):
                if bit == "#":
                    cv.rrect(x + gx * scale, y + gy * scale,
                             x + (gx + 1) * scale + 0.5,
                             y + (gy + 1) * scale + 0.5,
                             scale * 0.35, color)
        x += 6 * scale


def star(cv, cx, cy, r, color, alpha=1.0):
    pts = []
    for i in range(8):
        ang = -math.pi / 2 + i * math.pi / 4
        rad = r if i % 2 == 0 else r * 0.34
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    cv.poly(pts, color, alpha)


def kitchen(cv):
    # warm wall, teal tile band, wooden counter
    cv.gradient(hx("fdeed3"), hx("f6cf9e"), 0, 790)
    for y in range(96, 790, 92):                      # tile grout lines
        cv.capsule(0, y, W, y, 2, hx("eec79a"), 0.55)
    for x in range(46, W, 92):
        cv.capsule(x, 0, x, 790, 2, hx("eec79a"), 0.4)
    cv.gradient(hx("b97748"), hx("8a4f2b"), 790, H)  # counter
    cv.rrect(-10, 782, W + 10, 812, 8, hx("d99a5b"), outline=INK, ow=4)
    for y in (872, 946):
        cv.capsule(0, y, W, y, 3, hx("7c4526"), 0.7)
    for x in range(120, W, 256):
        cv.capsule(x, 816, x - 30, H, 3, hx("7c4526"), 0.45)

    # arched window, morning sky
    cv.rrect(58, 92, 272, 392, 96, hx("8fd0e8"), outline=INK, ow=6)
    cv.circle(205, 168, 38, hx("ffd94d"), outline=hx("e8a93c"), ow=4)
    for cx, cy, r in ((118, 205, 30), (150, 192, 36), (186, 206, 28),
                      (112, 318, 26), (146, 306, 32), (182, 320, 24)):
        cv.circle(cx, cy, r, WHITE, alpha=0.92)
    cv.capsule(165, 96, 165, 388, 6, hx("fff6e3"))
    cv.capsule(62, 252, 268, 252, 6, hx("fff6e3"))
    cv.rrect(44, 384, 288, 408, 10, hx("c47b4a"), outline=INK, ow=4)
    cv.rrect(96, 338, 150, 390, 10, hx("e4572e"), outline=INK, ow=4)
    for dx, dy in ((-16, -34), (0, -48), (16, -34), (-8, -22), (10, -24)):
        cv.ellipse(123 + dx, 344 + dy, 13, 22, hx("4e9b47"),
                   outline=hx("35702f"), ow=3, rot=dx * 0.02)

    # shelf with jars, top right
    cv.rrect(742, 300, 986, 324, 8, hx("c47b4a"), outline=INK, ow=4)
    for x, col, lab in ((758, "f2b134", "fff6e3"), (836, "e4572e", "ffd94d"),
                        (914, "7fb069", "fff6e3")):
        cv.rrect(x, 214, x + 58, 302, 14, hx(col), outline=INK, ow=4)
        cv.rrect(x + 4, 198, x + 54, 220, 8, hx("8a4f2b"), outline=INK, ow=3)
        cv.ellipse(x + 29, 262, 17, 22, hx(lab), alpha=0.9)
    # hanging pan and whisk
    cv.capsule(812, 356, 812, 396, 5, INK)
    cv.circle(812, 446, 52, hx("5b6b7a"), outline=INK, ow=5)
    cv.circle(812, 446, 36, hx("8296a8"))
    cv.ellipse(796, 430, 16, 9, WHITE, alpha=0.5, rot=-0.6)
    cv.capsule(928, 356, 928, 408, 6, hx("8a4f2b"))
    for dx in (-26, -13, 0, 13, 26):
        cv.capsule(928, 408, 928 + dx, 478, 3, hx("9fb3c4"))
        cv.capsule(928 + dx, 478, 928, 500, 3, hx("9fb3c4"))
    # bunting
    cols = ["e4572e", "f2b134", "7fb069", "4d96ff", "ff8fab"]
    for i in range(9):
        x = 300 + i * 52
        y = 58 + int(26 * math.sin(i / 8 * math.pi))
        cv.poly([(x, y), (x + 42, y + 4), (x + 21, y + 46)],
                hx(cols[i % 5]), outline=INK, ow=3)
    


def flour_puff(cv, cx, cy, s, alpha=0.95):
    for dx, dy, r in ((-0.8, 0.15, 0.55), (-0.3, -0.25, 0.7),
                      (0.3, -0.3, 0.75), (0.85, 0.1, 0.55), (0, 0.25, 0.8)):
        cv.circle(cx + dx * s, cy + dy * s, r * s, WHITE, alpha=alpha)


def robot(cv):
    mint, mint_d = hx("8fd6c2"), hx("4fae97")
    # little legs peeking under the counter edge is hidden; body first
    cv.ellipse(512, 842, 235, 34, hx("6e3b1e"), alpha=0.35)   # shadow
    # arms behind the tray
    cv.capsule(372, 590, 262, 744, 34, mint, outline=INK, ow=5)
    cv.capsule(652, 590, 762, 744, 34, mint, outline=INK, ow=5)
    cv.circle(372, 590, 44, hx("f2b134"), outline=INK, ow=5)  # shoulders
    cv.circle(652, 590, 44, hx("f2b134"), outline=INK, ow=5)
    # body
    cv.rrect(352, 492, 672, 836, 92, mint, outline=INK, ow=6)
    cv.rrect(402, 536, 622, 786, 64, hx("e9fbf3"), outline=mint_d, ow=5)
    cv.ellipse(448, 560, 58, 30, WHITE, alpha=0.4, rot=-0.5)  # sheen
    # chest gauge, needle pinned at "PROUD", visible above the loaf
    cv.circle(512, 572, 38, WHITE, outline=INK, ow=5)
    for a in (-2.4, -1.57, -0.75):
        cv.capsule(512 + 24 * math.cos(a), 572 + 24 * math.sin(a),
                   512 + 32 * math.cos(a), 572 + 32 * math.sin(a), 4, INK)
    cv.capsule(512, 572, 512 + 28 * math.cos(-0.75),
               572 + 28 * math.sin(-0.75), 6, hx("e4572e"))
    cv.circle(512, 572, 8, INK)
    for cx, cy in ((408, 622), (436, 668), (616, 622), (592, 664),
                   (384, 560), (644, 560)):
        cv.circle(cx, cy, 7, WHITE, alpha=0.85)   # flour speckles
    # neck + head
    cv.rrect(478, 462, 546, 516, 14, hx("5b6b7a"), outline=INK, ow=5)
    cv.ellipse(318, 378, 30, 46, hx("f2b134"), outline=INK, ow=5)  # ears
    cv.ellipse(706, 378, 30, 46, hx("f2b134"), outline=INK, ow=5)
    cv.circle(318, 378, 14, hx("e4572e"))
    cv.circle(706, 378, 14, hx("e4572e"))
    cv.rrect(326, 218, 698, 492, 128, hx("fdfdf8"), outline=INK, ow=6)
    cv.rrect(356, 248, 668, 462, 104, hx("dff3f7"), outline=mint_d, ow=4)
    cv.ellipse(430, 292, 74, 30, WHITE, alpha=0.65, rot=-0.45)  # glass shine
    # raised proud brows
    cv.arc(448, 330, 46, math.pi * 1.12, math.pi * 1.72, 8, INK)
    cv.arc(580, 330, 46, math.pi * 1.28, math.pi * 1.88, 8, INK)
    # big shining eyes, glancing down at the loaf
    for cx in (448, 580):
        cv.ellipse(cx, 368, 42, 52, WHITE, outline=INK, ow=5)
        cv.circle(cx + 6, 380, 25, hx("2e6f8e"))
        cv.circle(cx + 6, 382, 14, INK)
        cv.circle(cx - 3, 368, 8, WHITE)
        cv.circle(cx + 15, 392, 4, WHITE)
    # rosy cheeks, open delighted mouth, one buck tooth
    cv.ellipse(398, 428, 34, 20, hx("ffb3c1"), alpha=0.95)
    cv.ellipse(630, 428, 34, 20, hx("ffb3c1"), alpha=0.95)
    cv.ellipse(514, 436, 48, 32, hx("7c2d3e"), outline=INK, ow=5)
    cv.ellipse(514, 456, 30, 13, hx("ff8fab"))
    cv.rrect(500, 410, 528, 434, 6, WHITE, outline=INK, ow=3)
    cv.capsule(514, 412, 514, 432, 3, hx("d9d9d9"))
    # red neckerchief, already dusted with flour
    cv.poly([(452, 500), (572, 500), (512, 566)], hx("e4572e"),
            outline=INK, ow=4)
    cv.circle(512, 512, 17, hx("c7431f"), outline=INK, ow=4)
    cv.ellipse(486, 528, 20, 9, WHITE, alpha=0.75, rot=0.5)


def chef_hat(cv):
    # tilted, flour-dusted chef hat
    cv.ellipse(452, 168, 88, 66, WHITE, outline=INK, ow=6, rot=-0.18)
    cv.ellipse(548, 142, 92, 74, WHITE, outline=INK, ow=6, rot=0.1)
    cv.ellipse(624, 182, 70, 54, WHITE, outline=INK, ow=6, rot=0.3)
    cv.rrect(412, 196, 640, 262, 26, hx("fff6e3"), outline=INK, ow=6)
    for x in range(452, 630, 36):
        cv.capsule(x, 208, x - 6, 250, 4, hx("e8dcc3"))
    flour_puff(cv, 560, 120, 34, 0.9)
    cv.circle(478, 150, 16, hx("f3e5cf"))
    cv.circle(612, 168, 13, hx("f3e5cf"))


def loaf_and_tray(cv):
    # tray
    cv.ellipse(512, 802, 292, 46, hx("38618c"), outline=INK, ow=6)
    cv.ellipse(512, 792, 266, 36, hx("6fa8c9"))
    # hilariously lopsided loaf: tall left, drooping right lobe
    cv.ellipse(478, 708, 216, 104, hx("c97b3f"), outline=INK, ow=6,
               rot=-0.10)
    cv.ellipse(682, 752, 84, 62, hx("c97b3f"), outline=INK, ow=6, rot=0.35)
    cv.ellipse(462, 678, 192, 84, hx("e8a558"), rot=-0.10)
    cv.ellipse(676, 736, 68, 48, hx("e8a558"), rot=0.35)
    cv.ellipse(404, 644, 106, 40, hx("f6c177"), alpha=0.9, rot=-0.18)
    cv.ellipse(512, 790, 206, 32, hx("a85f2c"), alpha=0.55)   # crust base
    # flour dusting on top, soft and irregular
    for cx, cy, rx, ry in ((372, 632, 48, 16), (498, 614, 60, 17),
                            (606, 644, 44, 15), (688, 706, 34, 13)):
        cv.ellipse(cx, cy, rx, ry, WHITE, alpha=0.5, rot=-0.12)
        cv.ellipse(cx + 22, cy + 8, rx * 0.55, ry * 0.8, WHITE, alpha=0.45,
                   rot=0.15)
    # scoring slashes, opening pale
    for cx, cy, ln in ((378, 680, 66), (494, 656, 80), (602, 682, 68)):
        cv.capsule(cx - ln / 2, cy + 15, cx + ln / 2, cy - 15, 11,
                   hx("ffe8c2"), outline=hx("a85f2c"), ow=3)
        cv.capsule(cx - ln / 2 + 8, cy + 11, cx + ln / 2 - 8, cy - 11, 4,
                   hx("fff6e3"))
    # one rebellious bubble + a tiny flag of pride
    cv.circle(636, 630, 24, hx("f6c177"), outline=INK, ow=4)
    cv.circle(628, 622, 7, WHITE, alpha=0.8)
    cv.capsule(332, 640, 332, 552, 5, hx("8a4f2b"))
    cv.poly([(332, 552), (404, 570), (332, 592)], hx("e4572e"),
            outline=INK, ow=4)
    star(cv, 356, 572, 11, hx("ffd94d"))
    # short steam curls rising off the crust
    for cx, cy in ((430, 592), (540, 578), (640, 600)):
        pts = [(cx + 14 * math.sin(t * 2.6), cy - t * 52)
               for t in (i / 12 for i in range(13))]
        for a, b in zip(pts, pts[1:]):
            cv.capsule(a[0], a[1], b[0], b[1], 6, WHITE, alpha=0.55)
    # oven mitts gripping the tray ends
    for cx, flip in ((240, 1), (784, -1)):
        cv.ellipse(cx, 764, 44, 52, hx("ff8fab"), outline=INK, ow=5,
                   rot=flip * 0.25)
        cv.ellipse(cx + flip * 40, 736, 20, 30, hx("ff8fab"),
                   outline=INK, ow=4, rot=flip * 0.7)
        cv.rrect(cx - 40, 800, cx + 40, 830, 12, WHITE, outline=INK, ow=4)
        flour_puff(cv, cx, 756, 24, 0.85)


def flour_mess(cv):
    # flour all over the robot: face smudge, belly handprint, body blobs
    flour_puff(cv, 648, 300, 30, 0.9)
    cv.ellipse(382, 452, 40, 18, WHITE, alpha=0.85, rot=0.4)
    cv.ellipse(596, 458, 30, 14, WHITE, alpha=0.8, rot=-0.3)
    cv.ellipse(392, 700, 52, 30, WHITE, alpha=0.55, rot=0.5)
    cv.ellipse(640, 560, 44, 24, WHITE, alpha=0.6, rot=-0.4)
    # proud white handprint smeared on the face glass
    cv.ellipse(386, 446, 19, 24, WHITE, alpha=0.9, rot=0.25)
    for dx, dy in ((-19, -27), (-6, -35), (7, -35), (20, -25), (27, -6)):
        cv.capsule(386 + dx * 0.4, 446 + dy * 0.4, 386 + dx, 446 + dy, 6,
                   WHITE, alpha=0.9)
    # accidental flour beard along the chin
    flour_puff(cv, 470, 486, 26, 0.9)
    flour_puff(cv, 548, 490, 24, 0.9)
    # airborne puffs and dust motes
    flour_puff(cv, 250, 540, 40, 0.9)
    flour_puff(cv, 782, 566, 36, 0.9)
    flour_puff(cv, 330, 300, 26, 0.75)
    for cx, cy, r in ((210, 452, 7), (286, 640, 6), (742, 452, 7),
                      (828, 640, 6), (180, 700, 5), (860, 720, 5),
                      (420, 168, 6), (700, 250, 5)):
        cv.circle(cx, cy, r, WHITE, alpha=0.9)
    # spilled flour piles and footprints on the counter
    for cx, cy, rx in ((180, 880, 110), (850, 896, 96), (512, 936, 150)):
        cv.ellipse(cx, cy, rx, 26, WHITE, alpha=0.92)
        cv.ellipse(cx - rx * 0.3, cy - 14, rx * 0.45, 18, WHITE, alpha=0.95)
    for cx, cy, rot in ((330, 952, 0.4), (420, 986, -0.3), (640, 962, 0.3),
                        (724, 992, -0.4)):
        cv.ellipse(cx, cy, 30, 15, WHITE, alpha=0.75, rot=rot)
        for dx in (-18, 0, 18):
            cv.circle(cx + dx, cy - 20, 7, WHITE, alpha=0.75)


def props(cv):
    # tipped flour sack, bottom left, still pouring a little cloud
    cv.poly([(86, 806), (206, 780), (238, 920), (110, 946)],
            hx("f3e5cf"), outline=INK, ow=5)
    cv.poly([(86, 806), (206, 780), (218, 826), (98, 850)],
            hx("e4572e"), outline=INK, ow=4)
    text(cv, "FLOUR", 162, 886, 4, hx("8a4f2b"))
    flour_puff(cv, 248, 806, 30, 0.95)
    cv.ellipse(196, 800, 54, 20, WHITE, alpha=0.95, rot=-0.2)
    # rolling pin, bottom right
    cv.capsule(796, 884, 946, 838, 27, hx("e8b07d"), outline=INK, ow=5)
    cv.capsule(748, 900, 800, 884, 13, hx("c47b4a"), outline=INK, ow=4)
    cv.capsule(942, 840, 992, 824, 13, hx("c47b4a"), outline=INK, ow=4)
    cv.ellipse(872, 852, 66, 16, WHITE, alpha=0.7, rot=-0.3)
    # shocked little dough blob watching from the counter
    cv.ellipse(902, 760, 56, 44, hx("ffe8c2"), outline=INK, ow=5)
    cv.ellipse(876, 724, 30, 22, hx("ffe8c2"), outline=INK, ow=4)
    for cx in (884, 918):
        cv.circle(cx, 752, 11, WHITE, outline=INK, ow=3)
        cv.circle(cx - 3, 754, 5, INK)
    cv.circle(901, 782, 9, hx("7c2d3e"), outline=INK, ow=3)
    cv.ellipse(858, 776, 13, 8, hx("ffb3c1"))
    cv.ellipse(944, 776, 13, 8, hx("ffb3c1"))
    # cracked egg, bottom left corner
    cv.ellipse(96, 982, 52, 20, WHITE, outline=INK, ow=4)
    cv.circle(96, 972, 20, hx("f2b134"), outline=hx("d98a1f"), ow=3)
    cv.poly([(142, 970), (150, 944), (164, 962), (178, 942), (190, 964),
             (196, 976), (150, 980)], WHITE, outline=INK, ow=4)
    # speech bubble
    cv.poly([(742, 196), (700, 268), (796, 224)], WHITE, outline=INK, ow=5)
    cv.ellipse(838, 150, 138, 76, WHITE, outline=INK, ow=6)
    text(cv, "TA-DA!", 838, 150, 7, hx("e4572e"))
    # sparkles of pride
    for cx, cy, r in ((286, 176, 26), (726, 392, 22), (150, 560, 20),
                      (884, 612, 24), (512, 84, 20)):
        star(cv, cx, cy, r, hx("ffd94d"), 0.95)
        star(cv, cx, cy, r * 0.45, hx("fff3b0"), 0.95)


def main():
    cv = Canvas()
    kitchen(cv)
    robot(cv)
    chef_hat(cv)
    loaf_and_tray(cv)
    flour_mess(cv)
    props(cv)
    out = os.environ.get("OUTPUT_PATH", "/output/entry.png")
    size = cv.save_png(out)
    print(f"wrote {out}: {W}x{H} PNG, {size} bytes")


if __name__ == "__main__":
    main()
