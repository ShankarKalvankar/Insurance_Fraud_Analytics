"""Draw the blurred "office at dusk" picture used behind the page headers and on the sign-in page.

It is our own picture, not a stock photo. It is made of simple shapes: a window with a city skyline, a laptop showing
a dashboard, a desk lamp, a mug and a plant. They are blurred like an out-of-focus photo, with the city lights drawn
as bokeh. The output is the same on every run (fixed seed).

Run from the project root (uses numpy, scipy and PyMuPDF from the backend venv):
    .venv/bin/python frontend/scripts/make_hero_image.py
Writes frontend/src/assets/hero-office.jpg
"""

from pathlib import Path

import numpy as np
import pymupdf
from scipy import ndimage

W, H = 1600, 900  # final size
LW, LH = W // 2, H // 2  # the blurred scene is drawn at half size, then scaled up (blur hides the difference)
OUT = Path(__file__).resolve().parents[1] / "src" / "assets" / "hero-office.jpg"
rng = np.random.default_rng(7)


def lin(hex_color: str) -> np.ndarray:
    """sRGB hex -> linear-light RGB, so light adds up the way it does in a camera."""
    c = np.array([int(hex_color[i : i + 2], 16) for i in (1, 3, 5)], float) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_srgb(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


YY, XX = np.mgrid[0:LH, 0:LW].astype(float)
X, Y = XX / LW, YY / LH  # 0..1 across and down


def blur3(img: np.ndarray, s: float) -> np.ndarray:
    return np.stack([ndimage.gaussian_filter(img[..., k], s) for k in range(3)], -1)


def poly(pts) -> np.ndarray:
    """Filled polygon from normalised corner points (even-odd rule)."""
    inside = np.zeros((LH, LW), bool)
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        inside ^= ((y1 > Y) != (y2 > Y)) & (X < (x2 - x1) * (Y - y1) / (y2 - y1 + 1e-12) + x1)
    return inside.astype(float)


def rect(x0, y0, x1, y1) -> np.ndarray:
    return ((X >= x0) & (X < x1) & (Y >= y0) & (Y < y1)).astype(float)


def ellipse(cx, cy, a, b, angle=0.0) -> np.ndarray:
    """Ellipse in pixel-true proportions: a, b are fractions of the width."""
    dx, dy = (X - cx) * LW, (Y - cy) * LH
    c, s = np.cos(angle), np.sin(angle)
    u, v = (dx * c + dy * s) / (a * LW), (-dx * s + dy * c) / (b * LW)
    return (u * u + v * v <= 1).astype(float)


def vgrad(stops) -> np.ndarray:
    ys, cols = [s[0] for s in stops], np.array([lin(s[1]) for s in stops])
    col = np.stack([np.interp(Y[:, 0], ys, cols[:, k]) for k in range(3)], -1)
    return np.repeat(col[:, None, :], LW, 1)


def hgrad(stops) -> np.ndarray:
    xs, cols = [s[0] for s in stops], np.array([lin(s[1]) for s in stops])
    row = np.stack([np.interp(X[0], xs, cols[:, k]) for k in range(3)], -1)
    return np.repeat(row[None, :, :], LH, 0)


def glow(cx, cy, radius, color, strength) -> np.ndarray:
    """A soft light source (radius as a fraction of the width)."""
    d2 = ((X - cx) * LW) ** 2 + ((Y - cy) * LH) ** 2
    return np.exp(-d2 / (2 * (radius * LW) ** 2))[..., None] * lin(color) * strength


class Layer:
    """Premultiplied colour + coverage, so a layer can be blurred on its own (depth of field)."""

    def __init__(self) -> None:
        self.c, self.a = np.zeros((LH, LW, 3)), np.zeros((LH, LW))

    def add(self, mask, color) -> None:
        m = np.clip(mask, 0, 1)
        col = color if np.ndim(color) == 3 else np.broadcast_to(color, (LH, LW, 3))
        self.c = self.c * (1 - m[..., None]) + col * m[..., None]
        self.a = self.a * (1 - m) + m

    def onto(self, base, s) -> np.ndarray:
        c, a = blur3(self.c, s), ndimage.gaussian_filter(self.a, s)
        self.blurred_cover = a  # what this layer hides of the layers behind it (used for the bokeh)
        return base * (1 - a[..., None]) + c


# --- far: the room wall, the window at dusk and the skyline (most blurred after the foreground) ---
img = vgrad([(0, "#15233f"), (0.5, "#1a2a49"), (1, "#10182b")]) * (0.7 + 0.3 * X)[..., None]
far = Layer()
far.add(rect(0, 0.02, 0.5, 0.05) * (X > 0.06) * (X < 0.3), lin("#f2e3c6") * 0.55)  # ceiling light strips
far.add(rect(0, 0.07, 0.5, 0.085) * (X > 0.33) * (X < 0.47), lin("#e9dcc3") * 0.45)
window = rect(0.52, 0.0, 1.01, 0.66)
far.add(
    window, vgrad([(0, "#1d355d"), (0.3, "#2c4874"), (0.46, "#4e5a84"), (0.55, "#93748a"), (0.62, "#cf977c")])
)
x0 = 0.52
while x0 < 1.0:  # the skyline
    w, h = rng.uniform(0.018, 0.055), rng.uniform(0.04, 0.2) * (1.5 if rng.random() < 0.15 else 1)
    far.add(
        rect(x0, 0.62 - h, x0 + w, 0.66) * window, lin(["#111a2e", "#16203a", "#0e1628"][rng.integers(3)])
    )
    x0 += w * rng.uniform(0.75, 1.05)
for fx, fw in ((0.515, 0.013), (0.7, 0.01), (0.88, 0.01)):  # window frame and mullions
    far.add(rect(fx, 0, fx + fw, 0.67), lin("#0a1120"))
far.add(rect(0.51, 0.655, 1.01, 0.675), lin("#0a1120"))  # sill
img = far.onto(img, 9)

# --- middle: desk, laptop with a dashboard on screen, mug, papers ---
mid = Layer()
mid.add(
    poly([(0, 0.705), (1.01, 0.665), (1.01, 1.01), (0, 1.01)]),
    vgrad([(0.66, "#4b3629"), (0.85, "#2b1f19"), (1, "#171110")]),
)
mid.add(poly([(0, 0.7), (1.01, 0.66), (1.01, 0.672), (0, 0.713)]), lin("#6e4f3b"))  # desk edge catching light
lid = [(0.1, 0.24), (0.41, 0.21), (0.42, 0.63), (0.09, 0.66)]
screen = [(0.112, 0.255), (0.398, 0.226), (0.407, 0.612), (0.102, 0.64)]
mid.add(poly(lid), lin("#0c0f16"))
scr = poly(screen)
mid.add(scr, hgrad([(0.1, "#163a8c"), (0.4, "#2a7bd3")]))
mid.add(scr * rect(0.1, 0.25, 0.41, 0.28), lin("#c4dcff") * 0.7)  # app bar
mid.add(scr * rect(0.1, 0.25, 0.155, 0.66), lin("#0f295c"))  # side navigation
for i in range(3):  # three stat tiles
    mid.add(scr * rect(0.17 + i * 0.075, 0.3, 0.233 + i * 0.075, 0.355), lin("#d8e8ff") * 0.6)
for i, hgt in enumerate((0.1, 0.16, 0.12, 0.2, 0.14, 0.23, 0.18)):  # bar chart
    mid.add(scr * rect(0.175 + i * 0.03, 0.59 - hgt, 0.193 + i * 0.03, 0.59), lin("#6fb6f2") * 0.8)
mid.add(poly([(0.07, 0.665), (0.43, 0.632), (0.5, 0.745), (0.02, 0.795)]), lin("#1b1e26"))  # keyboard deck
mid.add(poly([(0.02, 0.785), (0.5, 0.735), (0.5, 0.745), (0.02, 0.795)]), lin("#454b58"))  # its front edge
mid.add(ellipse(0.575, 0.665, 0.028, 0.008), lin("#a8a196"))  # mug rim
mid.add(
    rect(0.547, 0.665, 0.603, 0.755), hgrad([(0.547, "#c9c2b7"), (0.603, "#5f5b57")])
)  # mug body, lit from the left
mid.add(poly([(0.62, 0.8), (0.8, 0.775), (0.83, 0.9), (0.64, 0.93)]), lin("#8f877b") * 0.75)  # papers
img = mid.onto(img, 8.5)

# --- near: a plant in the right corner, the most out of focus ---
near = Layer()
near.add(rect(0.85, 0.8, 0.98, 1.01), lin("#1c1815"))
for k in range(16):
    ang = rng.uniform(-2.5, -0.6)
    length = rng.uniform(0.05, 0.11)
    cx, cy = 0.915 + np.cos(ang) * length * 0.8, 0.79 + np.sin(ang) * length * 1.5
    near.add(
        ellipse(cx, cy, length * 0.55, length * 0.17, ang), lin(["#10251a", "#173322", "#21432d"][k % 3])
    )
img = near.onto(img, 14)
cover = (1 - mid.blurred_cover) * (1 - near.blurred_cover)  # where the far lights can still be seen

# --- light: screen glow, desk lamp, light pools ---
img += ndimage.gaussian_filter(scr, 28)[..., None] * lin("#3d8bff") * 0.55
img += glow(0.47, 0.42, 0.06, "#ffb766", 0.75) + glow(0.47, 0.42, 0.16, "#ff9d4d", 0.16)
img += glow(0.5, 0.78, 0.12, "#ffb15c", 0.12)

# --- up to full size, then city lights and ceiling lamps as bokeh ---
img = np.stack([ndimage.zoom(img[..., k], 2, order=1) for k in range(3)], -1)[:H, :W]
yy, xx = np.mgrid[0:H, 0:W].astype(float)
bokeh = np.zeros_like(img)
palette = [("#ffc87a", 0.42), ("#fff1d6", 0.25), ("#8fd0ff", 0.2), ("#ff8a7a", 0.06), ("#7ef0e0", 0.07)]
cols, weights = [lin(c) for c, _ in palette], np.array([w for _, w in palette])


def disc(cx, cy, r, color, strength) -> None:
    x0, x1, y0, y1 = (
        int(max(cx - r - 3, 0)),
        int(min(cx + r + 4, W)),
        int(max(cy - r - 3, 0)),
        int(min(cy + r + 4, H)),
    )
    if x0 >= x1 or y0 >= y1:
        return
    d = np.hypot(xx[y0:y1, x0:x1] - cx, yy[y0:y1, x0:x1] - cy)
    core = np.clip((r - d) / 1.6 + 0.5, 0, 1)
    rim = 1 + 0.45 * np.clip(1 - (r - d) / 2.8, 0, 1) * core  # real bokeh is brighter at the edge
    bokeh[y0:y1, x0:x1] += (core * rim)[..., None] * color * strength


for _ in range(115):
    in_city = rng.random() < 0.93
    cx = rng.uniform(0.535, 1.0) * W
    cy = (rng.normal(0.56, 0.05) if in_city else rng.uniform(0.1, 0.42)) * H
    r = 7 + 24 * rng.beta(1.6, 3.4)
    disc(cx, cy, r, cols[rng.choice(len(cols), p=weights / weights.sum())], 0.05 + 0.42 * rng.beta(1.3, 3.0))
for _ in range(3):
    disc(
        rng.uniform(0.04, 0.46) * W,
        rng.uniform(0.0, 0.12) * H,
        rng.uniform(30, 55),
        lin("#fff0d8"),
        rng.uniform(0.02, 0.035),
    )
seen = ndimage.zoom(cover, 2, order=1)[:H, :W, None]
img += blur3(bokeh, 1.1) * seen
img += blur3(np.clip(img - 0.42, 0, None), 22) * 0.7  # bloom around the brightest lights

# --- grade like a photo: soft highlights, cool shadows, warm highlights, vignette, fine grain ---
img = 1 - np.exp(-img * 1.55)
s = to_srgb(img)
lum = (s @ np.array([0.2126, 0.7152, 0.0722]))[..., None]
s = s + (1 - lum) ** 2 * np.array([-0.012, 0.006, 0.03]) + lum**2 * np.array([0.03, 0.012, -0.02])
r2 = ((xx / W - 0.5) / 0.5) ** 2 * 0.8 + ((yy / H - 0.5) / 0.5) ** 2
s = s * (1 - 0.32 * np.clip(np.sqrt(r2) - 0.35, 0, None) ** 1.4)[..., None]
s = s + rng.normal(0, 1.6 / 255, (H, W, 1))
data = np.clip(np.round(s * 255), 0, 255).astype(np.uint8)

OUT.parent.mkdir(parents=True, exist_ok=True)
pymupdf.Pixmap(pymupdf.csRGB, W, H, data.tobytes(), 0).save(str(OUT), jpg_quality=80)
print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {W}x{H})")
