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
PREVIEW = os.path.join(REPO, 'docs', 'superpowers', 'plans', 'pixel-office-v2-preview')

PAL_HEX = ['1a1c2c', '5d275d', 'b13e53', 'ef7d57', 'ffcd75', 'a7f070', '38b764', '257179',
           '29366f', '3b5dc9', '41a6f6', '73eff7', 'f4f4f4', '94b0c2', '566c86', '333c57']
PAL = [tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) for h in PAL_HEX]
CREW_IDS = ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager']


# ================================================================ art
ART = os.path.join(SOURCES, 'webview-ui', 'src', 'characters', 'art')
ASSETS = os.path.join(SOURCES, 'webview-ui', 'public', 'assets')
FUR = os.path.join(ASSETS, 'furniture')

W, H, S = 192, 156, 4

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

WALL_H = 32
ISLAND_X, DESK_W = 48, 48
DESK_D = 20                     # depth of one desk top
I_TOP = 66                      # island top y
ISLAND_BOTTOM = I_TOP + 2 * DESK_D
SEAT_X = {'intake': 72, 'extraction': 120, 'allocation': 72, 'matching': 120}
MGR_X = 96
MGR_DESK_Y = 42
MGR_DESK_W, MGR_DESK_D = 32, 14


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


FACING = {'manager': 'down', 'intake': 'down', 'extraction': 'down',
          'allocation': 'up', 'matching': 'up', 'reply': 'right'}
TYPE_FRAMES = (3, 4)            # sheet columns type1, type2 (seated frame 0 of the room = type1)
PORTRAIT_COL = 1                # walk2: standing, facing the viewer
PORTRAIT_SCALE = 3
LABELS = {'intake': '受付係', 'extraction': '読取係', 'matching': '照合係',
          'allocation': '在庫係', 'reply': '回答係', 'manager': '課長'}
