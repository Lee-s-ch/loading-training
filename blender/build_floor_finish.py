"""Bake tiled aggregate and site-space paint, wetness and lamp masks into GLB maps."""
from pathlib import Path
import math
import bpy
import numpy as np


def image(name, rgb, data=False):
    h,w=rgb.shape[:2]
    im=bpy.data.images.new(name,width=w,height=h,alpha=False)
    im.colorspace_settings.name='Non-Color' if data else 'sRGB'
    rgba=np.ones((h,w,4),np.float32)
    rgba[:,:,:3]=np.clip(rgb,0,1)
    im.pixels.foreach_set(rgba.ravel())
    im.file_format='JPEG'
    im.pack()
    return im


def paint_surfaces(materials):
    rng=np.random.default_rng(516)
    tile=rng.normal(0,.022,(96,96))
    def field(x,z):
        noise=np.zeros_like(x)
        for freq,gain in ((1.7,.36),(5,.22),(14,.14),(38,.11)):
            u,v=x*freq,z*freq
            i,j=np.floor(u).astype(int),np.floor(v).astype(int)
            a,b=u-i,v-j
            for di,wi in ((0,1-a),(1,a)):
                for dj,wj in ((0,1-b),(1,b)):
                    noise+=tile[(j+dj)%96,(i+di)%96]*wi*wj*gain*25
        return noise

    for key,name,x0,x1,z0,z1 in [('island','Worn safety enamel',-7.85,8.75,-4.85,-2.95),
                                  ('lane','lane_concrete',-7.85,6.65,-2.95,-1.45)]:
        x,z=np.meshgrid(x0+(np.arange(1024)+.5)*(x1-x0)/1024,
                        z0+(np.arange(144)+.5)*(z1-z0)/144)
        n=field(x,z)
        tooth=tile[np.arange(144)[:,None]%96,np.arange(1024)[None,:]%96]
        def oval(cx,cz,rx,rz):
            return np.exp(-((x-cx)/rx)**2-((z-cz)/rz)**2)
        # The two rows of diffusers spill across the narrow walkway and kerb.
        pool=sum(oval(cx,cz,1.48,1.75) for cx in (-4.5,-.5,3.5) for cz in (-5,-1.6,1.6))
        if key=='island':
            edge=np.minimum.reduce([x-x0,x1-x,z-z0,z1-z])
            path=sum(oval(cx,-3.27,rx,.24) for cx,rx in [(-5.9,1.4),(1.3,1.2),(5.6,1.1)])
            chips=field(x*2.2,z*.62)
            wear=np.clip((.064-edge+.15*chips)*21+path*(.39+.96*n)+n*.16,0,.95)
            for cx in (-6.3,-5.5,.7,1.3,4.8,5.3,7.9):
                for i in range(6):
                    u=x-cx-rng.uniform(-.22,.22)
                    v=z+rng.uniform(3.10,3.49)+rng.uniform(-.32,.32)*u
                    wear+=.64*np.exp(-(u/rng.uniform(.06,.23))**4-(v/.012)**2)
            wear=np.clip(wear,0,.96)
            rgb=np.empty((*x.shape,3))
            rgb[:]=(.30,.49,.386)
            stripe=(edge>.043)&(edge<.116)&((x<-6.64)|(x>7.35)|(z>-3.13))
            rgb[stripe]=(.77,.64,.27)
            # Broken directional stencils on the two approaches.
            for cx in (-6.65,5.14):
                u,v=x-cx,z+3.40
                arrow=((abs(u)<.17)&(abs(v)<.034))|((u>.13)&(u<.29)&(abs(v)<(.29-u)*.73))
                rgb[arrow & (n>-.15)]=(.61,.66,.55)
            rgb=rgb*(1-wear[:,:,None])+np.array([.58,.568,.51])*wear[:,:,None]
            soles=np.zeros_like(x)
            for centre in (-5.7,1.3,5.6):
                for i in range(7):
                    u=x-centre-(i-3)*.29
                    v=z+3.32+(-1)**i*.095+rng.uniform(-.04,.04)
                    t=u+.28*v
                    shape=np.exp(-((t/.112)**4+(v/.051)**4))
                    soles+=shape*(.55+.45*np.cos(t*182+abs(v)*55))*(.55+.45*rng.random())
            rgb*= (1-.19*soles-.085*path+n*.14+tooth+.06*pool)[:,:,None]
            # Carry the rack's baked contact into this material's albedo.
            tex=Path(__file__).resolve().parents[1]/'preview2/tex/rack_surface.jpg'
            rack=bpy.data.images.load(str(tex),check_existing=True)
            rack.colorspace_settings.name='Non-Color'
            w,h=rack.size
            pix=np.empty(w*h*4,np.float32)
            rack.pixels.foreach_get(pix)
            shade=pix.reshape(h,w,4)[((z+4.95)/6.6*h).astype(int),((x+12)/24*w).astype(int),0]
            rgb*=np.clip((shade*1.32)**.31,.71,1)[:,:,None]
            rough=None
        else:
            wet=np.zeros_like(x)
            for i in range(26):
                wet+=oval(rng.uniform(-7,6),rng.uniform(-1.72,-1.47),rng.uniform(.07,.63),rng.uniform(.03,.13))
            for cx in (-.2,.3,.8,1.3,1.8,2.3):
                for i in range(4):
                    wet+=oval(cx+rng.normal(0,.09),-1.62-rng.random()*.30,.026+rng.random()*.05,.025+rng.random()*.033)
            wet=np.clip((wet+n*.34-.23)*1.5,0,1)
            arcs=np.sin(62*np.hypot(x%1.67-.78,(z+.9)*1.15)+n)
            grey=.88+n*.055+tooth*.66+arcs*.009-.23*wet+.052*pool
            rgb=grey[:,:,None]*np.array([1,.998,.985])
            rough=image('Lane wetness',(.83-.44*wet)[:,:,None],True)
        mat=materials[key]
        mat.name=name
        nt=mat.node_tree
        bs=nt.nodes['Principled BSDF']
        uv=nt.nodes.new('ShaderNodeUVMap')
        uv.uv_map='Floor mask'
        for socket,im in [('Base Color',image(name+' finish',rgb)),('Roughness',rough)]:
            if im is None:
                continue
            t=nt.nodes.new('ShaderNodeTexImage')
            t.image=im
            nt.links.new(uv.outputs[0],t.inputs[0])
            nt.links.new(t.outputs[0],bs.inputs[socket])


