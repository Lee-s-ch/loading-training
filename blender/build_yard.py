"""Bake the six-metre concrete tile and a 128-metre site wear mask for preview2."""
from pathlib import Path
import bpy
import numpy as np

tex = Path(__file__).resolve().parents[1] / "preview2" / "tex"
rng = np.random.default_rng(914)

def field(size, frequency):
    knots = rng.normal(size=(frequency, frequency))
    pos = np.arange(size) * frequency / size
    i = pos.astype(int)
    j = (i + 1) % frequency
    t = pos - i
    t *= t * (3 - 2 * t)
    rows = knots[:, i] * (1 - t) + knots[:, j] * t
    return rows[i] * (1 - t[:, None]) + rows[j] * t[:, None]

def save(name, rgb):
    h, w = rgb.shape[:2]
    img = bpy.data.images.new(name, w, h, alpha=False)
    img.colorspace_settings.name = 'Non-Color'
    pixels = np.ones((h, w, 4), np.float32)
    pixels[:, :, :3] = np.clip(rgb, 0, 1)
    img.pixels.foreach_set(pixels.ravel())
    img.filepath_raw = str(tex / (name + ".jpg"))
    img.file_format = 'JPEG'
    img.save()

n = 1024
y, x = np.indices((n, n))
grain = rng.normal(0, .015, (n, n))
luma = .55 + .012 * field(n, 7) + .012 * field(n, 44) + grain
# Narrow recessed sealant with an irregular, abraded concrete lip.
joint = np.minimum(abs(x - 349 + .65 * np.sin(y / 47)), abs(y - 661 + .58 * np.cos(x / 39)))
luma += .027 * np.exp(-((joint - 4) / 2)**2)
luma -= .225 * np.clip(2.5 + grain * 25 - joint, 0, 1)
save("yard_slab", luma[:, :, None] * [1.003, 1, .994])

n = 512
z, x = (np.indices((n, n)) + .5) * (128 / n) - 64
tone = .85 + .050 * field(n, 12) + .022 * field(n, 42)
for k in range(-6, 7):
    # The approaches sweep out of the long north-south aisle into each bay.
    for side in (-1, 1):
        centre = k * 6.6 + side + .015 * np.maximum(x - 7, 0)**2
        tone -= .15 * np.exp(-((z - centre) / .37)**2 - ((x - 7) / 14)**4)
for cx in (15.8, 18):
    tone -= .095 * np.exp(-((x - cx - .22 * np.sin(z / 8)) / .52)**2)
for cx, cz, w, d, tilt in [(8.9, -4, 1.7, .85, .12), (13, 7, 1.3, 1, -.2),
                            (-10, 3, 2.6, 1.1, .1), (19, -14, 1.3, 2.5, -.06)]:
    edge = np.maximum(abs(x-cx + tilt*(z-cz))-w, abs(z-cz)-d)
    tone -= .14 * np.clip(.5-edge*5, 0, 1)
save("yard_variation", tone[:, :, None])

# Oil soaked into rough concrete has a diffuse tide mark and a darker wet core.
n = 256
y, x = (np.indices((n,n))+.5)/n*2-1
edge = .09*field(n, 8) + .034*field(n, 28)
stain = np.zeros((n,n))
for cx,cy,rx,ry in [(-.22,.03,.46,.38),(.22,-.13,.38,.29),(.07,.25,.27,.38),
                     (.57,.33,.06,.05),(-.61,-.32,.07,.095),(.48,-.48,.10,.055),
                     (.76,-.39,.065,.047),(.68,-.62,.034,.041),(-.78,.34,.046,.077),
                     (-.70,.55,.036,.031),(.32,.72,.041,.055)]:
    radius = np.hypot((x-cx)/rx, (y-cy)/ry) + edge
    stain = np.maximum(stain,.38*np.clip((1.14-radius)*4,0,1)
                       + .46*np.clip((.89-radius)*6,0,1))
save("oil_mask", (stain*(1 + .09*field(n,72)))[:, :, None])
