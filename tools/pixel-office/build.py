"""Build the AI office pixel art (island office) from pixel-agents assets.

    uv run --with pillow python -I tools/pixel-office/build.py            # write apps/web/src/assets/office/
    uv run --with pillow python -I tools/pixel-office/build.py --check    # verify the written files (and that build.py still builds them byte for byte)
    uv run --with pillow python -I tools/pixel-office/build.py --preview  # rewrite the approved preview

Only PNG/JSON data from pixel-agents (MIT) is read (tools/pixel-office/sources/); none of its code is run.
"""
import json
import math
import os
import sys
import tempfile

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SOURCES = os.path.join(HERE, 'sources')
OUT_APP = os.path.join(REPO, 'apps', 'web', 'src', 'assets', 'office')
PREVIEW = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'pixel-office-v3-preview')   # the approved look

PAL_HEX = ['1a1c2c', '5d275d', 'b13e53', 'ef7d57', 'ffcd75', 'a7f070', '38b764', '257179',
           '29366f', '3b5dc9', '41a6f6', '73eff7', 'f4f4f4', '94b0c2', '566c86', '333c57']
PAL = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in PAL_HEX]
CREW_IDS = ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager']


# ================================================================ art
ART = os.path.join(SOURCES, 'webview-ui', 'src', 'characters', 'art')
ASSETS = os.path.join(SOURCES, 'webview-ui', 'public', 'assets')
FUR = os.path.join(ASSETS, 'furniture')

W, H, S = 192, 160, 4

# ---------------------------------------------------------------- palette
C = {h: p for h, p in zip(PAL_HEX, PAL)}
INK, PLUM, RED, ORANGE, YELLOW, LIME, GREEN, TEAL = (C[h] for h in PAL_HEX[:8])
NAVY, BLUE, SKY, CYAN, WHITE, LGRAY, GRAY, DGRAY = (C[h] for h in PAL_HEX[8:])

# one step darker (shadows / night)
SHADE = {WHITE: LGRAY, LGRAY: GRAY, GRAY: DGRAY, DGRAY: INK, INK: INK, CYAN: SKY, SKY: BLUE,
         BLUE: NAVY, NAVY: INK, LIME: GREEN, GREEN: TEAL, TEAL: NAVY, YELLOW: ORANGE,
         ORANGE: RED, RED: PLUM, PLUM: INK}


def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def oklab(rgb):
    r, g, b = (_lin(v) for v in rgb)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l, m, s = (math.copysign(abs(v) ** (1 / 3), v) for v in (l, m, s))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


PAL_LAB = [oklab(p) for p in PAL]
_nearest_cache = {}


def nearest(rgb):
    rgb = tuple(rgb[:3])
    if rgb not in _nearest_cache:
        L = oklab(rgb)
        _nearest_cache[rgb] = min(PAL, key=lambda p: sum((a - b) ** 2 for a, b in zip(L, PAL_LAB[PAL.index(p)])))
    return _nearest_cache[rgb]


