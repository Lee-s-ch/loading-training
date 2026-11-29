"""Bake one 24 x 6.6 m strip of floor lighting and wear. Pass the JPEG path after --."""
import os
import sys
import bpy
import numpy as np

w, h = 1024, 320
x = ((np.arange(w) + .5) / w * 24 - 12)[None, :]
z = ((np.arange(h) + .5) / h * 6.6 - 4.95)[:, None]
rng = np.random.default_rng(419)
shade = np.exp(-((x+.4)/7.3)**4)
rgb = np.ones((h,w,3)) - shade[:,:,None] * [.30,.31,.32]

def patch(cx, cz, rx, rz):
    dz = (z-cz+3.3) % 6.6 - 3.3
    return np.exp(-((x-cx)/rx)**2 - (dz/rz)**2)

for cx in (-4.5,-.5,3.5):
    for cz in (-1.6,1.6):
        rgb += patch(cx,cz,1.7,1.25)[:,:,None] * [.07,.06,.045]
wear = np.zeros((h,w))
for side in (-1,1):
    centre = side + .045*np.sin(x*.7) + .0014*x*x
    for rib in (-.09,-.04,.01,.08):
        wear += .29*np.exp(-((z-centre-rib)/.040)**2) * (.76+.19*np.sin(x*.8+rib*7))
for cz in (-1.42,-2.95,-4.85):
    wear += .46*patch(-.45,cz,8.4,.20)*(.82+.18*np.sin(x*5))
    # Wide capillary fringe outside the narrow dark seam and streaks from slots.
    wear += .19*patch(-.5,cz,7.4,.41)*(.65+.35*np.cos(x*1.37+cz))
    wear += .14*patch(-.5,cz+.11,7.1,.18)*np.maximum(0,np.sin(x*13.7+cz))**4
for cx,cz in [(-6.6,-3.3),(5.6,-3.3),(-.7,-3.15),(1.3,-3.15),(.2,-3.55),(6.2,-3.15)]:
    wear += .69*patch(cx,cz,.66,.47)
for _ in range(110):
    cx = rng.uniform(-7.5,7.5)
    cz = rng.choice([-1.48,-2.95,.1])+rng.normal(0,.13)
    wear += rng.uniform(.04,.18)*patch(cx,cz,rng.uniform(.04,.42),rng.uniform(.025,.16))
wear += .28*patch(.45,-2.94,8.3,.24)
rgb *= (1-np.clip(wear,0,.70)[:,:,None]) * rng.normal(1,.014,(h,w,1))
image = bpy.data.images.new("Rack floor",width=w,height=h,alpha=False)
image.colorspace_settings.name = 'Non-Color'
pixels = np.ones((h,w,4),dtype=np.float32)
pixels[:,:,:3] = np.clip(rgb/1.32,0,1)
image.pixels.foreach_set(pixels.ravel())
image.filepath_raw = os.path.abspath(sys.argv[-1])
image.file_format = 'JPEG'
image.save()
if "--floor-only" in sys.argv:
    raise SystemExit(0)

# Derive a compact panorama from the existing overcast courtyard source. Keep the
# photographed cloud structure, fading the photographed skyline into distant haze.
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sky = bpy.data.images.load(os.path.join(root,"blender","assets","overcast_industrial_courtyard_2k.hdr"))
sky.scale(1024,512)
clouds = np.empty((512,1024,4),np.float32)
sky.pixels.foreach_get(clouds.ravel())
elevation = np.linspace(-1,1,512)[:,None,None]
linear = np.maximum(0,clouds[:,:,:3]) * [.93,.99,1.07]
photo = (linear/(linear+.64))**(1/2.2)
def save_panorama(name,rgb):
    clouds[:,:,:3] = rgb
    output = bpy.data.images.new(name,1024,512,alpha=False)
    output.colorspace_settings.name = 'Non-Color'
    output.pixels.foreach_set(clouds.ravel())
    output.filepath_raw = os.path.join(os.path.dirname(image.filepath_raw),name+".jpg")
    output.file_format = 'JPEG'
    output.save()

save_panorama("yard_reflection",photo)
# Stretch the clear upper hemisphere down to the horizon. This avoids floating
# photographed rooftops behind the modelled tank farm.
photo = photo[np.rint(364+np.clip(elevation[:,0,0],0,1)*147).astype(int)]
blend = np.clip(elevation/.12,0,1)
blend *= blend*(3-2*blend)
horizon = np.array([.60,.65,.69]) - .35*np.maximum(-elevation,0)
# Broad stratiform cloud bands. The periodic lattice closes the panorama seam.
cloud_field = np.zeros((512,1024))
for nx,ny,weight in ((9,12,.060),(18,24,.030),(36,48,.015),(72,96,.006)):
    lattice = rng.normal(0,1,(ny+1,nx))
    u = np.arange(1024)*nx/1024
    v = np.linspace(0,ny-.001,512)
    ix,iy = u.astype(int),v.astype(int)
    fx,fy = u-ix,(v-iy)[:,None]
    fx,fy = fx*fx*(3-2*fx),fy*fy*(3-2*fy)
    a = lattice[iy[:,None],ix]*(1-fx)+lattice[iy[:,None],(ix+1)%nx]*fx
    b = lattice[iy[:,None]+1,ix]*(1-fx)+lattice[iy[:,None]+1,(ix+1)%nx]*fx
    cloud_field += weight*(a*(1-fy)+b*fy)
cloud_amount = cloud_field[:,:,None] * np.clip((1-elevation)*3,0,1)
sky_rgb = horizon*(1-blend)+(photo*[.78,.83,.90] - .09*np.maximum(elevation,0) + 1.5*cloud_amount)*blend
save_panorama("sky_overcast",np.clip(sky_rgb,0,1))
