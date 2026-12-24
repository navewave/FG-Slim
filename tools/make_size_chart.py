"""Generate assets/size-comparison.svg for the README (sizes from STATUS.md).

Top bar: every supported game at its stock install size.
Bottom bar: the same games after FG-Slim's most aggressive settings,
drawn on the same GB scale so the shrink is visible at a glance.
"""
from pathlib import Path

# (short label, full name, stock GB, most aggressive GB) -- from STATUS.md
GAMES = [
    ("Tekken 8", "Tekken 8", 141.04, 97.45),
    ("SF6", "Street Fighter 6", 98.30, 54.10),
    ("Tekken 7", "Tekken 7", 86.94, 53.20),
    ("KOF XV", "The King of Fighters XV", 49.57, 11.50),
    ("Fatal Fury", "Fatal Fury: City of the Wolves", 43.74, 27.64),
    ("SamSho", "Samurai Shodown", 42.69, 21.88),           # Agg
    ("GGST", "Guilty Gear -Strive-", 32.09, 9.89),
    ("BBTag", "BlazBlue: Cross Tag Battle", 25.98, 15.90),  # + optional voice packs
    ("GBVSR", "Granblue Fantasy Versus: Rising", 23.53, 9.60),
    ("P4AU", "Persona 4 Arena Ultimax", 23.05, 8.12),       # + optional battle voices
    ("MBTL", "Melty Blood: Type Lumina", 22.17, 5.06),
    ("SC6", "SoulCalibur VI", 19.98, 11.79),                # Agg
    ("BBCF", "BlazBlue Centralfiction", 17.61, 4.96),
    ("UNI2", "Under Night In-Birth II", 16.47, 2.50),
    ("USF4", "Ultra Street Fighter IV", 16.40, 7.87),       # + optional voices
]

W, H = 960, 500
PAD_X = 48
BAR_X = PAD_X
BAR_W = W - PAD_X * 2 - 120     # room on the right for the totals
BAR_H = 28
GAP = 2
TOP_Y, BOT_Y = 250, 350         # bar tops
ROW_GAP = 18                    # vertical distance between the two label rows

BG = "#0f1115"
TEXT = "#efefef"
TEXT2 = "#9c9c9c"
LEADER = "#5b6270"
ACCENT = "#5aa6f5"
# One color per game, in bar order; neighbours are picked to contrast.
COLORS = [
    "#338ced",  # Tekken 8      blue
    "#e76624",  # SF6           orange
    "#00a888",  # Tekken 7      aqua
    "#d28e05",  # KOF XV        amber
    "#e24d8b",  # Fatal Fury    magenta
    "#0aac23",  # SamSho        green
    "#9887ef",  # GGST          violet
    "#eb6263",  # BBTag         red
    "#5ec8f2",  # GBVSR         sky
    "#e8c547",  # P4AU          gold
    "#b25fd6",  # MBTL          purple
    "#7fbf4d",  # SC6           lime
    "#f29a6b",  # BBCF          peach
    "#5b74e0",  # UNI2          indigo
    "#2fd6c0",  # USF4          teal
]
STOCK_OPACITY = 0.55   # "before" bar is faded, "after" bar is full strength
FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"

total_stock = sum(g[2] for g in GAMES)
total_slim = sum(g[3] for g in GAMES)
saved = total_stock - total_slim
pct = saved / total_stock * 100
scale = BAR_W / total_stock
N = len(GAMES)


def fmt(gb):
    return f"{gb:.0f}" if gb >= 10 else f"{gb:.1f}"


def bar(values, opacity, y):
    """Draw one stacked bar; return (svg parts, block centres)."""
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
    """Labels spread evenly across the bar width in two staggered rows,
    each joined to its block by a leader line. direction -1 = above, +1 = below."""
    out = []
    slot_w = BAR_W / N
    for i, (cx, v) in enumerate(zip(centres, values)):
        sx = BAR_X + slot_w * (i + 0.5)
        far = i % 2
        text_base = edge_y + direction * (30 + far * ROW_GAP)       # baseline offset
        knee = edge_y + direction * 8
        line_end = text_base - (direction * 0 if direction > 0 else 0)
        line_end = (text_base - 12) if direction > 0 else (text_base + 4)
        out.append(f'<polyline points="{cx:.1f},{edge_y + direction * 2} {cx:.1f},{knee} {sx:.1f},{line_end}" '
                   f'fill="none" stroke="{COLORS[i]}" stroke-opacity="0.8" stroke-width="1.2"/>')
        out.append(f'<text x="{sx:.1f}" y="{text_base}" font-size="11.5" text-anchor="middle" fill="{TEXT}">'
                   f'{GAMES[i][0]} <tspan fill="{value_fill}" font-weight="600">{fmt(v)}</tspan></text>')
    return out