def lum(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


# ---------------------------------------------------------------- sprites
class Sprite:
    """Palette sprite: dict (x,y)->color, plus shadow pixels (darken what is under)."""

    def __init__(self, w, h, px=None, sh=None):
        self.w, self.h = w, h
        self.px = px or {}
        self.sh = sh or set()

    def bbox(self):
        xs = [x for x, _ in self.px]
        ys = [y for _, y in self.px]
        return min(xs), min(ys), max(xs) + 1, max(ys) + 1

    def recolor(self, m):
        return Sprite(self.w, self.h, {k: m.get(c, c) for k, c in self.px.items()}, set(self.sh))


def load_rgba(path):
    return Image.open(path).convert('RGBA')


def quantize_img(im, override=None, shadow=True):
    """Every opaque pixel -> nearest palette colour (OKLab), then deliberate overrides."""
    override = override or {}
    sp = Sprite(*im.size)
    for y in range(im.size[1]):
        for x in range(im.size[0]):
            r, g, b, a = im.getpixel((x, y))
            if a < 2:
                continue
            if a < 200 and shadow and lum((r, g, b)) < 60:
                sp.sh.add((x, y))
                continue
            c = nearest((r, g, b))
            sp.px[(x, y)] = override.get(c, c)
    return sp


def ramp_img(im, ramp, levels=None):
    """Gray/shaded art -> palette ramp by luminance rank (dark->light)."""
    if levels:
        ramp = levels
    lv = sorted({round(lum(im.getpixel((x, y))[:3])) for y in range(im.size[1]) for x in range(im.size[0])
                 if im.getpixel((x, y))[3] >= 2})
    n = len(lv)
    idx = {}
    for i, v in enumerate(lv):
        idx[v] = ramp[round(i * (len(ramp) - 1) / (n - 1))] if n > 1 else ramp[-1]
    sp = Sprite(*im.size)
    for y in range(im.size[1]):
        for x in range(im.size[0]):
            p = im.getpixel((x, y))
            if p[3] >= 2:
                sp.px[(x, y)] = idx[round(lum(p[:3]))]
    return sp


def fur(name, file=None, override=None):
    file = file or name
    return quantize_img(load_rgba(os.path.join(FUR, name, file + '.png')), override)


# ---------------------------------------------------------------- characters
FRAME_W, FRAME_H = 16, 32
ROW = {'down': 0, 'up': 1, 'right': 2}
SEATED = 7


SKIN = {
    # body/flat.png colours sorted dark->light (10 levels)
    'light': [PLUM, PLUM, RED, ORANGE, ORANGE, ORANGE, YELLOW, YELLOW, YELLOW, YELLOW],
    'tan': [PLUM, PLUM, RED, RED, ORANGE, ORANGE, ORANGE, ORANGE, YELLOW, YELLOW],
}

CHAR_LAYER_ORDER = ['body', 'whites', 'iris', 'lashes', 'pants', 'top', 'full', 'tie', 'jacket',
                    'lanyard', 'shoes', 'hair', 'beard', 'shades']


def compose_character(spec, facing, col=SEATED, layers=None):
    """spec: {'parts': {layer: (artpath, ramp|override)}} -> Sprite 16x32 of one sheet frame.
    `layers`, when a dict, receives each layer's opaque pixel positions."""
    row = ROW[facing]
    out = {}
    used = []
    for layer in CHAR_LAYER_ORDER:
        if layer not in spec['parts']:
            continue
        path, colour = spec['parts'][layer]
        full = os.path.join(ART, path)
        im = load_rgba(full)
        used.append(os.path.relpath(full, SOURCES))
        if layer == 'body':
            sheet = ramp_img(im, None, levels=SKIN[colour])
        elif isinstance(colour, list):
            sheet = ramp_img(im, colour)
        else:
            sheet = quantize_img(im, colour or {}, shadow=False)
        for (x, y), c in sheet.px.items():
            if row * FRAME_H <= y < (row + 1) * FRAME_H and col * FRAME_W <= x < (col + 1) * FRAME_W:
                out[(x - col * FRAME_W, y - row * FRAME_H)] = c
                if layers is not None:
                    layers.setdefault(layer, set()).add((x - col * FRAME_W, y - row * FRAME_H))
    return Sprite(FRAME_W, FRAME_H, out), used


# ramps (dark -> light)
R_WHITE = [INK, GRAY, LGRAY, WHITE]
R_SHIRT_BLUE = [INK, BLUE, SKY, CYAN]
R_NAVY = [INK, NAVY, NAVY, BLUE]
R_TEAL = [INK, TEAL, TEAL, GREEN]
R_CHAR = [INK, DGRAY, DGRAY, GRAY]
R_HAIR_BLACK = [INK, INK, DGRAY, DGRAY, GRAY]
R_HAIR_BROWN = [INK, PLUM, PLUM, RED, RED]
R_HAIR_GREY = [DGRAY, GRAY, GRAY, LGRAY, WHITE]
R_PANTS = [INK, DGRAY, DGRAY, GRAY, GRAY]
R_SHOES = [INK, INK, DGRAY]
R_LANYARD_BLUE = [INK, BLUE, SKY]
R_LANYARD_GREEN = [INK, TEAL, GREEN]
EYES = {
    'whites': ('eyes/plain/whites.png', {}),
    'iris': ('eyes/plain/iris.bottom.png', [NAVY]),
    'lashes': ('eyes/plain/lashes.png', [INK]),
}

CAST = {
    'manager': {  # 課長: grey slicked-back hair, glasses, moustache, suit and tie
        'skin': 'light',
        'parts': {'body': ('body/flat.png', 'light'), **EYES,
                  'pants': ('pants/jeans.png', R_PANTS),
                  'full': ('full/suit_and_tie.png', {NAVY: DGRAY, TEAL: DGRAY, BLUE: DGRAY, SKY: GRAY}),
                  'tie': ('tie/suit_and_tie.png', [PLUM, RED]),
                  'shoes': ('shoes/sneakers.png', R_SHOES),
                  'hair': ('hair/slicked_back.png', R_HAIR_GREY),
                  'beard': ('beard/moustache.png', [GRAY, LGRAY]),
                  'shades': ('shades/glasses.png', [INK])},
    },
    'intake': {  # 受付係: bob, white blouse, navy vest, green lanyard
        'skin': 'light',
        'parts': {'body': ('body/bust.png', 'light'), **EYES,
                  'lashes': ('eyes/lashes/lashes.png', [INK]),
                  'whites': ('eyes/lashes/whites.png', {}),
                  'iris': ('eyes/lashes/iris.bottom.png', [PLUM]),
                  'pants': ('pants/skirt.png', R_NAVY),
                  'top': ('top/long_sleeved_shirt.png', R_WHITE),
                  'jacket': ('jacket/vest.png', R_NAVY),
                  'lanyard': ('lanyard/lanyard.png', R_LANYARD_GREEN),
                  'shoes': ('shoes/sneakers.png', R_SHOES),
                  'hair': ('hair/bob.png', R_HAIR_BROWN)},
    },
    'extraction': {  # 読取係: spiky black hair, light-blue shirt, red tie, blue lanyard
        'skin': 'tan',
        'parts': {'body': ('body/flat.png', 'tan'), **EYES,
                  'pants': ('pants/jeans.png', R_PANTS),
                  'top': ('top/long_sleeved_shirt.png', R_SHIRT_BLUE),
                  'tie': ('tie/suit_and_tie.png', [PLUM, RED]),
                  'lanyard': ('lanyard/lanyard.png', R_LANYARD_BLUE),
                  'shoes': ('shoes/sneakers.png', R_SHOES),
                  'hair': ('hair/spiky.png', R_HAIR_BLACK)},
    },
    'matching': {  # 照合係 (back view): low ponytail, teal blazer
        'skin': 'light',
        'parts': {'body': ('body/bust.png', 'light'), **EYES,
                  'pants': ('pants/long_skirt.png', R_CHAR),
                  'top': ('top/long_sleeved_shirt.png', R_WHITE),
                  'jacket': ('jacket/blazer.png', R_TEAL),
                  'lanyard': ('lanyard/lanyard.png', R_LANYARD_BLUE),
                  'shoes': ('shoes/sneakers.png', R_SHOES),
                  'hair': ('hair/low_ponytail.png', [INK, PLUM, RED, RED, RED])},
    },
    'allocation': {  # 在庫係 (back view): short hair, grey work jacket over white shirt
        'skin': 'tan',
        'parts': {'body': ('body/flat.png', 'tan'), **EYES,
                  'pants': ('pants/jeans.png', R_NAVY),
                  'top': ('top/long_sleeved_shirt.png', R_WHITE),
                  'jacket': ('jacket/bomber.png', [INK, GRAY, GRAY, LGRAY]),
                  'lanyard': ('lanyard/lanyard.png', R_LANYARD_GREEN),
                  'shoes': ('shoes/sneakers.png', R_SHOES),
                  'hair': ('hair/short.png', [INK, INK, DGRAY, DGRAY, GRAY])},
    },
    'reply': {  # 回答係 (side view): high ponytail, blue blazer, white shirt
        'skin': 'light',
        'parts': {'body': ('body/bust.png', 'light'), **EYES,
                  'lashes': ('eyes/lashes/lashes.png', [INK]),
                  'whites': ('eyes/lashes/whites.png', {}),
                  'iris': ('eyes/lashes/iris.bottom.png', [NAVY]),
                  'pants': ('pants/long_skirt.png', R_NAVY),
                  'top': ('top/long_sleeved_shirt.png', R_WHITE),
                  'jacket': ('jacket/blazer.png', [INK, NAVY, BLUE, BLUE]),
                  'lanyard': ('lanyard/lanyard.png', R_LANYARD_GREEN),
                  'shoes': ('shoes/sneakers.png', R_SHOES),
                  'hair': ('hair/high_ponytail.png', [INK, INK, NAVY, NAVY, BLUE])},
    },
}


# ---------------------------------------------------------------- canvas
class Canvas:
    """Palette canvas that remembers, per pixel, which draw call wrote it last (for splitting layers)."""

    def __init__(self, fill):
        self.px = [[fill] * W for _ in range(H)]
        self.seq = [[0] * W for _ in range(H)]       # draw call that last wrote the pixel
        self.who = [[None] * W for _ in range(H)]    # crew id when a person wrote it last
        self.cur, self.tag = 0, None

    def begin(self, tag=None):
        self.cur += 1
        self.tag = tag
        return self.cur

    def put(self, x, y, c):
        if 0 <= x < W and 0 <= y < H:
            self.px[y][x] = c
            self.seq[y][x] = self.cur
            self.who[y][x] = self.tag

    def get(self, x, y):
        return self.px[y][x]

    def lift(self, x, y, c):
        """Recolour a pixel for a light/shadow effect; never repaints a person."""
        if 0 <= x < W and 0 <= y < H and self.who[y][x] is None:
            self.put(x, y, c)

    def rect(self, x0, y0, x1, y1, c):
        self.begin()
        for y in range(max(0, y0), min(H, y1)):
            for x in range(max(0, x0), min(W, x1)):
                self.put(x, y, c)

    def blit(self, sp, x0, y0, tag=None):
        self.begin(tag)
        for (x, y) in sp.sh:
            X, Y = x0 + x, y0 + y
            if 0 <= X < W and 0 <= Y < H:
                self.lift(X, Y, SHADE[self.px[Y][X]])
        for (x, y), c in sp.px.items():
            self.put(x0 + x, y0 + y, c)


def nine_slice(sp, box, border, w, h):
    """Stretch the box (x0,y0,x1,y1) of a sprite to w x h, keeping `border` px edges."""
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    out = {}
    for ty in range(h):
        if ty < border:
            sy = ty
        elif ty >= h - border:
            sy = bh - (h - ty)
        else:
            sy = border + (ty - border) % (bh - 2 * border)
        for tx in range(w):
            if tx < border:
                sx = tx
            elif tx >= w - border:
                sx = bw - (w - tx)
            else:
                sx = border + (tx - border) % (bw - 2 * border)
            c = sp.px.get((x0 + sx, y0 + sy))
            if c:
                out[(tx, ty)] = c
    return Sprite(w, h, out)


def text_sprite(lines, c):
    """Tiny hand-made pixel stamp from strings ('#' = colour)."""
    px = {}
    for y, line in enumerate(lines):
        for x, ch in enumerate(line):
            if ch != ' ' and ch != '.':
                px[(x, y)] = c[ch] if isinstance(c, dict) else c
    return Sprite(max(len(l) for l in lines), len(lines), px)


# ---------------------------------------------------------------- themes
THEMES = {
    'day': dict(
        wall=WHITE, wall_line=LGRAY, wainscot=LGRAY, wainscot_line=GRAY, base=GRAY, trim=DGRAY,
        floor=[NAVY, BLUE, SKY, SKY], floor_tile=2, desk={ORANGE: LGRAY, RED: GRAY, PLUM: DGRAY, YELLOW: WHITE},
        desk_leg=DGRAY, glass=[SKY, CYAN], blind=[WHITE, LGRAY], frame=GRAY, night=False),
    'night': dict(
        wall=GRAY, wall_line=DGRAY, wainscot=DGRAY, wainscot_line=INK, base=INK, trim=INK,
        floor=[INK, INK, NAVY, NAVY], floor_tile=2, desk={ORANGE: GRAY, RED: DGRAY, PLUM: INK, YELLOW: LGRAY},
        desk_leg=INK, glass=[INK, NAVY], blind=[DGRAY, DGRAY], frame=DGRAY, night=True),
}

# ---- room geometry (source px; output = 4x). One island of 3 x 2 desks; the paper loops clockwise:
#
#     (1) intake      (2) extraction   (3) matching        top row, facing down
#     (6) manager     (5) reply        (4) allocation      bottom row, facing up
WALL_H = 32
DESK_W, DESK_D = 48, 20
ISLAND_X = (W - 3 * DESK_W) // 2          # 24
I_TOP = 70                                # island top y
ISLAND_BOTTOM = I_TOP + 2 * DESK_D        # 110
COL_X = [ISLAND_X + DESK_W * i + DESK_W // 2 for i in range(3)]   # desk centres 48, 96, 144
TOP = ['intake', 'extraction', 'matching']             # left -> right
BOTTOM = ['manager', 'reply', 'allocation']           # left -> right
SEAT_X = {c: COL_X[i] for i, c in enumerate(TOP)} | {c: COL_X[i] for i, c in enumerate(BOTTOM)}


def window_sprite(t, w=30, h=20):
    px = {}
    for y in range(h):
        for x in range(w):
            edge = x in (0, w - 1) or y in (0, h - 1)
            mid = x == w // 2
            if edge:
                px[(x, y)] = DGRAY
            elif x in (1, w - 2) or y in (1, h - 2) or mid:
                px[(x, y)] = t['frame'] if not mid else LGRAY if not t['night'] else GRAY
            else:
                g0, g1 = t['glass']
                px[(x, y)] = g1 if (x - y) % 11 in (0, 1) and not t['night'] else g0
    # blinds over the top 40%
    for y in range(2, int(h * 0.42)):
        for x in range(2, w - 2):
            px[(x, y)] = t['blind'][0] if y % 2 == 0 else t['blind'][1]
    px.update({(x, int(h * 0.42)): DGRAY for x in range(2, w - 2)})
    if t['night']:   # city lights / stars
        for (x, y, c) in [(4, 17, CYAN), (7, 20, WHITE), (11, 16, CYAN), (18, 19, CYAN), (22, 15, WHITE),
                          (25, 21, CYAN), (5, 23, NAVY), (20, 23, NAVY), (9, 13, WHITE), (24, 12, WHITE)]:
            if (x, y) in px and px[(x, y)] in t['glass']:
                px[(x, y)] = c
        # building silhouettes
        for x in range(2, w - 2):
            top = h - 3 - (4 + (x * 7) % 5 if x % 6 < 4 else 2)
            for y in range(top, h - 2):
                if (x, y) in px and px[(x, y)] in t['glass']:
                    px[(x, y)] = DGRAY if not ((x + y) % 3 == 0 and y % 2 == 0) else CYAN
    return Sprite(w, h, px)


def calendar_sprite():
    return text_sprite([
        'kkkkkkkkkk',
        'krrrrrrrrk',
        'krrrrrrrrk',
        'kwwwwwwwwk',
        'kwgwgwgwgk',
        'kwwwwwwwwk',
        'kwgwgwgrgk',
        'kwwwwwwwwk',
        'kwgwgwgwgk',
        'kwwwwwwwwk',
        'kkkkkkkkkk'], {'k': DGRAY, 'r': RED, 'w': WHITE, 'g': GRAY})


def copier_sprite():
    return text_sprite([
        '..kkkkkkkkkkkkkkkk..',
        '..kwwwwwwwwwwwwwwk..',
        '..kllllllllllllllk..',
        'kkkkkkkkkkkkkkkkkkkk',
        'kwwwwwwwwwwwwkkkkkwk',
        'kwllllllllllwkckgkwk',
        'kwwwwwwwwwwwwkkkkkwk',
        'kllllllllllllllllllk',
        'kggggggggggggggggggk',
        'klllllllllllllllllkk',
        'klwwwwwwwwwwwwwwwlkk',
        'klwwwwwwwwwwwwwwwlkk',
        'klllllllllllllllllkk',
        'kggggggggggggggggggk',
        'kllllllllllllllllllk',
        'klgggggggggggggggllk',
        'kllllllllllllllllllk',
        'klgggggggggggggggllk',
        'kllllllllllllllllllk',
        'kggggggggggggggggggk',
        'kkkkkkkkkkkkkkkkkkkk',
        '.kk..............kk.'], {'k': DGRAY, 'w': WHITE, 'l': LGRAY, 'g': GRAY, 'c': GREEN})


def lamp_sprite(on):
    return text_sprite([
        '.kkk..',
        'kyyyk.',
        'kkkkk.',
        '..k...',
        '..k...',
        '.kkk..'], {'k': INK if on else DGRAY, 'y': YELLOW if on else GRAY})


def mug_sprite():
    return text_sprite(['kkkk.', 'kwwkk', 'kwwk.', 'kkkk.'], {'k': DGRAY, 'w': WHITE})



def paper_sprite():
    return text_sprite([
        'kkkkk.',
        'kwwwkk',
        'kwggwk',
        'kwwwwk',
        'kwggwk',
        'kwwwwk',
        'kwggwk',
        'kkkkkk'], {'k': DGRAY, 'w': WHITE, 'g': LGRAY})


FACING = {c: 'down' for c in TOP} | {c: 'up' for c in BOTTOM}
TYPE_FRAMES = (3, 4)            # sheet columns type1, type2 (seated frame 0 of the room = type1)
PORTRAIT_COL = 1                # walk2: standing, facing the viewer
PORTRAIT_SCALE = 3
LABELS = {'intake': '受付係', 'extraction': '読取係', 'matching': '照合係',
          'allocation': '在庫係', 'reply': '回答係', 'manager': '課長'}
PLACES = {'intake': 'island top-left (1)', 'extraction': 'island top-middle (2)',
          'matching': 'island top-right (3)', 'allocation': 'island bottom-right (4)',
          'reply': 'island bottom-middle (5)', 'manager': 'island bottom-left (6)'}
FLOW = ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager']
STEP = {cid: i + 1 for i, cid in enumerate(FLOW)}


def crew_frames(cid):
    """The person's seat frames (type1, type2) as Sprites, plus the art paths used."""
    frames, used = [], []
    for col in TYPE_FRAMES:
        sp, u = compose_character(CAST[cid], FACING[cid], col)
        frames.append(sp)
        used += u
    return frames, sorted(set(used))


def person_position(cid):
    """Top-left of the 16x32 frame in room source px."""
    if cid in TOP:
        return SEAT_X[cid] - 8, I_TOP - 26
    return SEAT_X[cid] - 8, ISLAND_BOTTOM - 5


def arrow_sprite(direction, c):
    right = ['...k..',
             '....k.',
             'kkkkkk',
             '....k.',
             '...k..']
    rows = right
    if direction == 'left':
        rows = [r[::-1] for r in right]
    elif direction == 'down':
        rows = [''.join(right[x][y] for x in range(5)) for y in range(6)]
    return text_sprite(rows, c)


def build_scene(theme_name, draw_people=True):
    """Draw the whole room in z order. Returns the canvas and the coordinates (source px)."""
    t = THEMES[theme_name]
    night = t['night']
    NIGHT_DIM = {WHITE: LGRAY, LGRAY: GRAY, GRAY: DGRAY, GREEN: TEAL, LIME: GREEN,
                 RED: PLUM, ORANGE: RED, SKY: BLUE, CYAN: SKY}

    def N(sp):
        return sp.recolor(NIGHT_DIM) if night else sp

    cv = Canvas(t['floor'][2])
    person_z = {}

    def person(cid):
        sp = crew_frames(cid)[0][0]
        x, y = person_position(cid)
        if draw_people:
            cv.blit(sp, x, y, tag=cid)
            person_z[cid] = cv.cur
        return sp, x, y

    # ---- floor
    fname = 'floors/floor_%d.png' % t['floor_tile']
    ftile = ramp_img(load_rgba(os.path.join(ASSETS, fname)), t['floor'][1:3])
    for ty in range(WALL_H, H, 16):
        for tx in range(0, W, 16):
            cv.blit(ftile, tx, ty)

    # ---- back wall: dark cap, face with lines, wainscot, baseboard
    cv.rect(0, 0, W, WALL_H, t['wall'])
    cv.rect(0, 0, W, 2, t['trim'])
    cv.rect(0, 2, W, 3, t['wall_line'])
    cv.rect(0, 11, W, 12, t['wall_line'])
    cv.rect(0, 20, W, WALL_H - 3, t['wainscot'])
    cv.rect(0, 20, W, 21, t['trim'])
    for x in range(8, W, 16):
        cv.rect(x, 22, x + 1, WALL_H - 3, t['wainscot_line'])
    cv.rect(0, WALL_H - 3, W, WALL_H, t['base'])
    cv.rect(0, WALL_H, W, WALL_H + 1, SHADE[t['floor'][1]])

    wb = fur('WHITEBOARD')
    if night:
        wb = wb.recolor({WHITE: LGRAY, LGRAY: GRAY})
    cv.blit(wb, 1, -5)
    for wx in (36, 104):                   # windows (hand-drawn)
        cv.blit(window_sprite(t), wx, 3)
    cv.blit(N(fur('PLANT_2')), 68, 6)
    cv.blit(N(fur('CLOCK')), 146, 5)
    cv.blit(N(calendar_sprite()), 164, 16)

    chair_map = {GREEN: NAVY, TEAL: INK, LIME: BLUE, INK: INK}
    chair_f = fur('CUSHIONED_CHAIR', 'CUSHIONED_CHAIR_FRONT', chair_map)
    chair_b = fur('CUSHIONED_CHAIR', 'CUSHIONED_CHAIR_BACK', chair_map)
    desk_src = fur('DESK', 'DESK_FRONT', t['desk'])

    def desk(x, y, w, d, legs):
        cv.blit(nine_slice(desk_src, (2, 11, 46, 27), 3, w, d + 1), x, y)
        if legs:
            for lx in (x + 1, x + w - 5):
                cv.blit(Sprite(4, 5, {(i, j): t['desk_leg'] for i in range(1, 3) for j in range(5)}), lx, y + d + 1)
            cv.begin()
            for yy in range(y + d + 1, y + d + 5):
                for xx in range(x + 3, x + w - 3):
                    if 0 <= yy < H and cv.get(xx, yy) in t['floor']:
                        cv.lift(xx, yy, SHADE[cv.get(xx, yy)])

    pc_back = fur('PC', 'PC_BACK')
    pc_front = fur('PC', 'PC_FRONT_ON_1')
    if night:
        pc_back = pc_back.recolor({WHITE: GRAY, LGRAY: DGRAY, GRAY: DGRAY})
        pc_front = pc_front.recolor({WHITE: LGRAY, LGRAY: GRAY, GREEN: CYAN, LIME: CYAN, TEAL: SKY})
    else:
        pc_front = pc_front.recolor({GREEN: SKY, LIME: CYAN, TEAL: BLUE})

    def glow(cx, cy, rx, ry):
        if not night:
            return
        cv.begin()
        up = {INK: NAVY, NAVY: BLUE, DGRAY: GRAY, GRAY: LGRAY, BLUE: SKY}
        for yy in range(cy - ry, cy + ry + 1):
            for xx in range(cx - rx, cx + rx + 1):
                if ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1 and 0 <= xx < W and 0 <= yy < H:
                    c = cv.get(xx, yy)
                    if c in up and ((xx + yy) % 2 == 0 or abs(xx - cx) < rx * 0.6):
                        cv.lift(xx, yy, up[c])

    pcs, lp, papers, arrows = {}, {}, {}, []

    def place_pc(cid, sp, x, y, view):
        x0, y0, x1, y1 = sp.bbox()
        cv.blit(sp, x, y)
        pcs[cid] = {'box': [x + x0, y + y0, x1 - x0, y1 - y0], 'center_x': x + (x0 + x1) / 2, 'view': view}

    def visible(sp, x, y, clip_y=None):
        x0, y0, x1, y1 = sp.bbox()
        if clip_y is not None:
            y1 = min(y1, clip_y - y)
        return [x + x0, y + y0, x1 - x0, y1 - y0]

    # ---- top row: chairs and people facing down (the desks cover their laps)
    for cid in TOP:
        x, y = person_position(cid)
        cv.blit(chair_f, x, y + 4)
        sp, _, _ = person(cid)
        lp[cid] = {'visible': visible(sp, x, y, I_TOP)}

    # ---- the island: 3 x 2 steel desks pushed together
    for i in range(3):
        desk(ISLAND_X + i * DESK_W, I_TOP, DESK_W, DESK_D, False)
    for i in range(3):
        desk(ISLAND_X + i * DESK_W, I_TOP + DESK_D, DESK_W, DESK_D, True)

    # flow arrows on the desk seams: 1 -> 2 -> 3 (right), 3 -> 4 (down), 4 -> 5 -> 6 (left)
    ac = INK if night else DGRAY
    for i in (1, 2):
        seam = ISLAND_X + i * DESK_W
        arrows.append(('right', seam - 2, I_TOP + 8))
        arrows.append(('left', seam - 3, I_TOP + DESK_D + 8))
    arrows.append(('down', COL_X[2] + 17, I_TOP + DESK_D - 3))
    for d, x, y in arrows:
        cv.blit(arrow_sprite(d, ac), x, y)

    # PCs centred on each person; top row backs, bottom row fronts (back to back across the island)
    for cid in TOP:
        glow(SEAT_X[cid], I_TOP + 1, 8, 3)
        place_pc(cid, pc_back, SEAT_X[cid] - 8, I_TOP + DESK_D - 26, 'back (screen faces the person)')
    for cid in BOTTOM:
        glow(SEAT_X[cid], ISLAND_BOTTOM + 2, 9, 4)
        place_pc(cid, pc_front, SEAT_X[cid] - 8, ISLAND_BOTTOM - 24, 'front (screen faces the person)')

    # paper spots beside the PC, on the side the paper moves on to
    for cid in TOP:
        papers[cid] = (SEAT_X[cid] + 11, I_TOP + 3)
    for cid in BOTTOM:
        papers[cid] = (SEAT_X[cid] - 17, I_TOP + DESK_D + 6)

    # touches on the desks: 課長's lamp, mugs
    cv.blit(lamp_sprite(night), SEAT_X['manager'] + 12, I_TOP + DESK_D + 2)
    glow(SEAT_X['manager'] + 15, I_TOP + DESK_D + 6, 5, 3)
    mug = N(mug_sprite())
    cv.blit(mug, SEAT_X['intake'] - 20, I_TOP + 4)
    cv.blit(mug, SEAT_X['reply'] + 13, I_TOP + DESK_D + 10)

    # ---- bottom row: people facing up, chair backs over their hips
    for cid in BOTTOM:
        x, y = person_position(cid)
        sp, _, _ = person(cid)
        cv.blit(chair_b, x, y + 15)
        lp[cid] = {'visible': visible(sp, x, y), 'chair_bottom': y + 15 + 16}

    # ---- office touches in the side aisles
    cv.blit(N(copier_sprite()), 2, 78)
    cv.blit(N(fur('BIN')), 4, 104)
    cv.blit(N(fur('PLANT')), 174, 60)
    cv.blit(N(fur('PLANT_2')), 175, 96)

    desks = {}
    for i, cid in enumerate(TOP):
        desks[cid] = [ISLAND_X + i * DESK_W, I_TOP, DESK_W, DESK_D]
    for i, cid in enumerate(BOTTOM):
        desks[cid] = [ISLAND_X + i * DESK_W, I_TOP + DESK_D, DESK_W, DESK_D + 6]
    return dict(cv=cv, lp=lp, papers=papers, desks=desks, pcs=pcs, person_z=person_z, arrows=arrows)


# ================================================================ layers and export
BW, BH, GAP = 231, 80, 10
BUBBLE_X = [18, 268, 518]                 # three bubbles per row (left, middle, right column), 19px apart
BADGE = 24                                # step badge (drawn by HTML) inside the bubble's top-left corner
PAUSE = [712, 12, 44, 44]                 # the II icon button: right:12px top:12px, 44x44


def to_image(rows, scale=S):
    """rows: list of rows of RGB tuples or None (transparent)."""
    h, w = len(rows), len(rows[0])
    im = Image.new('RGBA', (w, h))
    im.putdata([(c + (255,)) if c else (0, 0, 0, 0) for row in rows for c in row])
    return im.resize((w * scale, h * scale), Image.NEAREST)


def sprite_image(sp, scale):
    rows = [[sp.px.get((x, y)) for x in range(sp.w)] for y in range(sp.h)]
    return to_image(rows, scale)


def split_layers(theme):
    """Back (no people), front (what is drawn after a person, over that person's pixels)."""
    full = build_scene(theme, True)
    bare = build_scene(theme, False)
    cv, z = full['cv'], full['person_z']
    owner = {}
    for cid in CREW_IDS:
        frames, _ = crew_frames(cid)
        px0, py0 = person_position(cid)
        for sp in frames:
            for (x, y) in sp.px:
                X, Y = px0 + x, py0 + y
                if 0 <= X < W and 0 <= Y < H:
                    assert owner.get((X, Y), cid) == cid, f'people overlap at {(X, Y)}'
                    owner[(X, Y)] = cid
    back, front = [], []
    for y in range(H):
        brow, frow = [], []
        for x in range(W):
            cid = owner.get((x, y))
            if cid is None:
                brow.append(cv.px[y][x])
                frow.append(None)
            else:
                brow.append(bare['cv'].px[y][x])
                frow.append(cv.px[y][x] if cv.seq[y][x] > z[cid] else None)
        back.append(brow)
        front.append(frow)
    return full, back, front


def portrait(cid):
    layers = {}
    sp, _ = compose_character(CAST[cid], 'down', PORTRAIT_COL, layers)
    x0, y0, x1, y1 = sp.bbox()
    trimmed = Sprite(x1 - x0, y1 - y0, {(x - x0, y - y0): c for (x, y), c in sp.px.items()})
    eye_y = min(y for _, y in layers['whites']) - y0
    head = [x for (x, y) in layers['body'] | layers['hair'] if y - y0 <= eye_y + 3]
    head_cx = (min(head) + max(head) + 1) / 2 - x0
    sc = PORTRAIT_SCALE
    w, h = trimmed.w * sc, trimmed.h * sc
    face_left = int(max(0, min(w - 42, round(head_cx * sc - 21))))
    face_top = int(max(0, min(h - 36, (eye_y - 7) * sc)))
    return trimmed, {'width': w, 'height': h, 'scale': sc, 'faceTop': face_top, 'faceLeft': face_left}


def scaled_box(b):
    return [v * S for v in b]


def build_layout(scene=None):
    """layout.json: every coordinate in CSS px of the 768x640 room."""
    scene = scene or build_scene('day', True)
    lp, pcs, papers, desks = scene['lp'], scene['pcs'], scene['papers'], scene['desks']
    vis = {cid: scaled_box(lp[cid]['visible']) for cid in FLOW}
    top_y = min(vis[c][1] for c in TOP) - GAP - BH
    bottom_y = max(lp[c]['chair_bottom'] for c in BOTTOM) * S + GAP
    people = {}
    for cid in FLOW:
        fx, fy = person_position(cid)
        vx, vy, vw, vh = vis[cid]
        cx = vx + vw // 2
        col = (TOP if cid in TOP else BOTTOM).index(cid)
        bx = BUBBLE_X[col]
        if cid in TOP:      # above the person, tail down
            bubble = {'box': [bx, top_y, BW, BH], 'tail': {'edge': 'bottom', 'direction': 'down', 'x': cx - bx},
                      'anchor': [cx, vy]}
        else:               # backs to us: below the person, tail up
            cb = lp[cid]['chair_bottom'] * S
            bubble = {'box': [bx, bottom_y, BW, BH], 'tail': {'edge': 'top', 'direction': 'up', 'x': cx - bx},
                      'anchor': [cx, cb]}
        bubble['badge'] = [bx + 8, bubble['box'][1] + 8, BADGE, BADGE]
        _, pmeta = portrait(cid)
        people[cid] = {
            'step': STEP[cid],
            'label': LABELS[cid],
            'place': PLACES[cid],
            'facing': FACING[cid],
            'sprite_visible': vis[cid],
            'sprite_frame': [fx * S, fy * S, FRAME_W * S, FRAME_H * S],
            'seat': {'src': f'crew-{cid}-seat.png', 'left': fx * S, 'top': fy * S, 'width': FRAME_W * S,
                     'height': FRAME_H * S, 'frames': len(TYPE_FRAMES)},
            'portrait': {'src': f'crew-{cid}-portrait.png', **pmeta},
            'bubble': bubble,
            'desk': scaled_box(desks[cid]),
            'pc': {'box': scaled_box(pcs[cid]['box']), 'center_x': pcs[cid]['center_x'] * S, 'view': pcs[cid]['view']},
            'paper_spot': [papers[cid][0] * S, papers[cid][1] * S, 6 * S, 8 * S],
        }
    return {
        'canvas': {'width': W * S, 'height': H * S, 'scale': S, 'source': [W, H], 'tile': 16,
                   'note': f'All coordinates are CSS px in the {W * S}x{H * S} room (x, y, w, h from the top-left).'},
        'layers': {'order': ['back', 'people', 'front', 'paper', 'bubbles', 'pause_button'],
                   'back': {'day': 'room-back-day.png', 'night': 'room-back-night.png'},
                   'front': {'day': 'room-front-day.png', 'night': 'room-front-night.png'}},
        'paper': {'src': 'paper.png', 'width': 6 * S, 'height': 8 * S},
        'bubble_size': [BW, BH],
        'badge_note': 'bubble.badge: a 24x24 area inside the bubble top-left for the step number (drawn by HTML)',
        'pause_button': {'box': PAUSE, 'css': 'right:12px; top:12px; 44x44 icon button'},
        'flow': FLOW,
        'flow_arrows': [{'direction': d, 'box': [x * S, y * S, (6 if d != 'down' else 5) * S,
                                                 (5 if d != 'down' else 6) * S]} for d, x, y in scene['arrows']],
        'people': people,
    }


def overlaps(a, c):
    return a[0] < c[0] + c[2] and c[0] < a[0] + a[2] and a[1] < c[1] + c[3] and c[1] < a[1] + a[3]


def geometry_problems(lay):
    """Bubbles, badges, arrows and paper spots stay clear of what they must not cover."""
    problems = []
    ppl = lay['people']
    cw, ch = lay['canvas']['width'], lay['canvas']['height']
    pause = lay['pause_button']['box']
    for cid, p in ppl.items():
        bb = p['bubble']['box']
        if not (bb[0] >= 0 and bb[1] >= 0 and bb[0] + bb[2] <= cw and bb[1] + bb[3] <= ch):
            problems.append(f'{cid}: bubble outside the room {bb}')
        if overlaps(bb, pause):
            problems.append(f'{cid}: bubble covers the pause button')
        if not 16 <= p['bubble']['tail']['x'] <= bb[2] - 16:
            problems.append(f'{cid}: tail x {p["bubble"]["tail"]["x"]} too close to a corner')
        bx, by, bw, bh = p['bubble']['badge']
        if not (bx >= bb[0] and by >= bb[1] and bx + bw <= bb[0] + bb[2] and by + bh <= bb[1] + bb[3]):
            problems.append(f'{cid}: badge outside its bubble')
        if p['pc']['center_x'] != p['sprite_frame'][0] + p['sprite_frame'][2] / 2:
            problems.append(f'{cid}: PC not centred on the person')
        for q, o in ppl.items():
            if q != cid and overlaps(bb, o['bubble']['box']):
                problems.append(f'{cid}: bubble overlaps the {q} bubble')
            for k in ('sprite_visible', 'paper_spot'):
                if overlaps(bb, o[k]):
                    problems.append(f'{cid}: bubble covers {q}.{k}')
            if overlaps(bb, o['pc']['box']):
                problems.append(f'{cid}: bubble covers the {q} PC')
            if overlaps(p['paper_spot'], o['sprite_visible']) or overlaps(p['paper_spot'], o['pc']['box']):
                problems.append(f'{cid}: paper spot under {q}')
        for a in lay['flow_arrows']:
            if overlaps(a['box'], p['paper_spot']) or overlaps(a['box'], p['pc']['box']):
                problems.append(f'arrow {a["box"]} touches the {cid} paper spot or PC')
    return problems


def dump_json(obj, indent=0, lead=0):
    """JSON the way prettier writes it (80 columns): objects one key per line, scalar arrays inline when they fit.
    `lead` is the width already used on the line (indent + key)."""
    pad, pad1 = '  ' * indent, '  ' * (indent + 1)
    if isinstance(obj, dict):
        if not obj:
            return '{}'
        items = []
        for k, v in obj.items():
            key = f'{pad1}{json.dumps(k, ensure_ascii=False)}: '
            items.append(key + dump_json(v, indent + 1, len(key)))
        return '{\n' + ',\n'.join(items) + '\n' + pad + '}'
    if isinstance(obj, list):
        inline = '[' + ', '.join(dump_json(v, indent + 1) for v in obj) + ']'
        if all(not isinstance(v, (dict, list)) for v in obj) and max(lead, len(pad)) + len(inline) <= 80:
            return inline
        return '[\n' + ',\n'.join(pad1 + dump_json(v, indent + 1, len(pad1)) for v in obj) + '\n' + pad + ']'
    if isinstance(obj, float) and obj.is_integer():
        return str(int(obj))
    return json.dumps(obj, ensure_ascii=False)


def write_json(path, obj):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(dump_json(obj) + '\n')


def build_app(out=OUT_APP):
    os.makedirs(out, exist_ok=True)
    for th in ('day', 'night'):
        _, back, front = split_layers(th)
        to_image(back).save(os.path.join(out, f'room-back-{th}.png'), optimize=True)
        to_image(front).save(os.path.join(out, f'room-front-{th}.png'), optimize=True)
    for cid in CREW_IDS:
        frames, _ = crew_frames(cid)
        strip = Image.new('RGBA', (FRAME_W * S * len(frames), FRAME_H * S), (0, 0, 0, 0))
        for i, sp in enumerate(frames):
            strip.alpha_composite(sprite_image(sp, S), (i * FRAME_W * S, 0))
        strip.save(os.path.join(out, f'crew-{cid}-seat.png'), optimize=True)
        trimmed, _ = portrait(cid)
        sprite_image(trimmed, PORTRAIT_SCALE).save(os.path.join(out, f'crew-{cid}-portrait.png'), optimize=True)
    sprite_image(paper_sprite(), S).save(os.path.join(out, 'paper.png'), optimize=True)
    write_json(os.path.join(out, 'layout.json'), build_layout())


def build_preview():
    """Rewrite the approved preview: the whole room with the people, an annotated copy, layout.json."""
    from PIL import ImageFont
    os.makedirs(PREVIEW, exist_ok=True)
    rooms = {}
    for th in ('day', 'night'):
        full = build_scene(th, True)['cv']
        rooms[th] = to_image([list(row) for row in full.px]).convert('RGB')
        rooms[th].save(os.path.join(PREVIEW, f'room-{th}.png'), optimize=True)
    lay = build_layout()
    write_json(os.path.join(PREVIEW, 'layout.json'), lay)

    ann = rooms['day'].convert('RGBA')
    ov = Image.new('RGBA', ann.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    try:
        font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 13)
    except OSError:
        font = ImageFont.load_default()

    def label(xy, text, fill=(26, 28, 44, 255), bg=(244, 244, 244, 230)):
        tb = d.textbbox(xy, text, font=font)
        d.rectangle([tb[0] - 3, tb[1] - 2, tb[2] + 3, tb[3] + 2], fill=bg)
        d.text(xy, text, font=font, fill=fill)

    for cid, p in lay['people'].items():
        x, y, w, h = p['bubble']['box']
        d.rectangle([x, y, x + w - 1, y + h - 1], fill=(244, 244, 244, 150), outline=(177, 62, 83, 255), width=3)
        tx = x + p['bubble']['tail']['x']
        if p['bubble']['tail']['direction'] == 'down':
            d.polygon([(tx - 8, y + h - 1), (tx + 8, y + h - 1), (tx, y + h + 10)], fill=(177, 62, 83, 255))
        else:
            d.polygon([(tx - 8, y), (tx + 8, y), (tx, y - 10)], fill=(177, 62, 83, 255))
        bx, by, bw, bh = p['bubble']['badge']
        d.rectangle([bx, by, bx + bw - 1, by + bh - 1], fill=(59, 93, 201, 255))
        d.text((bx + 8, by + 4), str(p['step']), font=font, fill=(244, 244, 244, 255))
        label((x + 40, y + 10), f'bubble: {cid}')
        label((x + 40, y + 32), f'{x},{y} {w}x{h}', bg=(244, 244, 244, 180))
        vx, vy, vw, vh = p['sprite_visible']
        d.rectangle([vx, vy, vx + vw - 1, vy + vh - 1], outline=(56, 183, 100, 255), width=2)
        pbx, pby, pbw, pbh = p['pc']['box']
        d.rectangle([pbx, pby, pbx + pbw - 1, pby + pbh - 1], outline=(65, 166, 246, 255), width=2)
        px, py, pw, ph = p['paper_spot']
        d.rectangle([px, py, px + pw - 1, py + ph - 1], fill=(255, 205, 117, 200), outline=(26, 28, 44, 255), width=2)
        name = f"{p['step']} {cid}"
        if p['facing'] == 'down':
            label((vx - 4, vy - 2), name, bg=(167, 240, 112, 235))
        else:
            label((vx - 4, vy + vh - 22), name, bg=(167, 240, 112, 235))
    for a in lay['flow_arrows']:
        x, y, w, h = a['box']
        d.rectangle([x - 2, y - 2, x + w + 1, y + h + 1], outline=(177, 62, 83, 255), width=2)
    x, y, w, h = lay['pause_button']['box']
    d.rectangle([x, y, x + w - 1, y + h - 1], fill=(26, 28, 44, 170), outline=(244, 244, 244, 255), width=2)
    label((x - 50, y + h + 4), 'pause 44x44', fill=(244, 244, 244, 255), bg=(26, 28, 44, 220))
    ann.alpha_composite(ov)
    ann.convert('RGB').save(os.path.join(PREVIEW, 'room-day-annotated.png'))


# ================================================================ check
def _png(path):
    return Image.open(path).convert('RGBA')


def check():
    """Return a list of problems (empty = OK)."""
    problems = []

    def need(cond, msg):
        if not cond:
            problems.append(msg)
        return cond

    # build.py and the committed files must not have drifted: rebuild in memory (a temp dir) and compare bytes
    with tempfile.TemporaryDirectory() as tmp:
        build_app(tmp)
        for name in sorted(os.listdir(tmp)):
            committed = os.path.join(OUT_APP, name)
            if not need(os.path.exists(committed), f'drift: {name} is built but not committed'):
                continue
            with open(os.path.join(tmp, name), 'rb') as f1, open(committed, 'rb') as f2:
                need(f1.read() == f2.read(), f'drift: {name} differs from what build.py builds')
        for name in sorted(os.listdir(OUT_APP)):
            if name.endswith(('.png', '.json')):
                need(os.path.exists(os.path.join(tmp, name)), f'drift: {name} is committed but not built')

    layout_path = os.path.join(OUT_APP, 'layout.json')
    if not need(os.path.exists(layout_path), f'missing {layout_path}'):
        return problems
    with open(layout_path, encoding='utf-8') as f:
        lay = json.load(f)

    # required keys
    for k in ('canvas', 'layers', 'paper', 'pause_button', 'bubble_size', 'flow', 'flow_arrows', 'people'):
        need(k in lay, f'layout.json: missing "{k}"')
    if problems:
        return problems
    cw, ch = lay['canvas']['width'], lay['canvas']['height']
    need((cw, ch) == (768, 640), f'canvas is {cw}x{ch}, expected 768x640')
    need(lay['bubble_size'] == [231, 80], f"bubble_size {lay['bubble_size']}")
    need(lay['flow'] == ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager'], 'flow order')
    need(sorted(lay['people']) == sorted(CREW_IDS), f"people {sorted(lay['people'])}")
    for cid, p in lay['people'].items():
        for k in ('step', 'label', 'facing', 'seat', 'portrait', 'sprite_visible', 'sprite_frame', 'bubble', 'pc',
                  'paper_spot', 'desk'):
            need(k in p, f'{cid}: missing "{k}"')
        need(p.get('step') == lay['flow'].index(cid) + 1, f'{cid}: step should be its place in the flow')
        if 'seat' in p:
            for k in ('src', 'left', 'top', 'width', 'height', 'frames'):
                need(k in p['seat'], f'{cid}.seat: missing "{k}"')
        if 'portrait' in p:
            for k in ('src', 'width', 'height', 'scale', 'faceTop', 'faceLeft'):
                need(k in p['portrait'], f'{cid}.portrait: missing "{k}"')
        if 'bubble' in p:
            t = p['bubble'].get('tail', {})
            want = 'up' if cid in ('allocation', 'reply', 'manager') else 'down'
            need(t.get('direction') == want, f'{cid}.bubble.tail.direction should be {want}')
            need('badge' in p['bubble'], f'{cid}.bubble: missing "badge"')
    if problems:
        return problems

    # every referenced image exists, has the stated size, and uses only SWEETIE 16
    refs = [lay['layers'][k][th] for k in ('back', 'front') for th in ('day', 'night')]
    refs.append(lay['paper']['src'])
    for p in lay['people'].values():
        refs += [p['seat']['src'], p['portrait']['src']]
    images = {}
    for name in refs:
        path = os.path.join(OUT_APP, name)
        if not need(os.path.exists(path), f'missing image {name}'):
            continue
        im = _png(path)
        images[name] = im
        bad = {c[:3] for _, c in im.getcolors(1 << 20) if c[3] > 0 and c[:3] not in PAL}
        need(not bad, f'{name}: {len(bad)} colours outside SWEETIE 16, e.g. {sorted(bad)[:3]}')
        alphas = {c[3] for _, c in im.getcolors(1 << 20)}
        need(alphas <= {0, 255}, f'{name}: semi-transparent pixels {sorted(alphas)}')
    if problems:
        return problems
    for th in ('day', 'night'):
        need(images[lay['layers']['back'][th]].size == (cw, ch), f'back {th} size')
        need(images[lay['layers']['front'][th]].size == (cw, ch), f'front {th} size')
        need(min(c[3] for _, c in images[lay['layers']['back'][th]].getcolors(1 << 20)) == 255,
             f'back {th} must be opaque')
    for cid, p in lay['people'].items():
        s = p['seat']
        need(images[s['src']].size == (s['width'] * s['frames'], s['height']), f'{cid} seat size')
        need([s['left'], s['top'], s['width'], s['height']] == p['sprite_frame'], f'{cid} seat box != sprite_frame')
        pt = p['portrait']
        need(images[pt['src']].size == (pt['width'], pt['height']), f'{cid} portrait size')
        need(0 <= pt['faceLeft'] <= pt['width'] - 42 and 0 <= pt['faceTop'] <= pt['height'] - 36,
             f'{cid} face window outside the portrait')

    for msg in geometry_problems(lay):
        need(False, msg)

    # back + people (frame 0) + front == preview, pixel for pixel
    for th in ('day', 'night'):
        comp = images[lay['layers']['back'][th]].copy()
        for p in lay['people'].values():
            s = p['seat']
            frame0 = images[s['src']].crop((0, 0, s['width'], s['height']))
            comp.alpha_composite(frame0, (s['left'], s['top']))
        comp.alpha_composite(images[lay['layers']['front'][th]])
        prev_path = os.path.join(PREVIEW, f'room-{th}.png')
        if not need(os.path.exists(prev_path), f'missing preview {prev_path}'):
            continue
        prev = _png(prev_path)
        need(prev.size == comp.size, f'preview {th} size {prev.size}')
        if prev.size == comp.size:
            a, b = comp.tobytes(), prev.tobytes()
            diff = sum(1 for i in range(0, len(a), 4) if a[i:i + 3] != b[i:i + 3])
            need(diff == 0, f'layers composite to the preview ({th}): {diff} pixels differ')

    # same values as the preview's layout.json for the keys they share
    prev_lay_path = os.path.join(PREVIEW, 'layout.json')
    if need(os.path.exists(prev_lay_path), 'missing preview layout.json'):
        with open(prev_lay_path, encoding='utf-8') as f:
            prev_lay = json.load(f)
        for cid, pp in prev_lay['people'].items():
            for k in ('step', 'facing', 'sprite_visible', 'sprite_frame', 'desk', 'paper_spot', 'pc', 'seat', 'portrait'):
                need(lay['people'][cid].get(k) == pp.get(k), f'{cid}.{k} differs from the preview')
            for k in ('box', 'tail', 'anchor', 'badge'):
                need(lay['people'][cid]['bubble'].get(k) == pp['bubble'].get(k), f'{cid}.bubble.{k} differs from the preview')
        for k in ('canvas', 'pause_button', 'bubble_size', 'flow', 'flow_arrows', 'paper'):
            need(lay.get(k) == prev_lay.get(k), f'{k} differs from the preview')
    return problems


def main(argv):
    if '--check' in argv:
        problems = check()
        for p in problems:
            print('FAIL', p)
        print('check:', 'OK' if not problems else f'{len(problems)} problem(s)')
        return 1 if problems else 0
    if '--preview' in argv:
        build_preview()
        print('wrote', PREVIEW)
        return 0
    build_app()
    print('wrote', OUT_APP)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
