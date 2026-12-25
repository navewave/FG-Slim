"""Generate the README size charts from the table in STATUS.md.

  assets/size-comparison.svg  all games stacked: stock install vs after FG-Slim
  assets/size-by-game.svg     one row per game: stock vs after FG-Slim

Sizes are read straight from STATUS.md ("Orig Size" and "Slimmed Size"
columns; where a cell lists several sizes the smallest is used), so after
updating STATUS.md just run:  python tools/make_size_chart.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Per game: STATUS.md name -> (short label, display name, color, optional extra GB).
# The extra is an optional cut STATUS.md lists only in its notes (voice packs),
# subtracted so the chart shows every option turned on.
GAME_INFO = {
    "Tekken 8":                          ("Tekken 8",   "Tekken 8",                        "#338ced", 0),
    "Street Fighter 6":                  ("SF6",        "Street Fighter 6",                "#e76624", 0),
    "Street Fighter V":                  ("SFV",        "Street Fighter V",                "#c9544d", 0),  # all costumes and stages kept
    "Tekken 7":                          ("Tekken 7",   "Tekken 7",                        "#00a888", 0),
    "The King of Fighters XV":           ("KOF XV",     "The King of Fighters XV",         "#d28e05", 0),
    "Street Fighter V":                  ("SFV",        "Street Fighter V",                "#c4955f", 0),
    "Fatal Fury: City of the Wolves":    ("Fatal Fury", "Fatal Fury: City of the Wolves",  "#e24d8b", 0),
    "Samurai Shodown":                   ("SamSho",     "Samurai Shodown",                 "#0aac23", 0),
    "Guilty Gear -Strive-":              ("GGST",       "Guilty Gear -Strive-",            "#9887ef", 0),
    "BlazBlue: Cross Tag Battle":        ("BBTag",      "BlazBlue: Cross Tag Battle",      "#eb6263", 0.80),  # JP or EN voices
    "Granblue Fantasy Versus: Rising":   ("GBVSR",      "Granblue Fantasy Versus: Rising", "#5ec8f2", 0),
    "Persona 4 Arena Ultimax":           ("P4AU",       "Persona 4 Arena Ultimax",         "#e8c547", 1.81),  # battle voices
    "Melty Blood: Type Lumina":          ("MBTL",       "Melty Blood: Type Lumina",        "#b25fd6", 0),
    "SoulCalibur VI":                    ("SC6",        "SoulCalibur VI",                  "#7fbf4d", 0),
    "BlazBlue Centralfiction":           ("BBCF",       "BlazBlue Centralfiction",         "#f29a6b", 0),
    "Under Night In-Birth II Sys:Celes": ("UNI2",       "Under Night In-Birth II",         "#5b74e0", 0),
    "Ultra Street Fighter IV":           ("USF4",       "Ultra Street Fighter IV",         "#2fd6c0", 0.08),  # voices
}
FALLBACK_COLOR = "#9c9c9c"


def load_games():
    """(short, display, stock GB, slim GB, color) for every game with sizes, biggest first."""
    games = []
    for line in (ROOT / "STATUS.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):          # only the first table
            break
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 7 or cells[1] in ("Game", "---"):
            continue
        stock = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*GB", cells[4])]
        slim = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*GB", cells[5])]
        if not stock or not slim:
            continue                        # no sizes yet
        short, display, color, extra = GAME_INFO.get(cells[1], (cells[1], cells[1], FALLBACK_COLOR, 0))
        games.append((short, display, max(stock), min(slim) - extra, color))
    games.sort(key=lambda g: -g[2])
    return games


GAMES = load_games()
N = len(GAMES)
COLORS = [g[4] for g in GAMES]
stock_vals = [g[2] for g in GAMES]
slim_vals = [g[3] for g in GAMES]
total_stock = sum(stock_vals)
total_slim = sum(slim_vals)
saved = total_stock - total_slim
pct = saved / total_stock * 100

W = 960
PAD_X = 48
BG = "#0f1115"
TEXT = "#efefef"
TEXT2 = "#9c9c9c"
ACCENT = "#5aa6f5"
STOCK_OPACITY = 0.55   # "before" is faded, "after" is full strength
FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"


def fmt(gb):
    return f"{gb:.0f}" if gb >= 10 else f"{gb:.1f}"


def svg_open(h, title):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" font-family="{FONT}">',
            f'<title>{title}</title>',
            f'<rect width="{W}" height="{h}" rx="16" fill="{BG}"/>']


def write(name, parts):
    out = ROOT / "assets" / name
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(parts + ["</svg>"]), encoding="utf-8")
    print(out)


# ---------------------------------------------------------------- chart 1: stacked
def stacked_chart():
    H = 500
    BAR_X = PAD_X
    BAR_W = W - PAD_X * 2 - 120     # room on the right for the totals
    BAR_H = 28
    GAP = 2
    TOP_Y, BOT_Y = 250, 350
    ROW_GAP = 18
    scale = BAR_W / total_stock

    def bar(values, opacity, y):
        out, centres, x = [], [], BAR_X
        for i, v in enumerate(values):
            w = v * scale
            bw = max(w - GAP, 1.5)
            out.append(f'<rect x="{x:.1f}" y="{y}" width="{bw:.1f}" height="{BAR_H}" rx="4" fill="{COLORS[i]}" fill-opacity="{opacity}">'
                       f'<title>{GAMES[i][1]}: {v:.2f} GB</title></rect>')
            centres.append(x + bw / 2)
            x += w
        return out, centres

    def fanned_labels(centres, values, edge_y, direction, value_fill):
        """Labels spread evenly in two staggered rows, joined to their blocks by leader lines."""
        out, slot_w = [], BAR_W / N
        for i, (cx, v) in enumerate(zip(centres, values)):
            sx = BAR_X + slot_w * (i + 0.5)
            text_base = edge_y + direction * (30 + (i % 2) * ROW_GAP)
            knee = edge_y + direction * 8
            line_end = (text_base - 12) if direction > 0 else (text_base + 4)
            out.append(f'<polyline points="{cx:.1f},{edge_y + direction * 2} {cx:.1f},{knee} {sx:.1f},{line_end}" '
                       f'fill="none" stroke="{COLORS[i]}" stroke-opacity="0.8" stroke-width="1.2"/>')
            out.append(f'<text x="{sx:.1f}" y="{text_base}" font-size="11.5" text-anchor="middle" fill="{TEXT}">'
                       f'{GAMES[i][0]} <tspan fill="{value_fill}" font-weight="600">{fmt(v)}</tspan></text>')
        return out

    top, top_c = bar(stock_vals, STOCK_OPACITY, TOP_Y)
    bot, bot_c = bar(slim_vals, 1, BOT_Y)

    p = svg_open(H, f"FG-Slim: {N} fighting games, {total_stock:.0f} GB stock vs {total_slim:.0f} GB slimmed")
    p.append(f'<text x="{PAD_X}" y="62" font-size="15" fill="{TEXT2}" letter-spacing="0.5">ALL {N} SUPPORTED GAMES, INSTALLED</text>')
    p.append(f'<text x="{PAD_X}" y="118" font-size="52" font-weight="700" fill="{TEXT}">{total_stock:.0f} GB '
             f'<tspan fill="{TEXT2}" font-weight="400">→</tspan> <tspan fill="{ACCENT}">{total_slim:.0f} GB</tspan></text>')
    p.append(f'<text x="{PAD_X}" y="150" font-size="17" fill="{TEXT2}">'
             f'<tspan fill="{TEXT}" font-weight="600">{saved:.0f} GB freed ({pct:.0f}% smaller)</tspan>'
             f' · training mode and online play still work</text>')

    # Ribbons linking each game's stock block to its slimmed block
    x_top = x_bot = BAR_X
    for i, (st, sl) in enumerate(zip(stock_vals, slim_vals)):
        tx0, tx1 = x_top, x_top + st * scale - GAP
        bx0, bx1 = x_bot, x_bot + sl * scale - GAP
        y0, y1 = TOP_Y + BAR_H + 3, BOT_Y - 3
        my = (y0 + y1) / 2
        p.append(f'<path d="M{tx0:.1f},{y0} C{tx0:.1f},{my} {bx0:.1f},{my} {bx0:.1f},{y1} '
                 f'L{bx1:.1f},{y1} C{bx1:.1f},{my} {tx1:.1f},{my} {tx1:.1f},{y0} Z" fill="{COLORS[i]}" fill-opacity="0.16"/>')
        x_top += st * scale
        x_bot += sl * scale

    p += top + bot
    p += fanned_labels(top_c, stock_vals, TOP_Y, -1, TEXT2)
    p += fanned_labels(bot_c, slim_vals, BOT_Y + BAR_H, +1, ACCENT)

    end_top = BAR_X + total_stock * scale
    end_bot = BAR_X + total_slim * scale
    p.append(f'<text x="{end_top + 12:.1f}" y="{TOP_Y + 13}" font-size="16" font-weight="700" fill="{TEXT}">{total_stock:.0f} GB</text>')
    p.append(f'<text x="{end_top + 12:.1f}" y="{TOP_Y + 28}" font-size="11.5" fill="{TEXT2}">stock install</text>')
    p.append(f'<text x="{end_bot + 12:.1f}" y="{BOT_Y + 13}" font-size="16" font-weight="700" fill="{ACCENT}">{total_slim:.0f} GB</text>')
    p.append(f'<text x="{end_bot + 12:.1f}" y="{BOT_Y + 28}" font-size="11.5" fill="{TEXT2}">FG-Slim, most aggressive</text>')
    p.append(f'<line x1="{end_top:.1f}" y1="{BOT_Y - 4}" x2="{end_top:.1f}" y2="{BOT_Y + BAR_H + 4}" stroke="{TEXT2}" stroke-width="1.5" stroke-dasharray="3 3"/>')
    p.append(f'<text x="{end_top - 8:.1f}" y="{BOT_Y + 19}" font-size="14" font-weight="600" fill="{TEXT2}" text-anchor="end">{saved:.0f} GB freed</text>')
    p.append(f'<text x="{PAD_X}" y="{H - 24}" font-size="11" fill="{TEXT2}">Sizes in GB, measured on real installs. Most aggressive = strongest settings; options picked by hand only are not counted.</text>')
    write("size-comparison.svg", p)


# ---------------------------------------------------------------- chart 2: per game
def per_game_chart():
    TOP = 120
    ROW = 36
    BAR_H = 18
    NAME_W = 236
    BAR_X = PAD_X + NAME_W
    BAR_W = 470
    H = TOP + ROW * N + 44
    scale = BAR_W / max(stock_vals)

    p = svg_open(H, f"FG-Slim: size of each game, stock vs slimmed")
    p.append(f'<text x="{PAD_X}" y="62" font-size="15" fill="{TEXT2}" letter-spacing="0.5">GAME BY GAME</text>')
    p.append(f'<text x="{PAD_X}" y="92" font-size="22" font-weight="700" fill="{TEXT}">How much each game shrinks</text>')

    # Legend: faded = stock, solid = after FG-Slim
    lx = W - PAD_X - 268
    p.append(f'<rect x="{lx}" y="78" width="22" height="12" rx="3" fill="{TEXT2}" fill-opacity="{STOCK_OPACITY - 0.2}"/>')
    p.append(f'<text x="{lx + 30}" y="87" font-size="12" fill="{TEXT2}">stock install</text>')
    p.append(f'<rect x="{lx + 124}" y="78" width="22" height="12" rx="3" fill="{TEXT}"/>')
    p.append(f'<text x="{lx + 154}" y="87" font-size="12" fill="{TEXT2}">after FG-Slim</text>')
    p.append(f'<text x="{W - PAD_X}" y="{TOP - 8}" font-size="11" fill="{TEXT2}" text-anchor="end">saved</text>')

    for i, (short, display, stock, slim, color) in enumerate(GAMES):
        y = TOP + i * ROW
        if i:
            p.append(f'<line x1="{PAD_X}" y1="{y - 6}" x2="{W - PAD_X}" y2="{y - 6}" stroke="#1d2129" stroke-width="1"/>')
        p.append(f'<text x="{BAR_X - 16}" y="{y + 15}" font-size="13" fill="{TEXT}" text-anchor="end">{display}</text>')
        # One bar: faded stock size behind, solid slimmed size on top from the left
        sw, lw = stock * scale, max(slim * scale, 3)
        by = y + 3
        p.append(f'<rect x="{BAR_X}" y="{by}" width="{sw:.1f}" height="{BAR_H}" rx="4" fill="{color}" fill-opacity="{STOCK_OPACITY - 0.2}">'
                 f'<title>{display}: {stock:.2f} GB stock</title></rect>')
        p.append(f'<rect x="{BAR_X}" y="{by}" width="{lw:.1f}" height="{BAR_H}" rx="4" fill="{color}">'
                 f'<title>{display}: {slim:.2f} GB after FG-Slim</title></rect>')
        # slimmed size just past the solid part, over the faded part
        label = f"{fmt(slim)} GB"
        label_w = len(label) * 7
        p.append(f'<text x="{BAR_X + lw + 6:.1f}" y="{by + 13.5}" font-size="11.5" font-weight="700" fill="{TEXT}">{label}</text>')
        stock_x = max(sw + 8, lw + 6 + label_w + 10)
        p.append(f'<text x="{BAR_X + stock_x:.1f}" y="{by + 13.5}" font-size="11.5" fill="{TEXT2}">{fmt(stock)} GB</text>')
        p.append(f'<text x="{W - PAD_X}" y="{y + 15}" font-size="14" font-weight="700" fill="{TEXT}" text-anchor="end">'
                 f'−{(stock - slim) / stock * 100:.0f}%</text>')

    p.append(f'<text x="{PAD_X}" y="{H - 22}" font-size="11" fill="{TEXT2}">Sizes in GB, measured on real installs with the strongest settings. '
             f'Bars share one scale.</text>')
    write("size-by-game.svg", p)


stacked_chart()
per_game_chart()
for short, _, stock, slim, _ in GAMES:
    print(f"  {short:<11}{stock:>8.2f} -> {slim:>6.2f}")
print(f"  total {total_stock:.2f} -> {total_slim:.2f}  saved {saved:.2f} ({pct:.1f}%)")
