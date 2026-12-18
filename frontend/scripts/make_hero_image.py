"""Draw the abstract background behind the page headers and the sign-in page.

Deep navy with soft blue, indigo and teal light, a ribbon of thin flowing lines and, on the right, a sparse network
of linked points (linked claims, doctors and hospitals are what a fraud ring looks like). It is our own drawing, not
a stock picture, and the output is the same on every run (fixed seed).

Run from the project root (uses numpy, scipy and PyMuPDF from the backend venv):
    .venv/bin/python frontend/scripts/make_hero_image.py
Writes frontend/src/assets/hero-bg.jpg
"""

from pathlib import Path

import numpy as np
import pymupdf
from scipy import ndimage

W, H = 1920, 1080
OUT = Path(__file__).resolve().parents[1] / "src" / "assets" / "hero-bg.jpg"
rng = np.random.default_rng(11)


def lin(hex_color: str) -> np.ndarray:
    """sRGB hex -> linear-light RGB, so overlapping light adds up naturally."""
    c = np.array([int(hex_color[i : i + 2], 16) for i in (1, 3, 5)], np.float32) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def smoothstep(a: float, b: float, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def blur3(img: np.ndarray, s: float) -> np.ndarray:
    return np.stack([ndimage.gaussian_filter(img[..., k], s) for k in range(3)], -1)


yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
X, Y = xx / W, yy / H
xs = np.arange(W, dtype=np.float32) / W  # one row of x positions


def glow(cx, cy, rx, ry, color, strength):
    """Soft elliptical light; centre and radii as fractions of the width and height."""
    g = np.exp(-(((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2) / 2)
    return g[..., None] * (lin(color) * strength)


# --- base: deep navy, lit softly from the top left (blue), the right (teal) and below (indigo) ---
top, bottom = lin("#0a142e"), lin("#060c1c")
img = top + (bottom - top) * Y[..., None]
img += glow(0.1, 0.0, 0.32, 0.5, "#1e40af", 0.3)
img += glow(0.95, 0.42, 0.25, 0.5, "#0e7490", 0.28)
img += glow(0.5, 1.1, 0.42, 0.32, "#3730a3", 0.26)
img += glow(0.66, 0.12, 0.16, 0.22, "#1d4ed8", 0.12)

# --- a ribbon of thin lines flowing from the lower left to the upper right ---
ribbon = np.zeros((H, W, 3), np.float32)
center = 0.8 - 0.47 * smoothstep(0.02, 0.98, xs) + 0.045 * np.sin(2 * np.pi * (1.15 * xs + 0.12))
spread = 0.012 + 0.12 * np.sin(np.pi * xs) ** 1.5
tint = lin("#60a5fa")[None, :] * (1 - xs[:, None]) + lin("#22d3ee")[None, :] * xs[:, None]  # blue -> cyan
fade = smoothstep(0.0, 0.18, xs) * (1 - 0.4 * smoothstep(0.85, 1.0, xs))
N = 28
for i in range(N):
    u = i / (N - 1) - 0.5
    yc = (center + spread * 2 * u + 0.007 * np.sin(2 * np.pi * 2.2 * xs + rng.uniform(0, 2 * np.pi))) * H
    slope = np.gradient(yc)
    d = np.abs(yy - yc[None, :]) / np.sqrt(1 + slope[None, :] ** 2)
    cover = np.clip(1.05 - d, 0, 1)  # a line about 1 px wide, anti-aliased
    strength = (0.09 + 0.3 * (1 - abs(u) * 1.7) ** 2) * fade
    ribbon += cover[..., None] * (tint * strength[:, None])[None, :, :]
img += ribbon + blur3(ribbon, 5) * 1.6

# --- on the right, a sparse network of linked points, fading out towards the text on the left ---
net = np.zeros((H, W, 3), np.float32)


def stamp(x0, x1, y0, y1, cover, color, strength) -> None:
    x0, x1, y0, y1 = max(int(x0), 0), min(int(x1), W), max(int(y0), 0), min(int(y1), H)
    if x0 < x1 and y0 < y1:
        c = cover(xx[y0:y1, x0:x1], yy[y0:y1, x0:x1]) * smoothstep(0.56, 0.74, xx[y0:y1, x0:x1] / W)
        net[y0:y1, x0:x1] += c[..., None] * color * strength


def segment(a, b, color, strength) -> None:
    ab = b - a

    def cover(px, py):
        t = np.clip(((px - a[0]) * ab[0] + (py - a[1]) * ab[1]) / (ab @ ab), 0, 1)
        return np.clip(1.0 - np.hypot(px - a[0] - t * ab[0], py - a[1] - t * ab[1]), 0, 1)

    stamp(
        min(a[0], b[0]) - 3,
        max(a[0], b[0]) + 4,
        min(a[1], b[1]) - 3,
        max(a[1], b[1]) + 4,
        cover,
        color,
        strength,
    )


def dot(c, r, color, strength) -> None:
    stamp(
        c[0] - r - 2,
        c[0] + r + 3,
        c[1] - r - 2,
        c[1] + r + 3,
        lambda px, py: np.clip(r + 0.5 - np.hypot(px - c[0], py - c[1]), 0, 1),
        color,
        strength,
    )


pts: list[np.ndarray] = []
for _ in range(6000):
    if len(pts) >= 70:
        break
    p = np.array([rng.uniform(0.54, 0.995) * W, rng.uniform(0.06, 0.94) * H], np.float32)
    if all(np.hypot(*(p - q)) > 62 for q in pts):
        pts.append(p)
P = np.array(pts)
edges = set()
for i, p in enumerate(P):
    dist = np.hypot(*(P - p).T)
    for j in np.argsort(dist)[1:3]:  # the two nearest neighbours
        if dist[j] < 200:
            edges.add((min(i, int(j)), max(i, int(j))))
for i, j in sorted(edges):
    segment(P[i], P[j], lin("#7dd3fc"), 0.16)
hubs = set(rng.choice(len(P), 9, replace=False).tolist())
for k, p in enumerate(P):
    if k in hubs:
        dot(p, 3.2, lin("#e0f2fe"), 0.95)
    else:
        dot(p, rng.uniform(1.3, 2.2), lin("#e0f2fe"), rng.uniform(0.35, 0.7))
img += net + blur3(net, 7) * 2.2

# --- finish: darker corners, then a little noise so the smooth gradients do not band ---
img *= (1 - 0.25 * smoothstep(0.55, 1.15, np.hypot((X - 0.5) * 1.15, Y - 0.5)))[..., None]
s = to_srgb(img) + rng.normal(0, 1.1 / 255, (H, W, 1))
data = np.clip(np.round(s * 255), 0, 255).astype(np.uint8)

OUT.parent.mkdir(parents=True, exist_ok=True)
pymupdf.Pixmap(pymupdf.csRGB, W, H, data.tobytes(), 0).save(str(OUT), jpg_quality=86)
print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {W}x{H}), {len(P)} points, {len(edges)} links")