def floor_uv(obj):
    layer=obj.data.uv_layers.new(name='Floor mask')
    for face in obj.data.polygons:
        name=obj.data.materials[face.material_index].name
        if name not in ('Worn safety enamel','lane_concrete'):
            continue
        island=name=='Worn safety enamel'
        for i in face.loop_indices:
            x,y,z=obj.data.vertices[obj.data.loops[i].vertex_index].co
            layer.data[i].uv=((x+7.85)/(16.6 if island else 14.5),
                              (-y+(4.85 if island else 2.95))/(1.9 if island else 1.5))


def parked_tanker(parent,path):
    bpy.ops.import_scene.gltf(filepath=str(path))
    body=bpy.data.objects['tanker_body']
    body.name='Parked stainless tanker'
    body.parent=parent
    body.location=(.6,-6.6,0)
    body.scale.x=-1
    shell=next(m for m in body.data.materials if m.name=='White coated steel')
    shell.name='Brushed stainless barrel'
    bs=shell.node_tree.nodes['Principled BSDF']
    for socket,value in [('Base Color',(.55,.59,.60,1)),('Metallic',.92),('Roughness',.34),('Coat Weight',0)]:
        for link in list(bs.inputs[socket].links):
            shell.node_tree.links.remove(link)
        bs.inputs[socket].default_value=value
    rng=np.random.default_rng(631)
    brushing=.405+rng.normal(0,.026,(128,1))+rng.normal(0,.008,(128,128))
    grain=shell.node_tree.nodes.new('ShaderNodeTexImage')
    grain.image=image('Satin rolling grain',brushing[:,:,None],True)
    shell.node_tree.links.new(grain.outputs[0],bs.inputs['Roughness'])
    wheel=bpy.data.objects['tanker_wheel']
    wheel.name='Parked wheel'
    for item,ratio in ((body,.22),(wheel,.10)):
        bpy.context.view_layer.objects.active=item
        modifier=item.modifiers.new('Background silhouette','DECIMATE')
        modifier.ratio=ratio
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    # A polar UV fan pinches the rolled grain at the dished head's centre.
    # Project grain on the heads and restore analytic normals after simplification.
    from mathutils import Vector
    mesh=body.data
    normals=[tuple(c.vector) for c in mesh.corner_normals]
    uv=mesh.uv_layers.active
    for face in mesh.polygons:
        if mesh.materials[face.material_index]!=shell:
            continue
        for i in face.loop_indices:
            x,y,z=mesh.vertices[mesh.loops[i].vertex_index].co
            dx=x-min(2.4,max(-5.2,x))
            normals[i]=tuple(Vector((dx/.30**2,y/1.15**2,(z-2.42)/.943**2)).normalized())
            if abs(dx)>.002:
                uv.data[i].uv=(y*.55,(z-2.42)*.76)
    mesh.normals_split_custom_set(normals)
    items=[body]
    for x in (-4.7,-3.55,-2.4,3.9):
        for side in (-1,1):
            item=wheel.copy()
            bpy.context.scene.collection.objects.link(item)
            item.parent=body
            item.location=(x,-side,.52)
            item.rotation_mode='XYZ'
            item.rotation_euler.z=math.pi if side<0 else 0
            items.append(item)
    bpy.data.objects.remove(wheel,do_unlink=True)
    return items
