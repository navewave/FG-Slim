"""Generate the README size charts from the table in docs/STATUS.md, in the look of the app.

  docs/assets/size-comparison.svg  all games together: before and after FG-Slim
  docs/assets/size-by-game.svg     one bar per game: what stays (grey) and what is freed (blue)

Sizes are read straight from docs/STATUS.md ("Orig Size" and "Slimmed Size" columns), so after
updating STATUS.md just run:  python tools/make_size_chart.py

The letters of the app's font are in the pictures. Text with new letters needs
`pip install fonttools brotli`; for new numbers, the letters already there are reused.
"""
import base64
import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "rust" / "gui" / "assets" / "fonts"

# STATUS.md name -> short name for the first chart. Others are shown in full.
SHORT = {
    "Street Fighter 6": "SF6",
    "Street Fighter V": "SFV",
    "The King of Fighters XV": "KOF XV",
    "Fatal Fury: City of the Wolves": "CotW",
    "Samurai Shodown": "SamSho",
    "Guilty Gear -Strive-": "GGST",
    "BlazBlue: Cross Tag Battle": "BBTag",
    "Granblue Fantasy Versus: Rising": "GBVSR",
    "Persona 4 Arena Ultimax": "P4AU",
    "Melty Blood: Type Lumina": "MBTL",
    "SoulCalibur VI": "SC6",
    "BlazBlue Centralfiction": "BBCF",
    "Under Night In-Birth II Sys:Celes": "UNI2",
    "Ultra Street Fighter IV": "USF4",
}

# The app's colours, from rust/gui/src/theme.rs.
GROUND, LINE = "#1e2023", "#383c41"
TEXT, SOFT, DIM = "#f1f2f3", "#b3b8bf", "#858b93"
STAYS, BLUE, FREED = "#b9bfc6", "#2f77b8", "#a2cff5"
W, PAD = 960, 48


def load_games():
    """(name, before, after) in GB for every game, biggest first."""
    games = []
    for line in (ROOT / "docs" / "STATUS.md").read_text(encoding="utf-8").split("\n## ")[0].splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 7:
            continue
        sizes = [re.search(r"(\d+(?:\.\d+)?)\s*GB", c) for c in cells[4:6]]
        if all(sizes):
            games.append((cells[1], *(float(s[1]) for s in sizes)))
    return sorted(games, key=lambda g: -g[1])


GAMES = load_games()
BEFORE = sum(g[1] for g in GAMES)
AFTER = sum(g[2] for g in GAMES)
SAVED = BEFORE - AFTER


def gb(size):
    return f"{size:.0f}" if size >= 100 else f"{size:.1f}"


def text(x, y, size, fill, words, weight=400, anchor="start"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{words}</text>')


def box(x, y, w, h, fill, title=""):
    inner = f"<title>{title}</title>" if title else ""
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 1):.1f}" height="{h}" rx="2" fill="{fill}">{inner}</rect>'


def letters_in(body):
    return set("".join(re.findall(r">([^<]*)<", body)))


def font_css(body, old):
    """Pictures on GitHub can't load fonts, so the letters that are used go in the file."""
    had = re.search(r"<style>(.*?)</style>(.*)", old, re.S)
    weights = set(re.findall(r'font-weight="(\d+)"', body))
    if had and letters_in(body) <= letters_in(had[2]) and weights <= set(re.findall(r"font-weight:(\d+)", had[1])):
        return had[1]

    from fontTools import subset
    from fontTools.ttLib import TTFont

    letters = "".join(letters_in(body))
    css = ""
    for weight, name in ((400, "Regular"), (600, "Semibold"), (700, "Bold")):
        if f'font-weight="{weight}"' not in body:
            continue
        font = TTFont(FONTS / f"SourceSans3-{name}.otf")
        cut = subset.Subsetter(subset.Options(layout_features=["kern"]))
        cut.populate(text=letters)
        cut.subset(font)
        font.flavor = "woff2"
        out = io.BytesIO()
        font.save(out)
        data = base64.b64encode(out.getvalue()).decode()
        css += (f"@font-face{{font-family:FGSlim;font-weight:{weight};"
                f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")
    return css


def write(name, height, title, parts):
    body = "\n".join(parts)
    out = ROOT / "docs" / "assets" / name
    old = out.read_text(encoding="utf-8") if out.is_file() else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height}" viewBox="0 0 {W} {height}" '
           f'font-family="FGSlim, \'Segoe UI\', sans-serif">\n<title>{title}</title>\n'
           f"<style>{font_css(body, old)}</style>\n"
           f'<rect width="{W}" height="{height}" rx="8" fill="{GROUND}"/>\n{body}\n</svg>\n')
    out.write_text(svg, encoding="utf-8", newline="\n")
    print(f"{out} ({len(svg) // 1024} KB)")


