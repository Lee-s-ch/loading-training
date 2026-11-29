"""Cylindrical paint and metal finish for the preview2 tanker shell."""
import math
import os
import bpy
import numpy as np

def shell_finish(tank, x0, x1, head, band_height):
    mesh = tank.data
    uv = mesh.uv_layers.new(name="Shell")
    for face in mesh.polygons:
        points = [mesh.vertices[mesh.loops[i].vertex_index].co for i in face.loop_indices]
        angles = [(math.atan2((p.z-2.42)/.82,-p.y)/math.tau)%1 for p in points]
        crosses = max(angles)-min(angles) > .5
        for i,p,v in zip(face.loop_indices,points,angles):
            uv.data[i].uv = ((p.x-x0+head)/(x1-x0+2*head),v+(1 if crosses and v<.5 else 0))
    w,h = 1024,512
    x = (np.arange(w)[None,:]+.5)/w*(x1-x0+2*head)+x0-head
    a = (np.arange(h)[:,None]+.5)/h*math.tau
    z = 2.42+.943*np.sin(a)
    rng = np.random.default_rng(59)
    wash = np.clip((2.12-z)/.70,0,1) * (.13+.045*np.sin(x*2.1)+.03*np.sin(x*19+a*2))
    band = (z<band_height)&(x>x0-.05)&(x<x1+.05)
    rgb = np.where(band[:,:,None],[.71,.72,.71],[.908,.907,.903])
    rgb = rgb*(1-wash[:,:,None])+wash[:,:,None]*[.49,.46,.40]
    # Narrow heat-affected zones along the rolled sheet welds.
    weld = np.zeros((h,w))
    for cx in (-4.62,-3.32,-2.02,-.72,.58,1.88):
        weld += np.exp(-((x-cx-.002*np.sin(a*55))/.012)**2)
    rgb *= (1-.075*weld + rng.normal(0,.003,(h,w)))[:,:,None]
    material = bpy.data.materials.new("White coated steel")
    material.use_nodes = True
    tree = material.node_tree
    bs = tree.nodes["Principled BSDF"]
    bs.inputs["Coat Weight"].default_value = .55
    bs.inputs["Coat Roughness"].default_value = .11
    def texture(name, values, space):
        pixels = np.ones((h,w,4),np.float32)
        pixels[:,:,:3] = np.clip(values,0,1)
        img = bpy.data.images.new(name,w,h,alpha=False)
        img.colorspace_settings.name = 'Non-Color'
        img.pixels.foreach_set(pixels.ravel())
        # Use an intermediate JPEG so the GLB also contains the compact encoded image.
        out = os.path.join(os.path.dirname(__file__),"out","preview2")
        os.makedirs(out,exist_ok=True)
        img.filepath_raw = os.path.join(out,name+".jpg")
        img.file_format = 'JPEG'
        img.save()
        packed = bpy.data.images.load(img.filepath_raw)
        packed.colorspace_settings.name = space
        packed.pack()
        node = tree.nodes.new("ShaderNodeTexImage")
        node.image = packed
        return node.outputs["Color"]
    tree.links.new(texture("shell_colour",rgb,"sRGB"),bs.inputs["Base Color"])
    # glTF packs roughness maps with metalness. Keep the paint entirely dielectric
    # and put the spatial variation in its baked colour instead.
    bs.inputs["Metallic"].default_value = 0
    bs.inputs["Roughness"].default_value = .255
    mesh.materials.clear()
    mesh.materials.append(material)
    for p in mesh.polygons:
        p.material_index=0
