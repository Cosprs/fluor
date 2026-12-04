"""Generate fluor's logo as SVG files in assets/.

The mark is a class tile from the dashboard's class map: a dark rounded square
whose ring blends the six agent colors (the same OKLCH palette as the dashboard)
and glows. SVG has no conic gradient, so the ring is drawn as many short
segments, each colored by its angle around the tile.

  assets/logo.svg            the mark alone
  assets/logo-wordmark.svg   mark + "fluor", dark text (for light backgrounds)
  assets/logo-wordmark-dark.svg  mark + "fluor", light text (for dark backgrounds)
"""
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "assets"

# Dashboard palette, in wheel order: red, amber, green, cyan, blue, magenta.
PALETTE = [(0.68, 0.20, 25), (0.78, 0.16, 75), (0.74, 0.18, 145),
           (0.74, 0.13, 210), (0.64, 0.19, 262), (0.66, 0.21, 320)]


def oklch_to_hex(L, C, h):
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
           -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
           -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_)

    def gamma(x):
        x = min(1.0, max(0.0, x))
        return 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055

    return "#" + "".join(f"{round(gamma(c) * 255):02x}" for c in rgb)


def color_at(t):
    """Blend the palette around the ring; t in [0, 1)."""
    n = len(PALETTE)
    x = (t % 1.0) * n
    i, f = int(x) % n, x - int(x)
    (L1, C1, h1), (L2, C2, h2) = PALETTE[i], PALETTE[(i + 1) % n]
    dh = ((h2 - h1 + 180) % 360) - 180  # shorter way round the hue wheel
    f = f * f * (3 - 2 * f)            # ease, so each agent color holds a little
    return oklch_to_hex(L1 + (L2 - L1) * f, C1 + (C2 - C1) * f, h1 + dh * f)


def rounded_square_points(cx, cy, half, r, steps):
    """Evenly spaced points along a rounded square's outline, clockwise from the top middle."""
    straight = 2 * (half - r)
    arc = math.pi * r / 2
    total = 4 * straight + 4 * arc
    pts = []
    for k in range(steps):
        d = total * k / steps
        # walk: top edge (right half), corner, right edge, corner, bottom, corner, left, corner, top (left half)
        segs = [("line", (cx, cy - half), (cx + half - r, cy - half), straight / 2),
                ("arc", (cx + half - r, cy - half + r), -90, arc),
                ("line", (cx + half, cy - half + r), (cx + half, cy + half - r), straight),
                ("arc", (cx + half - r, cy + half - r), 0, arc),
                ("line", (cx + half - r, cy + half), (cx - half + r, cy + half), straight),
                ("arc", (cx - half + r, cy + half - r), 90, arc),
                ("line", (cx - half, cy + half - r), (cx - half, cy - half + r), straight),
                ("arc", (cx - half + r, cy - half + r), 180, arc),
                ("line", (cx - half + r, cy - half), (cx, cy - half), straight / 2)]
        for kind, a, b, length in segs:
            if d <= length:
                u = d / length if length else 0
                if kind == "line":
                    pts.append((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u))
                else:
                    ang = math.radians(b + 90 * u)
                    pts.append((a[0] + r * math.cos(ang), a[1] + r * math.sin(ang)))
                break
            d -= length
    return pts


def ring(cx, cy, half, r, width, steps=360):
    pts = rounded_square_points(cx, cy, half, r, steps)
    out = []
    for k in range(steps):
        (x1, y1), (x2, y2) = pts[k], pts[(k + 1) % steps]
        out.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{color_at(k / steps)}"/>')
    return f'<g fill="none" stroke-width="{width}" stroke-linecap="round">' + "".join(out) + "</g>"


def mark(x=0, y=0, size=128):
    s = size / 128
    cx = cy = 64
    rg = ring(cx, cy, 44, 18, 7)
    return f'''<g transform="translate({x} {y}) scale({s})">
  <g filter="url(#fluor-glow)" opacity="0.85">{rg}</g>
  <rect x="20" y="20" width="88" height="88" rx="18" fill="#15171d"/>
  {rg}
  <rect x="35" y="46" width="40" height="7" rx="3.5" fill="#f3f1ff"/>
  <rect x="35" y="60.5" width="58" height="7" rx="3.5" fill="#5b6070"/>
  <rect x="35" y="75" width="30" height="7" rx="3.5" fill="#5b6070"/>
</g>'''


DEFS = '''<defs>
  <filter id="fluor-glow" x="-40%" y="-40%" width="180%" height="180%">
    <feGaussianBlur stdDeviation="7"/>
  </filter>
</defs>'''

FONT = "font-family=\"'Space Grotesk', 'Inter', 'Segoe UI', system-ui, sans-serif\" font-weight=\"600\""


def main():
    OUT.mkdir(exist_ok=True)
    (OUT / "logo.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128" role="img" aria-label="fluor">'
        f'<title>fluor</title>{DEFS}{mark()}</svg>\n', encoding="utf-8")
    for name, fg in (("logo-wordmark.svg", "#15171d"), ("logo-wordmark-dark.svg", "#f3f1ff")):
        (OUT / name).write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 330 128" width="330" height="128" role="img" aria-label="fluor">'
            f'<title>fluor</title>{DEFS}{mark()}'
            f'<text x="138" y="84" {FONT} font-size="64" letter-spacing="-1.5" fill="{fg}">fluor</text></svg>\n',
            encoding="utf-8")
    print("wrote", ", ".join(p.name for p in sorted(OUT.glob("logo*.svg"))))


if __name__ == "__main__":
    main()