def legend(y, *labels):
    parts, x = [], W - PAD
    for color, words in reversed(labels):
        x -= len(words) * 6.6
        parts.append(text(x, y, 14, SOFT, words))
        parts.append(box(x - 20, y - 11, 12, 12, color))
        x -= 44
    return parts


def total_chart():
    bar_w, bar_h, top, bottom, height = W - PAD * 2, 34, 196, 300, 382
    scale = bar_w / BEFORE
    p = [
        text(PAD, 54, 17, SOFT, f"All {len(GAMES)} games together"),
        text(PAD, 108, 48, SOFT, f"{BEFORE:.0f} GB"),
        text(PAD + 162, 108, 40, DIM, "→"),
        text(PAD + 214, 108, 48, TEXT, f"{AFTER:.0f} GB", 700),
        text(W - PAD, 108, 30, FREED, f"{SAVED:.0f} GB freed", 700, "end"),
        text(W - PAD, 54, 17, SOFT, f"{SAVED / BEFORE * 100:.0f}% smaller", 400, "end"),
        f'<line x1="{PAD}" y1="136" x2="{W - PAD}" y2="136" stroke="{LINE}"/>',
    ]

    def name_in(i, x, y, w, color):
        """The game's name inside its part of the "Before" bar, where it fits. The other chart has them all."""
        name = SHORT.get(GAMES[i][0], GAMES[i][0])
        if w > len(name) * 7.5 + 8:
            p.append(text(x + w / 2, y + 22, 13, color, name, 600, "middle"))

    at = to = PAD
    for i, (name, before, after) in enumerate(GAMES):
        a, b = before * scale - 2, max(after * scale - 2, 1)
        y0, y1 = top + bar_h, bottom
        mid = (y0 + y1) / 2
        p.append(f'<path d="M{at:.1f},{y0} C{at:.1f},{mid} {to:.1f},{mid} {to:.1f},{y1} H{to + b:.1f} '
                 f'C{to + b:.1f},{mid} {at + a:.1f},{mid} {at + a:.1f},{y0} Z" fill="{STAYS}" fill-opacity=".1"/>')
        p.append(box(at, top, a, bar_h, DIM, f"{name}: {before:.2f} GB before"))
        p.append(box(to, bottom, b, bar_h, STAYS, f"{name}: {after:.2f} GB after"))
        name_in(i, at, top, a, GROUND)
        at, to = at + before * scale, to + after * scale
    p.append(box(to, bottom, PAD + bar_w - to, bar_h, BLUE, f"{SAVED:.0f} GB freed"))
    p.append(text((to + PAD + bar_w) / 2, bottom + 23, 17, TEXT, f"{SAVED:.0f} GB freed", 600, "middle"))
    p.append(text(PAD, top - 12, 14, SOFT, "Before"))
    p.append(text(PAD, bottom + bar_h + 22, 14, SOFT, "After"))
    write("size-comparison.svg", height, f"All {len(GAMES)} games: {BEFORE:.0f} GB before, {AFTER:.0f} GB after FG-Slim", p)


def game_chart():
    top, row, bar_x, bar_w = 112, 36, PAD + 236, 440
    height = top + row * len(GAMES) + 42
    scale = bar_w / GAMES[0][1]
    p = [text(PAD, 62, 26, TEXT, "Game by game", 700)]
    p += legend(60, (STAYS, "Stays"), (BLUE, "Freed"))
    for i, (name, before, after) in enumerate(GAMES):
        y = top + i * row
        base = y + 6
        p.append(f'<line x1="{PAD}" y1="{y - 18}" x2="{W - PAD}" y2="{y - 18}" stroke="{LINE}"/>')
        p.append(text(PAD, base, 16, TEXT, name.replace(" Sys:Celes", ""), 600))
        p.append(box(bar_x, y - 6, after * scale - 1, 12, STAYS, f"{name}: {after:.2f} GB after"))
        p.append(box(bar_x + after * scale + 1, y - 6, (before - after) * scale - 1, 12, BLUE,
                     f"{name}: {before - after:.2f} GB freed"))
        p.append(f'<text x="{W - PAD - 64}" y="{base}" font-size="16" font-weight="400" fill="{SOFT}" text-anchor="end">'
                 f'{gb(before)} → <tspan font-weight="700" fill="{TEXT}">{gb(after)} GB</tspan></text>')
        p.append(text(W - PAD, base, 16, FREED, f"−{(before - after) / before * 100:.0f}%", 600, "end"))
    p.append(text(PAD, height - 16, 13, DIM, "Measured on real installs. All bars share one scale."))
    write("size-by-game.svg", height, "Size of each game before and after FG-Slim", p)


total_chart()
game_chart()
for game, was, now in GAMES:
    print(f"  {game:<34}{was:>8.2f} -> {now:>6.2f}")
print(f"  total {BEFORE:.2f} -> {AFTER:.2f}  saved {SAVED:.2f} ({SAVED / BEFORE * 100:.1f}%)")