PLACES = {'intake': 'island top-left', 'extraction': 'island top-right',
          'matching': 'island bottom-right', 'allocation': 'island bottom-left',
          'reply': 'island left end (お誕生日席)', 'manager': '課長席 (back wall, facing the island)'}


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
    if cid == 'manager':
        return MGR_X - 8, MGR_DESK_Y - 26
    if cid in ('intake', 'extraction'):
        return SEAT_X[cid] - 8, I_TOP - 26
    if cid in ('allocation', 'matching'):
        return SEAT_X[cid] - 8, ISLAND_BOTTOM - 5
    return ISLAND_X - 15, I_TOP              # reply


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
    for wx in (34, MGR_X - 15):            # windows (hand-drawn); the 2nd is behind 課長
        cv.blit(window_sprite(t), wx, 3)
    cv.blit(N(fur('CLOCK')), 150, 5)
    cv.blit(N(calendar_sprite()), 171, 16)
    cv.blit(N(fur('PLANT_2')), 66, 6)

    steel = {ORANGE: LGRAY, RED: GRAY, PLUM: DGRAY, YELLOW: WHITE}
    if night:
        steel = {ORANGE: GRAY, RED: DGRAY, PLUM: INK, YELLOW: LGRAY}

    chair_map = {GREEN: NAVY, TEAL: INK, LIME: BLUE, INK: INK}
    chair_f = fur('CUSHIONED_CHAIR', 'CUSHIONED_CHAIR_FRONT', chair_map)
    chair_b = fur('CUSHIONED_CHAIR', 'CUSHIONED_CHAIR_BACK', chair_map)
    chair_s = fur('CUSHIONED_CHAIR', 'CUSHIONED_CHAIR_SIDE', chair_map)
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
    pc_side = fur('PC', 'PC_SIDE')
    if night:
        pc_back = pc_back.recolor({WHITE: GRAY, LGRAY: DGRAY, GRAY: DGRAY})
        pc_side = pc_side.recolor({WHITE: GRAY, LGRAY: DGRAY})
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

    papers, pcs, lp = {}, {}, {}

    def place_pc(cid, sp, x, y, view):
        x0, y0, x1, y1 = sp.bbox()
        cv.blit(sp, x, y)
        pcs[cid] = {'box': [x + x0, y + y0, x1 - x0, y1 - y0], 'center_x': x + (x0 + x1) / 2, 'view': view}

    def visible(sp, x, y, clip_y=None):
        x0, y0, x1, y1 = sp.bbox()
        if clip_y is not None:
            y1 = min(y1, clip_y - y)
        return [x + x0, y + y0, x1 - x0, y1 - y0]

    # ---- 課長席: chair, 課長 facing down, desk, PC centred in front of him
    mdx = MGR_X - MGR_DESK_W // 2
    mx, my = person_position('manager')
    cv.blit(chair_f, mx, my + 4)
    msp, _, _ = person('manager')
    lp['manager'] = {'visible': visible(msp, mx, my, MGR_DESK_Y)}
    desk(mdx, MGR_DESK_Y, MGR_DESK_W, MGR_DESK_D, True)
    glow(MGR_X, MGR_DESK_Y + 1, 8, 3)
    glow(mdx + 4, MGR_DESK_Y + 4, 5, 3)
    place_pc('manager', pc_back, MGR_X - 8, MGR_DESK_Y + MGR_DESK_D - 23, 'back (screen faces 課長)')
    cv.blit(lamp_sprite(night), mdx + 1, MGR_DESK_Y - 1)
    papers['manager'] = (MGR_X + 8, MGR_DESK_Y + 4)

    # ---- top row (facing down): chair, person; the desk covers the lap
    for cid in ('intake', 'extraction'):
        x, y = person_position(cid)
        cv.blit(chair_f, x, y + 4)
        sp, _, _ = person(cid)
        lp[cid] = {'visible': visible(sp, x, y, I_TOP)}

    # ---- 回答係 (お誕生日席) chair at the left end
    rx, ry = person_position('reply')
    cv.blit(chair_s, rx - 2, ry + 15)

    # ---- island: 4 steel desks pushed together (2x2)
    for col in range(2):
        desk(ISLAND_X + col * DESK_W, I_TOP, DESK_W, DESK_D, False)
    for col in range(2):
        desk(ISLAND_X + col * DESK_W, I_TOP + DESK_D, DESK_W, DESK_D, True)

    # PCs centred on each person's column: top row backs (screens face them), bottom row fronts
    for cid in ('intake', 'extraction'):
        glow(SEAT_X[cid], I_TOP + 1, 8, 3)
        place_pc(cid, pc_back, SEAT_X[cid] - 8, I_TOP + DESK_D - 26, 'back (screen faces the person)')
    for cid in ('allocation', 'matching'):
        glow(SEAT_X[cid], ISLAND_BOTTOM + 2, 9, 4)
        place_pc(cid, pc_front, SEAT_X[cid] - 8, ISLAND_BOTTOM - 24, 'front (screen faces the person)')
    # 回答's PC on the island end, in 回答's row, screen facing left (toward 回答)
    glow(ISLAND_X - 1, ry + 9, 5, 6)
    place_pc('reply', pc_side, ISLAND_X - 1, ry - 1, 'side (screen faces 回答, to the left)')

    papers['intake'] = (SEAT_X['intake'] + 12, I_TOP + 4)
    papers['extraction'] = (SEAT_X['extraction'] + 12, I_TOP + 4)
    papers['allocation'] = (SEAT_X['allocation'] + 12, I_TOP + DESK_D + 6)
    papers['matching'] = (SEAT_X['matching'] - 18, I_TOP + DESK_D + 6)
    papers['reply'] = (ISLAND_X + 1, I_TOP + DESK_D + 6)

    rsp, _, _ = person('reply')
    lp['reply'] = {'visible': visible(rsp, rx, ry)}

    mug = N(mug_sprite())
    cv.blit(mug, SEAT_X['extraction'] - 18, I_TOP + 6)
    cv.blit(mug, SEAT_X['matching'] + 12, I_TOP + DESK_D + 9)

    # ---- bottom row (facing up): person, chair back over the hips
    for cid in ('allocation', 'matching'):
        x, y = person_position(cid)
        sp, _, _ = person(cid)
        cv.blit(chair_b, x, y + 15)
        lp[cid] = {'visible': visible(sp, x, y), 'chair_bottom': y + 15 + 16}

    # ---- office touches
    cv.blit(N(copier_sprite()), 2, 98)
    cv.blit(N(fur('BIN')), 18, 116)
    cv.blit(fur('SMALL_TABLE', 'SMALL_TABLE_FRONT', steel), 156, 52)
    cv.blit(N(fur('COFFEE')), 154, 60)
    cv.blit(N(fur('COFFEE')), 164, 62)
    cv.blit(N(fur('PLANT')), 175, 112)

    desks = {
        'manager': [mdx, MGR_DESK_Y, MGR_DESK_W, MGR_DESK_D + 6],
        'intake': [ISLAND_X, I_TOP, DESK_W, DESK_D],
        'extraction': [ISLAND_X + DESK_W, I_TOP, DESK_W, DESK_D],
        'allocation': [ISLAND_X, I_TOP + DESK_D, DESK_W, DESK_D + 6],
        'matching': [ISLAND_X + DESK_W, I_TOP + DESK_D, DESK_W, DESK_D + 6],
        'reply': None,
    }
    return dict(cv=cv, lp=lp, papers=papers, desks=desks, pcs=pcs, person_z=person_z)