stock_vals = [g[2] for g in GAMES]
slim_vals = [g[3] for g in GAMES]
top, top_c = bar(stock_vals, STOCK_OPACITY, TOP_Y)
bot, bot_c = bar(slim_vals, 1, BOT_Y)

parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">',
         f'<title>FG-Slim: {N} fighting games, {total_stock:.0f} GB stock vs {total_slim:.0f} GB slimmed</title>',
         f'<rect width="{W}" height="{H}" rx="16" fill="{BG}"/>']

# Headline
parts.append(f'<text x="{PAD_X}" y="62" font-size="15" fill="{TEXT2}" letter-spacing="0.5">ALL {N} SUPPORTED GAMES, INSTALLED</text>')
parts.append(f'<text x="{PAD_X}" y="118" font-size="52" font-weight="700" fill="{TEXT}">{total_stock:.0f} GB '
             f'<tspan fill="{TEXT2}" font-weight="400">→</tspan> <tspan fill="{ACCENT}">{total_slim:.0f} GB</tspan></text>')
parts.append(f'<text x="{PAD_X}" y="150" font-size="17" fill="{TEXT2}">'
             f'<tspan fill="{TEXT}" font-weight="600">{saved:.0f} GB freed ({pct:.0f}% smaller)</tspan>'
             f' · training mode and online play still work</text>')

# Ribbons linking each game's stock block to its slimmed block
x_top = x_bot = BAR_X
for i, (st, sl) in enumerate(zip(stock_vals, slim_vals)):
    tx0, tx1 = x_top, x_top + st * scale - GAP
    bx0, bx1 = x_bot, x_bot + sl * scale - GAP
    y0, y1 = TOP_Y + BAR_H + 3, BOT_Y - 3
    my = (y0 + y1) / 2
    parts.append(f'<path d="M{tx0:.1f},{y0} C{tx0:.1f},{my} {bx0:.1f},{my} {bx0:.1f},{y1} '
                 f'L{bx1:.1f},{y1} C{bx1:.1f},{my} {tx1:.1f},{my} {tx1:.1f},{y0} Z" fill="{COLORS[i]}" fill-opacity="0.16"/>')
    x_top += st * scale
    x_bot += sl * scale

parts += top + bot
parts += fanned_labels(top_c, stock_vals, TOP_Y, -1, TEXT2)
parts += fanned_labels(bot_c, slim_vals, BOT_Y + BAR_H, +1, ACCENT)

# Totals and captions at the bar ends
end_top = BAR_X + total_stock * scale
end_bot = BAR_X + total_slim * scale
parts.append(f'<text x="{end_top + 12:.1f}" y="{TOP_Y + 13}" font-size="16" font-weight="700" fill="{TEXT}">{total_stock:.0f} GB</text>')
parts.append(f'<text x="{end_top + 12:.1f}" y="{TOP_Y + 28}" font-size="11.5" fill="{TEXT2}">stock install</text>')
parts.append(f'<text x="{end_bot + 12:.1f}" y="{BOT_Y + 13}" font-size="16" font-weight="700" fill="{ACCENT}">{total_slim:.0f} GB</text>')
parts.append(f'<text x="{end_bot + 12:.1f}" y="{BOT_Y + 28}" font-size="11.5" fill="{TEXT2}">FG-Slim, most aggressive</text>')
parts.append(f'<line x1="{end_top:.1f}" y1="{BOT_Y - 4}" x2="{end_top:.1f}" y2="{BOT_Y + BAR_H + 4}" stroke="{TEXT2}" stroke-width="1.5" stroke-dasharray="3 3"/>')
parts.append(f'<text x="{end_top - 8:.1f}" y="{BOT_Y + 19}" font-size="14" font-weight="600" fill="{TEXT2}" text-anchor="end">{saved:.0f} GB freed</text>')

parts.append(f'<text x="{PAD_X}" y="{H - 24}" font-size="11" fill="{TEXT2}">Sizes in GB, measured on real installs. Most aggressive = every optional cut enabled.</text>')
parts.append("</svg>")

out = Path(__file__).resolve().parent.parent / "assets" / "size-comparison.svg"
out.parent.mkdir(exist_ok=True)
out.write_text("\n".join(parts), encoding="utf-8")
print(f"{out}  stock={total_stock:.2f} slim={total_slim:.2f} saved={saved:.2f} ({pct:.1f}%)")