# ================================================================ layers and export
BW, BH, GAP, TAIL = 231, 80, 10, 24
PAUSE = [596, 12, 160, 44]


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


def bubbles_for(lp):
    out = {}
    for cid, p in lp.items():
        vx, vy, vw, vh = p['sprite_visible']
        cx = vx + vw // 2
        if cid in ('allocation', 'matching'):          # backs to us: bubble below, tail up
            top = p['chair_bottom'] + GAP
            edge, direction, anchor = 'top', 'up', [cx, p['chair_bottom']]
        else:
            top = vy - GAP - BH
            edge, direction, anchor = 'bottom', 'down', [cx, vy]
        x = cx + TAIL - BW if cid in ('intake', 'allocation', 'reply') else cx - TAIL
        x = max(4, min(W * S - 4 - BW, x))
        out[cid] = {'box': [x, top, BW, BH], 'tail': {'edge': edge, 'direction': direction, 'x': cx - x},
                    'anchor': anchor}
    return out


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


def build_layout():
    scene = build_scene('day', True)
    lp, pcs, papers, desks = scene['lp'], scene['pcs'], scene['papers'], scene['desks']
    people = {}
    for cid in CREW_IDS:
        fx, fy = person_position(cid)
        p = {'sprite_visible': scaled_box(lp[cid]['visible']),
             'sprite_frame': [fx * S, fy * S, FRAME_W * S, FRAME_H * S]}
        if 'chair_bottom' in lp[cid]:
            p['chair_bottom'] = lp[cid]['chair_bottom'] * S
        people[cid] = p
    bub = bubbles_for(people)
    out_people = {}
    for cid in CREW_IDS:
        p = people[cid]
        _, pmeta = portrait(cid)
        pc = pcs[cid]
        out_people[cid] = {
            'label': LABELS[cid],
            'place': PLACES[cid],
            'facing': FACING[cid],
            'sprite_visible': p['sprite_visible'],
            'sprite_frame': p['sprite_frame'],
            'seat': {'src': f'crew-{cid}-seat.png', 'left': p['sprite_frame'][0], 'top': p['sprite_frame'][1],
                     'width': FRAME_W * S, 'height': FRAME_H * S, 'frames': len(TYPE_FRAMES)},
            'portrait': {'src': f'crew-{cid}-portrait.png', **pmeta},
            'bubble': bub[cid],
            'desk': scaled_box(desks[cid]) if desks[cid] else None,
            'pc': {'box': scaled_box(pc['box']), 'center_x': pc['center_x'] * S, 'view': pc['view']},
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
        'pause_button': {'box': PAUSE, 'css': 'right:12px; top:12px; min-height:44px (width is approximate)'},
        'flow': ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager'],
        'people': out_people,
    }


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
    """Rewrite the approved preview (whole room with the people, annotated copy, layout.json)."""
    from PIL import ImageFont
    os.makedirs(PREVIEW, exist_ok=True)
    rooms = {}
    for th in ('day', 'night'):
        full = build_scene(th, True)['cv']
        rows = [[c for c in row] for row in full.px]
        rooms[th] = to_image(rows).convert('RGB')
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
        label((x + 8, y + 8), f'bubble: {cid}')
        label((x + 8, y + 30), f'{x},{y} {w}x{h}', bg=(244, 244, 244, 180))
        vx, vy, vw, vh = p['sprite_visible']
        d.rectangle([vx, vy, vx + vw - 1, vy + vh - 1], outline=(56, 183, 100, 255), width=2)
        bx, by, bw, bh = p['pc']['box']
        d.rectangle([bx, by, bx + bw - 1, by + bh - 1], outline=(65, 166, 246, 255), width=2)
        cx = p['pc']['center_x']
        d.line([(cx, by - 4), (cx, by + bh + 4)], fill=(65, 166, 246, 255), width=1)
        px, py, pw, ph = p['paper_spot']
        d.rectangle([px, py, px + pw - 1, py + ph - 1], fill=(255, 205, 117, 200), outline=(26, 28, 44, 255), width=2)
        label((px - 6, py + ph + 2), 'paper', bg=(255, 205, 117, 230))
        name = {'reply': 'reply (end seat)', 'manager': 'manager (kacho)'}.get(cid, cid)
        if cid in ('allocation', 'matching'):
            label((vx - 20, vy + vh - 40), name, bg=(167, 240, 112, 235))
        elif cid == 'reply':
            label((vx - 60, vy + vh + 4), name, bg=(167, 240, 112, 235))
        else:
            label((vx - 6, vy + vh - 18), name, bg=(167, 240, 112, 235))
    dx, dy, dw, dh = lay['people']['manager']['desk']
    d.rectangle([dx, dy, dx + dw - 1, dy + dh - 1], outline=(59, 93, 201, 255), width=3)
    label((dx + dw + 6, dy + 20), 'manager desk (kacho-seki)', bg=(167, 240, 112, 235))
    x, y, w, h = PAUSE
    d.rectangle([x, y, x + w - 1, y + h - 1], fill=(26, 28, 44, 170), outline=(244, 244, 244, 255), width=2)
    label((x + 10, y + 14), 'pause button', fill=(244, 244, 244, 255), bg=(26, 28, 44, 0))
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
    for k in ('canvas', 'layers', 'paper', 'pause_button', 'bubble_size', 'flow', 'people'):
        need(k in lay, f'layout.json: missing "{k}"')
    if problems:
        return problems
    cw, ch = lay['canvas']['width'], lay['canvas']['height']
    need((cw, ch) == (768, 624), f'canvas is {cw}x{ch}, expected 768x624')
    need(lay['bubble_size'] == [231, 80], f"bubble_size {lay['bubble_size']}")
    need(lay['flow'] == ['intake', 'extraction', 'matching', 'allocation', 'reply', 'manager'], 'flow order')
    need(sorted(lay['people']) == sorted(CREW_IDS), f"people {sorted(lay['people'])}")
    for cid, p in lay['people'].items():
        for k in ('label', 'facing', 'seat', 'portrait', 'sprite_visible', 'sprite_frame', 'bubble', 'pc',
                  'paper_spot', 'desk'):
            need(k in p, f'{cid}: missing "{k}"')
        if 'seat' in p:
            for k in ('src', 'left', 'top', 'width', 'height', 'frames'):
                need(k in p['seat'], f'{cid}.seat: missing "{k}"')
        if 'portrait' in p:
            for k in ('src', 'width', 'height', 'scale', 'faceTop', 'faceLeft'):
                need(k in p['portrait'], f'{cid}.portrait: missing "{k}"')
        if 'bubble' in p:
            t = p['bubble'].get('tail', {})
            want = 'up' if cid in ('matching', 'allocation') else 'down'
            need(t.get('direction') == want, f'{cid}.bubble.tail.direction should be {want}')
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
            for k in ('sprite_visible', 'sprite_frame', 'desk', 'paper_spot', 'pc'):
                need(lay['people'][cid].get(k) == pp.get(k), f'{cid}.{k} differs from the preview')
            for k in ('box', 'anchor'):
                need(lay['people'][cid]['bubble'].get(k) == pp['bubble'].get(k), f'{cid}.bubble.{k} differs from the preview')
        need(lay['pause_button'] == prev_lay.get('pause_button'), 'pause_button differs from the preview')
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
