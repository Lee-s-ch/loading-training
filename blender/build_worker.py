"""Build the MPFB operator in metres. Use -- --shots DIRECTORY and/or --export FILE.glb."""
import argparse
import importlib
import math
import os
import sys
import tempfile
from pathlib import Path

import addon_utils
import bpy
import bmesh
import numpy as np

from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import build_driver as driver  # Initializes a clean Blender scene and the studio materials.
from build_driver import gear

MPFB = "bl_ext.blender_org.mpfb"
library = Path(bpy.utils.extension_path_user(MPFB)) / "data"
# MPFB opens hundreds of logs and builds a fitting cache during registration.
# Direct its runtime files to the ignored build directory for this process.
mpfb = importlib.import_module(MPFB)
get_preference = mpfb.get_preference
runtime = HERE / "out" / "mpfb_runtime"
runtime.mkdir(parents=True, exist_ok=True)
mpfb.get_preference = lambda key: str(runtime) if key == "mpfb_user_data" else get_preference(key)
mpfb.__time__ = os.path.getmtime(mpfb.__file__)
addon_utils.enable(MPFB, default_set=True)
from bl_ext.blender_org.mpfb.services.assetservice import AssetService
from bl_ext.blender_org.mpfb.services.humanservice import HumanService
from bl_ext.blender_org.mpfb.services.targetservice import TargetService

PREFIX = "mixamorig:"
scn = bpy.context.scene


def asset(category, filename):
    installed = list((library / category).rglob(filename))
    if installed:
        return str(installed[0])
    path = AssetService.find_asset_absolute_path(filename, category)
    if not path:
        raise FileNotFoundError(f"MPFB system asset missing: {category}/{filename}")
    return path


def human():
    macro = TargetService.get_default_macro_info_dict()
    macro.update(gender=1., age=.61, muscle=.54, weight=.54,
                 race={"asian": 1., "african": 0., "caucasian": 0.})
    body = HumanService.create_human(macro_detail_dict=macro, scale=.108)
    rig = HumanService.add_builtin_rig(body, "mixamo")
    def fit(category, name):
        return HumanService.add_mhclo_asset(
            asset(category, name + ".mhclo"), body, asset_type=category,
            subdiv_levels=0, material_type="NONE", import_subrig=False)
    suit = fit("clothes", "male_casualsuit01")
    eyes = fit("eyes", "high-poly")
    brows = fit("eyebrows", "eyebrow004")
    lashes = fit("eyelashes", "eyelashes01")
    hair = fit("hair", "short04")
    # Fit the same garment with MPFB's stockier build. Transfer only the
    # upper-body fit so the approved head, hands and lower body keep their shape.
    macro.update(muscle=.77, weight=.66)
    stock = HumanService.create_human(macro_detail_dict=macro, scale=.108)
    shirt = HumanService.add_mhclo_asset(asset("clothes", "male_casualsuit01.mhclo"),
        stock, asset_type="clothes", subdiv_levels=0, material_type="NONE", import_subrig=False)
    rest_mesh(shirt)
    rest_mesh(suit)
    assert len(shirt.data.vertices)==len(suit.data.vertices)
    for v, fitted in zip(suit.data.vertices, shirt.data.vertices):
        x,y,z=v.co
        blend=np.interp(z,(1.0,1.12),(0,1))*np.interp(abs(x),(.33,.41),(1,0))
        v.co += (fitted.co-v.co)*blend
        shoulder=np.interp(z,(1.04,1.34),(0,1))*np.interp(abs(x),(.05,.16,.34,.41),(0,1,1,0))
        v.co.x += math.copysign(.015*shoulder,x)
        v.co.z += .010*shoulder
        chest=np.interp(z,(1.00,1.22,1.39,1.48),(0,1,1,0))*np.interp(abs(x),(.14,.23),(1,0))
        v.co.y += math.copysign(.011*chest,y)
    bpy.data.objects.remove(shirt,do_unlink=True)
    bpy.data.objects.remove(stock,do_unlink=True)
    return rig, body, suit, eyes, brows, lashes, hair


def activate(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def rest_mesh(obj):
    """Bake MPFB morph targets and garment masks while keeping skin weights and UVs."""
    graph = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
    obj.modifiers.clear()
    obj.data = mesh


def bind(obj, rig, rigid=None):
    if rigid:
        obj.vertex_groups.new(name=PREFIX + rigid).add(range(len(obj.data.vertices)), 1, "REPLACE")
    obj.parent = rig
    mod = obj.modifiers.new("Mixamo skin", "ARMATURE")
    mod.object = rig
    return obj


def painted(obj, name, category, filename, roughness, alpha=False, tint=None):
    img = bpy.data.images.load(asset(category, filename), check_existing=True)
    if max(img.size) > 1024:
        img.scale(*(round(v * 1024 / max(img.size)) for v in img.size))
    mat = gear.pm(name, 0xffffff, roughness)
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    color = tex.outputs["Color"]
    if tint:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1
        mix.inputs[6].default_value = (*tint, 1)
        nt.links.new(color, mix.inputs[7])
        color = mix.outputs[2]
    nt.links.new(color, bsdf.inputs["Base Color"])
    if alpha:
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def detail_skin(body):
    # Preserve the source texels around the eyes, lips and cheeks. The hands
    # are gloved, so the rest of the full-body UV atlas can be much smaller.
    base=body.data.materials[0]
    tile=next(n for n in base.node_tree.nodes if n.type=="TEX_IMAGE").image
    tile.reload()
    w,h=tile.size
    pixels=np.empty(w*h*4,dtype=np.float32)
    tile.pixels.foreach_get(pixels)
    crop=pixels.reshape(h,w,4)[h//4:3*h//4,w//2:w].copy()
    face=bpy.data.images.new("middleage_asian_male_face",width=crop.shape[1],height=crop.shape[0])
    face.colorspace_settings.name=tile.colorspace_settings.name
    face.pixels.foreach_set(crop.ravel())
    face.pack()
    tile.scale(512,512)
    mat=base.copy()
    mat.name="Middleage Asian male - face detail"
    next(n for n in mat.node_tree.nodes if n.type=="TEX_IMAGE").image=face
    slot=len(body.data.materials)
    body.data.materials.append(mat)
    uv=body.data.uv_layers.active.data
    for f in body.data.polygons:
        if f.material_index or f.center.z<1.49:
            continue
        coords=[uv[i].uv.copy() for i in f.loop_indices]
        if all(.501<u<.999 and .251<v<.749 for u,v in coords):
            f.material_index=slot
            for i,(u,v) in zip(f.loop_indices,coords):
                uv[i].uv=(2*u-1,2*v-.5)


def simplify(obj, ratio):
    activate(obj)
    m = obj.modifiers.new("Mobile topology", "DECIMATE")
    m.ratio = ratio
    bpy.ops.object.modifier_apply(modifier=m.name)


def dress(rig, body, suit, eyes, brows, lashes, hair):
    # Keep the collar opening. MPFB's garment mask cuts straight across the
    # chest here, which leaves a hole visible from above the unbuttoned shirt.
    for mod in body.modifiers:
        if mod.name.startswith("Delete."):
            group = body.vertex_groups.get(mod.vertex_group)
            if group:
                group.remove([v.index for v in body.data.vertices if abs(v.co.x)<.11 and v.co.z>1.29])
    objects = [body, suit, eyes, brows, lashes, hair]
    for obj, label in zip(objects, ["body", "uniform", "eyes", "brows", "lashes", "hair"]):
        obj.name = "worker_" + label
        rest_mesh(obj)
        obj.data.polygons.foreach_set("use_smooth", [True] * len(obj.data.polygons))
    painted(body, "Middleage Asian male", "skins", "middleage_lightskinned_male_diffuse2.png", .57)

    # The open shirt collar sits inside the vest at the base of the neck.
    for v in suit.data.vertices:
        x,y,z=v.co
        if y<0 and abs(x)<.125 and z>1.405:
            tuck=np.interp(z,(1.405,1.48),(0,1))*np.interp(abs(x),(.055,.095,.125),(0,1,0))
            v.co.x*=1-.15*tuck
            v.co.y+=.014*tuck
    painted(eyes, "Brown iris", "eyes", "brown_eye.png", .24, True)
    # The iris sits behind a separate corneal shell in the high-poly eye.
    # Keep the studio reflection off the recessed, pigment-bearing surface.
    iris=eyes.data.materials[0].node_tree.nodes.get("Principled BSDF")
    iris.inputs["Specular IOR Level"].default_value=.065
    iris.inputs["Roughness"].default_value=.56
    painted(brows, "Brows", "eyebrows", "eyebrow004.png", .83, True)
    painted(lashes, "Lashes", "eyelashes", "eyelashes01.png", .85, True)
    painted(hair, "Cropped dark hair", "hair", "short04_diffuse.png", .83, True, (.18,.15,.14))
    # Remove the fully enclosed legs and trunk as well as the installed clothes' masks.
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < (1.29 if abs(v.co.x)<.11 else 1.42) and abs(v.co.x)<.395], context="VERTS")
    bmesh.ops.bisect_plane(bm,geom=[*bm.verts,*bm.edges,*bm.faces], dist=.00001,
                           plane_co=(0,0,1.458),plane_no=(0,-.25,1))
    bm.to_mesh(body.data)
    bm.free()
    body.data.materials.append(driver.M["glove"])
    body.data.materials.append(gear.pm("Crew neck undershirt", 0x243040, .91))
    for f in body.data.polygons:
        if abs(f.center.x) > .395:
            f.material_index = 1
        elif f.center.z < 1.458 + .25*f.center.y:
            f.material_index = 2
    for v in body.data.vertices:
        if abs(v.co.x) > .395:
            v.co += v.normal * .0018
    # Trim the crown inside the hard hat while retaining sideburns and nape.
    bm = bmesh.new()
    bm.from_mesh(hair.data)
    bmesh.ops.bisect_plane(bm,geom=[*bm.verts,*bm.edges,*bm.faces],dist=.00001,
                           plane_co=(0,0,1.694),plane_no=(0,0,1),clear_outer=True)
    bm.to_mesh(hair.data)
    bm.free()
    for obj, ratio in [(body,.80),(suit,.67),(eyes,.60)]:
        simplify(obj,ratio)
    detail_skin(body)
    for obj in objects:
        bind(obj,rig)
    return objects


def surface(obj):
    mesh = obj.data
    mesh.calc_loop_triangles()
    triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
    return BVHTree.FromPolygons([v.co for v in mesh.vertices], triangles, all_triangles=True), triangles


def skin_from_suit(obj, rig, suit, tree, triangles):
    for v in obj.data.vertices:
        p, _, index, _ = tree.find_nearest(v.co)
        tri = [suit.data.vertices[i] for i in triangles[index]]
        uv = barycentric_transform(p, *(u.co for u in tri), Vector((1,0,0)), Vector((0,1,0)), Vector((0,0,1)))
        weights = {}
        for u, w in zip(tri, uv):
            for g in u.groups:
                name = suit.vertex_groups[g.group].name
                if name.startswith(PREFIX):
                    if obj.name.startswith("gear_legloop"):
                        side = "Left" if obj.name.endswith("L") else "Right"
                        if ("Leg" in name and side not in name) or "Arm" in name:
                            continue
                    elif any(part in name for part in ("Arm","Hand","Leg","Thumb","Index","Middle","Ring","Pinky")):
                        continue
                    weights[name] = weights.get(name, 0) + max(0,w) * g.weight
        top = sorted(weights.items(), key=lambda item:-item[1])[:4]
        if not top or sum(w for _,w in top)<=1e-9:
            top = [(PREFIX+("Spine2" if v.co.z>1.25 else "Hips"),1)]
        total = sum(w for _,w in top)
        for name,w in top:
            if w>0:
                group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                group.add([v.index], w/total, "REPLACE")
    bind(obj,rig)


def fit_equipment(rig, suit, old_parts):
    tree, triangles = surface(suit)
    equipment = []
    for name in ("gear_harness","gear_legloop_L","gear_legloop_R"):
        src = old_parts[name]
        src.name = "comparison_" + name
        obj = bpy.data.objects.new(name, src.data.copy())
        scn.collection.objects.link(obj)
        obj.data.transform(src.matrix_world)
        loop = "legloop" in name
        side = 1 if name.endswith("L") else -1
        if loop:
            pts = [v.co for v in suit.data.vertices]
            faces = [t for t in triangles if all(side*pts[i].x>-.002 and pts[i].z<1.02 for i in t)]
            thigh = BVHTree.FromPolygons(pts,faces,all_triangles=True)
        for v in obj.data.vertices:
            x,y,z = v.co
            # Map each layer's signed clearance from the original torso or thigh
            # onto a section through the MPFB garment at the corresponding height.
            if loop and z < .83:
                center = Vector((side*.122,-.012,z-.033))
                offset = Vector((x-side*.1,y,0))
                ref = .087
            elif loop and z < .975:
                hit = tree.ray_cast(Vector((x,.35,z)), Vector((0,-1,0)))[0]
                if hit:
                    v.co.y = hit.y + .006 + max(0,y-.116)
                continue
            else:
                # A single continuous warp preserves the approved spacing between
                # shell, tape, webbing and buckles, even across armholes.
                levels = (.98,1.04,1.10,1.22,1.30,1.36,1.42,1.49)
                wx = np.interp(z,levels,(1.05,1.16,1.10,.99,1.00,1.02,1.04,1.07))
                dy = np.interp(z,levels,(1.24,1.30,1.28,1.18,1.20,1.25,1.27,1.27))
                lift = np.interp(z,(1.29,1.42,1.49),(0,.019,.034))
                v.co = (x*wx,y*dy-.009+np.interp(z,(1.22,1.39),(0,.019)),z+lift)
                if not loop:
                    inward = Vector((x, y, 0)).normalized()
                    v.co -= inward * .004 * np.interp(z,(1.09,1.24),(1,0))
                # Tailor the armhole inside the deltoid silhouette. Keep the
                # shoulder tapes and the front and back panels on the same cut.
                armhole=np.interp(abs(x),(.095,.165),(0,1))*np.interp(z,(1.245,1.39),(0,1))
                v.co.z -= armhole*.046
                v.co.x *= 1-.085*armhole
                v.co.y += np.sign(y)*armhole*.018
                crown=np.interp(z,(1.405,1.485),(0,1))
                v.co.z -= .009*crown
                if y>0:
                    v.co.y += .020 * np.interp(z,(.99,1.10,1.33,1.43),(0,1,1,0))
                if z>1.40:
                    v.co.z -= .009*np.interp(z,(1.40,1.47),(0,1))
                continue
            direction = offset.normalized()
            hit = thigh.ray_cast(center+direction*.23, -direction, .28)[0]
            if hit:
                clearance = offset.length-ref
                radius = (hit-center).length + max(0,clearance) + .006
                v.co = center + direction*radius
        obj.data.update()
        skin_from_suit(obj,rig,suit,tree,triangles)
        equipment.append(obj)
    return equipment


def seat_shoulders(rig, suit, equipment, old_parts):
    """Map the approved yoke onto the relaxed shirt, keeping each layer's clearance."""
    pose_worker(rig,"front")
    graph=bpy.context.evaluated_depsgraph_get()
    fabric,_=surface(suit.evaluated_get(graph))
    points,faces=[],[]
    for key in ("drv_torso","drv_uparm_L","drv_uparm_R"):
        obj=old_parts[key]
        start=len(points)
        points.extend(obj.matrix_world@v.co for v in obj.data.vertices)
        faces.extend(tuple(start+i for i in f.vertices) for f in obj.data.polygons)
    template=BVHTree.FromPolygons(points,faces)
    # Sample a common, smooth displacement field instead of shrinkwrapping
    # the inner and outer edges of every strap independently.
    widths=np.linspace(-.202,.202,31)
    angles=np.linspace(0,math.pi,39)
    offsets=np.zeros((len(widths),len(angles)))
    for i,x in enumerate(widths):
        for j,angle in enumerate(angles):
            axis=Vector((0,-math.cos(angle),math.sin(angle)))
            sx=math.copysign(max(abs(x),.087*math.sin(angle)**2),x)
            c=Vector((sx,0,1.30))
            a=template.ray_cast(c+axis*.36,-axis,.34)[0]
            b=fabric.ray_cast(c+axis*.36,-axis,.34)[0]
            if a and b:
                offsets[i,j]=np.clip((b-a).dot(axis),-.035,.065)
    for _ in range(3):
        pad=np.pad(offsets,1,mode="edge")
        offsets=(4*offsets+pad[1:-1,:-2]+pad[1:-1,2:]+pad[:-2,1:-1]+pad[2:,1:-1])/8
    transforms={b.name:b.matrix @ b.bone.matrix_local.inverted() for b in rig.pose.bones}
    for obj in equipment[:1]:
        original=old_parts[obj.name]
        posed=[v.co.copy() for v in obj.evaluated_get(graph).data.vertices]
        for v in obj.data.vertices:
            q=original.matrix_world@original.data.vertices[v.index].co
            if q.z<1.255:
                continue
            angle=math.atan2(max(0,q.z-1.30),-q.y)
            delta=np.interp(q.x,widths,[np.interp(angle,angles,row) for row in offsets])
            axis=Vector((0,-math.cos(angle),math.sin(angle)))
            clearance = .009
            target=q+axis*(delta+clearance)
            amount=np.interp(q.z,(1.255,1.34),(0,1))
            # Invert linear-blend skinning once to store this fit in rest space.
            matrix=Matrix(((0,0,0),(0,0,0),(0,0,0)))
            for g in v.groups:
                name=obj.vertex_groups[g.group].name
                if name in transforms:
                    matrix+=transforms[name].to_3x3()*g.weight
            v.co+=matrix.inverted_safe()@((target-posed[v.index])*amount)
        obj.data.update()
    for b in rig.pose.bones:
        b.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()

def finish_trim(harness):
    # The dorsal ring stands proud of its mounting plate.
    ring={i for f in harness.data.polygons if harness.data.materials[f.material_index]==gear.M["metal"]
          for i in f.vertices if harness.data.vertices[i].co.z>1.30 and harness.data.vertices[i].co.y>0}
    for i in ring:
        harness.data.vertices[i].co.y+=.012
    harness.data.update()

def headgear(body, rig):
    col = driver.collection("Helmet components")
    # Translate the procedural shell into the fitted head's local frame.
    delta = Vector((0,-.044,.033))
    class Scalp:
        def ray_cast(self,start,axis):
            hit,p,n,i = body.ray_cast(start+delta,axis)
            return hit,p-delta,n,i
    driver.helmet(col,Scalp())
    for obj in list(col.objects):
        if obj.data.materials[0] in (driver.M["web_dark"],driver.M["plastic"]):
            bpy.data.objects.remove(obj,do_unlink=True)
        else:
            for v in obj.data.vertices:
                v.co.x *= 1.035
                v.co.y *= 1.035
                v.co += delta

    navy = gear.pm("Navy chin webbing",0x233D70,.89)
    band = gear.pm("Grey suspension",0x686D72,.78)
    for part in col.objects:
        if part.data.materials[0] == driver.M["cuff"]:
            part.data.materials[0] = band
    driver.M["ratchet"] = gear.pm("Ratchet thumbwheel",0xA6C936,.56)
    driver.M["adjuster"] = band
    driver.oval(col,"adjuster",(0,1.665,-.067),(.045,.016,.009),16,6)
    driver.oval(col,"ratchet",(0,1.664,-.077),(.018,.016,.007),12,5)
    # Fit the chin strap in front of the ears and across the underside of the jaw.
    for sign in (1,-1):
        route = [(.096,-.076,1.685),(.085,-.082,1.654),(.080,-.087,1.618),
             (.071,-.092,1.578),(.060,-.100,1.548),(.045,-.108,1.522),
             (.028,-.114,1.506),(.014,-.116,1.501),(0,-.116,1.499)]
        rows=[]
        stations=[Vector(a).lerp(Vector(b),t/4) for a,b in zip(route,route[1:]) for t in range(4)]
        for x,y,z in [*stations,route[-1]]:
            radial=Vector((sign*min(1,x/.036),0,-max(0,1-x/.046))).normalized()
            row=[]
            for width in (-.004,.004):
                q=Vector((x*sign,y+width,z))
                hit,loc,_,_=body.ray_cast(q+radial*.06,-radial,distance=.105)
                if hit and z<1.664:
                    q=loc+radial*.002
                row.append((q.x,q.z,-q.y))
            rows.append(row)
        driver.patch(col,"web_dark",rows).data.materials[0] = navy
    pieces = list(col.objects)
    activate(pieces[0])
    for obj in pieces:
        obj.select_set(True)
    bpy.ops.object.join()
    obj = bpy.context.object
    obj.name = "worker_head_gear"

    bind(obj,rig,"Head")
    return obj


def aim(rig, name, direction):
    bone = rig.pose.bones[PREFIX+name]
    basis = bone.matrix.to_quaternion()
    adjust = (bone.tail-bone.head).rotation_difference(Vector(direction))
    bone.rotation_quaternion = bone.rotation_quaternion @ (basis.inverted() @ adjust @ basis)
    bpy.context.view_layer.update()


def pose_worker(rig, kind):
    for bone in rig.pose.bones:
        bone.rotation_mode = "QUATERNION"
        bone.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    for side,s in (("Left",1),("Right",-1)):
        aim(rig,side+"Arm",(s*.29,.045,-1))
        aim(rig,side+"ForeArm",(s*.03,-.19,-1))
    if kind=="crouch":
        aim(rig,"Spine",(0,-.43,1))
        for side,s in (("Left",1),("Right",-1)):
            aim(rig,side+"UpLeg",(s*.15,-1,.18))
            aim(rig,side+"Leg",(-s*.10,.64,-.89))
            aim(rig,side+"Foot",(s*.08,-1,-.22))
            aim(rig,side+"Arm",(s*.19,-1,-.18))
            aim(rig,side+"ForeArm",(-s*.10,-1,.21))
    if kind=="pose":
        aim(rig,"RightUpLeg",(-.075,-.643,-.766))
        aim(rig,"RightLeg",(-.05,.5,-.866))
        aim(rig,"LeftArm",(.16,-1,0))
        aim(rig,"LeftForeArm",(-.10,-.70,.70))
    if kind=="face":
        aim(rig,"LeftArm",(.55,-.52,-.60))
        aim(rig,"LeftForeArm",(-.48,.13,.87))
        aim(rig,"LeftHand",(-.44,.14,.89))
        hand = rig.pose.bones[PREFIX+"LeftHand"]
        hand.rotation_quaternion @= Quaternion((0,1,0),math.radians(-55))
    head = rig.pose.bones[PREFIX+"Head"]
    q = head.matrix.to_quaternion()
    turn = {"pose":-20,"face":-7}.get(kind,0)
    head.rotation_quaternion = q.inverted() @ Quaternion((0,0,1), math.radians(turn)) @ q
    bpy.context.view_layer.update()


def close_collar(suit,rig):
    # Bridge the source shirt opening with two fly facings below the collar.
    tree,tris=surface(suit)
    coords,faces,slots=[],[],[]
    mats=[gear.pm(name,colour,rough) for name,colour,rough in (
        ("Charcoal fly",0x3C4045,.88),("Zipper chain",0x44484A,.55),
        ("Brushed zip pull",0xA7AAAD,.27),)]
    def strip(rows,slot):
        start=len(coords)
        for row in rows:
            coords.extend(row)
        for j in range(len(rows)-1):
            i=start+2*j
            faces.append((i,i+1,i+3,i+2))
            slots.append(slot)
    for sign in (-1,1):
        facing,zipper=[],[]
        for z in np.linspace(1.367,1.477,21):
            # Find the existing folded collar edge along this horizontal slice.
            for width in np.arange(.002,.103,.002):
                hit=tree.ray_cast(Vector((sign*width,-.4,z)),Vector((0,1,0)),.395)[0]
                if hit is not None:
                    break
            if hit is None:
                continue
            inside=max(0,(z-1.435)*.91)
            depth=hit.y-.001-.003*max(0,1-inside/.04)
            facing.append([(sign*inside,depth,z),(sign*(width+.004),hit.y+.003,z)])
            zipper.append([(sign*inside,depth-.0009,z),(sign*(inside+.0025),depth-.001,z)])
        strip(facing,0)
        strip(zipper,1)
    # Hollow pressed-metal pull, hanging from the slider against the zipper.
    depth=next(row[0][1] for row in zipper if row[0][2]>=1.435)-.003
    ring=[]
    for j in range(13):
        t=2*math.pi*j/12
        ring.append([(.004*math.cos(t),depth-.003,1.423+.010*math.sin(t)),
                     (.0021*math.cos(t),depth-.003,1.423+.0066*math.sin(t))])
    strip(ring,2)
    strip([[(-.003,depth,1.431),(.003,depth,1.431)],
           [(-.003,depth-.003,1.438),(.003,depth-.003,1.438)]],2)
    mesh=bpy.data.meshes.new("Facings and collar")
    mesh.from_pydata(coords,[],faces)
    mesh.update()
    obj=bpy.data.objects.new(mesh.name,mesh)
    scn.collection.objects.link(obj)
    for mat in mats:
        mesh.materials.append(mat)
    for face,slot in zip(mesh.polygons,slots):
        face.material_index=slot
        face.use_smooth=True
    skin_from_suit(obj,rig,suit,tree,tris)
    activate(suit)
    obj.select_set(True)
    bpy.ops.object.join()


def turned_collar(suit, rig, vest):
    """Cut a turnover collar over the squared yoke in the standing frame."""
    tree, _ = surface(suit)
    vest_surface, _ = surface(vest)
    harness_surface, _ = surface(bpy.data.objects["gear_harness"])
    # Follow meridians on the actual jacket. Select rows by accumulated arc
    # length so the 42.5 mm fall follows the steep nape and the flatter front.
    rows=[]
    center=Vector((0,-.013,1.62))
    down=Vector((0,0,-1))
    for angle in np.linspace(math.radians(8),math.radians(352),65):
        t=math.degrees(min(angle,math.tau-angle))
        radial=Vector((math.sin(angle),-math.cos(angle),0))
        start=float(np.interp(t,(8,28,40,52,62,75,90,120,150,180),
                              (.065,.069,.074,.078,.074,.070,.068,.063,.052,.051)))
        radii=np.arange(start,start+.080,.0005)
        heights=[]
        for r in radii:
            hit=tree.ray_cast(center+radial*float(r),down,.32)[0]
            heights.append(hit.z if hit is not None else np.nan)
        valid=np.isfinite(heights)
        heights=np.interp(radii,radii[valid],np.array(heights)[valid])
        # Smooth the source folds across a 3 mm footprint. A single-valued
        # profile prevents the turned cloth from folding back through itself.
        heights=np.convolve(np.pad(heights,3,mode="edge"),np.ones(7)/7,mode="valid")
        slope=np.gradient(heights,radii)
        heights+=.003*np.sqrt(1+np.minimum(2,np.abs(slope))**2)
        end=start+.035
        for r,z in zip(radii,heights):
            p=center+radial*float(r)
            p.z=z
            if min(vest_surface.find_nearest(p)[3],harness_surface.find_nearest(p)[3])<.010:
                end=min(end,float(r)-.004)
                break
        end=max(start+.010,end)
        rs=np.linspace(start,end,12)
        zs=np.interp(rs,radii,heights)
        # The outer half rests on the yoke. The inner half rolls up at the neck.
        # Smooth over local folds and retain the fitted height at the outer edge.
        blend=np.linspace(0,1,12)
        linear=zs[0]*(1-blend)+zs[-1]*blend
        zs=.75*linear+.25*zs
        def length(lift):
            return np.hypot(np.diff(rs),np.diff(zs+lift*(1-blend)**2)).sum()
        if length(0)>.042:
            arc=np.r_[0,np.cumsum(np.hypot(np.diff(rs),np.diff(zs)))]
            positions=np.linspace(arc[-1]-.042,arc[-1],12)
            rs=np.interp(positions,arc,rs)
            zs=np.interp(positions,arc,zs)
        low,high=0,.060
        for _ in range(16):
            lift=(low+high)/2
            if length(lift)<.0425:
                low=lift
            else:
                high=lift
        row=[]
        for r,z in zip(rs,zs+high*(1-blend)**2):
            point=center+radial*float(r)
            point.z=z
            row.append(point)
        rows.append(row)
    # Ease the angular changes in the turnover without shortening its pattern.
    for _ in range(4):
        rows=[rows[0],*[[p*.5+(a+b)*.25 for a,p,b in zip(prev,row,nxt)]
                       for prev,row,nxt in zip(rows,rows[1:],rows[2:])],rows[-1]]
    for row in rows:
        outer=row[-1].copy()
        width=sum((b-a).length for a,b in zip(row,row[1:]))
        for j,p in enumerate(row):
            row[j]=outer+(p-outer)*(.0425/width)
    widths=[sum((b-a).length for a,b in zip(row,row[1:]))*1000 for row in rows]
    assert min(widths)>=40 and max(widths)<=45
    print(f"COLLAR CUT fall min/back/max mm {min(widths):.1f}/{widths[len(rows)//2]:.1f}/{max(widths):.1f}",flush=True)
    coords = [p for row in rows for p in row]
    stride = len(rows[0])
    faces = [(i+j, i+j+1, i+j+1+stride, i+j+stride)
             for i in range(0, len(coords)-stride, stride) for j in range(stride-1)]
    mesh = bpy.data.meshes.new("Turned-down workwear collar")
    mesh.from_pydata(coords,[],faces)
    mesh.update()
    obj = bpy.data.objects.new("worker_collar",mesh)
    scn.collection.objects.link(obj)
    mesh.materials.append(gear.pm("Charcoal turnover collar",0x34373C,.9))
    for face in mesh.polygons:
        face.use_smooth = True
    activate(obj)
    smooth = obj.modifiers.new("Rounded collar and tips", "SUBSURF")
    smooth.levels = 1
    bpy.ops.object.modifier_apply(modifier=smooth.name)
    solid = obj.modifiers.new("1.5 mm collar cloth", "SOLIDIFY")
    solid.thickness = .0015
    solid.offset = 1
    bpy.ops.object.modifier_apply(modifier=solid.name)
    bind(obj,rig,"Spine2")
    return obj


def check_collar(collar, body, rig):
    def collision_mesh(obj, skin_only=False):
        mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        mesh.calc_loop_triangles()
        triangles = [tri for tri in mesh.loop_triangles
                     if not skin_only or mesh.polygons[tri.polygon_index].material_index == 0]
        tree = BVHTree.FromPolygons([v.co for v in mesh.vertices],
                                    [tri.vertices[:] for tri in triangles], all_triangles=True)
        return tree, [tri.polygon_index for tri in triangles]

    rest_shell, _ = surface(collar)
    triangles = [set(tri.vertices) for tri in collar.data.loop_triangles]
    self_crossings = sum(i < j and not triangles[i] & triangles[j]
                         for i, j in rest_shell.overlap(rest_shell))
    print(f"COLLAR self-intersecting triangle pairs: {self_crossings}", flush=True)

    head = rig.pose.bones[PREFIX+"Head"]
    spine = rig.pose.bones[PREFIX+"Spine2"]
    crossings = self_crossings
    for pose in ("rest", "crouch"):
        if pose == "crouch":
            pose_worker(rig,pose)
        orientation = head.matrix.to_quaternion()
        torso_frame = spine.matrix @ spine.bone.matrix_local.inverted()
        axis = orientation.inverted() @ (torso_frame.to_quaternion() @ Vector((0,0,1)))
        vest, _ = collision_mesh(bpy.data.objects["gear_vest"])
        harness, _ = collision_mesh(bpy.data.objects["gear_harness"])
        counts = {label: [] for label in ("vest", "harness", "neck")}
        for degrees in (-30,0,30):
            head.rotation_mode = "QUATERNION"
            head.rotation_quaternion = Quaternion(axis,math.radians(degrees))
            bpy.context.view_layer.update()
            shell, faces = collision_mesh(collar)
            neck, _ = collision_mesh(body, skin_only=True)
            for label, tree in (("vest", vest), ("harness", harness), ("neck", neck)):
                counts[label].append(len({faces[i] for i, _ in shell.overlap(tree)}))
        print(f"COLLAR {pose} -30/0/+30 deg: vest {counts['vest']}, "
              f"harness {counts['harness']}, neck {counts['neck']}", flush=True)
        crossings += sum(sum(values) for values in counts.values())
    for bone in rig.pose.bones:
        bone.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    if crossings:
        raise ValueError("Collar intersection check failed")


def hiking_shoe(boot, ankle):
    # Lower the ankle opening while retaining the lugged outsole and lacing.
    mesh = boot.data
    gold = gear.pm("Ochre shoe overlay",0xC9A227,.72)
    for i,mat in enumerate(mesh.materials):
        if mat == driver.M["leather"]:
            mesh.materials[i] = gear.pm("Charcoal shoe upper",0x343739,.75)
        elif mat == driver.M["welt"]:
            mesh.materials[i] = gold
    for v in mesh.vertices:
        if v.co.z>.064:
            v.co.z=.064+(v.co.z-.064)*.54
    mesh.update()
    tree,_=surface(boot)
    bm=bmesh.new()
    bm.from_mesh(mesh)
    slot=mesh.materials.find(gold.name)
    for side in (-1,1):
        # Two swept panels connect the toe guard to the quarter and heel.
        for route in [
            [(-.116,.044,.004),(-.087,.043,.008),(-.056,.048,.009),
             (-.025,.066,.009),(.002,.078,.008),(.022,.083,.002)],
            [(-.055,.045,.002),(-.031,.047,.005),(-.008,.056,.005),
             (.019,.063,.006),(.047,.060,.003)]]:
            last=None
            for y,z,width in route:
                row=[]
                for h in (z-width/2,z+width/2):
                    p=tree.ray_cast(Vector((ankle.x+side*.15,ankle.y+y,h)),Vector((-side,0,0)),.23)[0]
                    if p is not None:
                        row.append(bm.verts.new(p+Vector((side*.0018,0,0))))
                if last and len(row)==2:
                    verts=[last[0],row[0],row[1],last[1]]
                    f=bm.faces.new(verts if side>0 else verts[::-1])
                    f.material_index=slot
                last=row if len(row)==2 else None
    bm.to_mesh(mesh)
    bm.free()


def build_worker(*, armholes=None):
    for mat in (*driver.M.values(), *gear.M.values()):
        mat.use_fake_user = True
    rig, body, suit, *features = human()
    rig.name = "worker_rig"
    pieces = dress(rig, body, suit, *features)
    old, parts = driver.build_driver()
    parts["gear_vest"].name="comparison_gear_vest"
    equipment = fit_equipment(rig,suit,parts)
    seat_shoulders(rig,suit,equipment,parts)
    finish_trim(equipment[0])
    pieces += equipment
    for s, suffix, side in ((1,"L","Left"),(-1,"R","Right")):
        src = parts["drv_boot_"+suffix]
        boot = bpy.data.objects.new("worker_boot_"+suffix,src.data.copy())
        scn.collection.objects.link(boot)
        boot.data.transform(src.matrix_world)
        ankle = rig.data.bones[PREFIX+side+"Foot"].head_local
        boot.data.transform(Matrix.Translation((ankle.x-s*.1,ankle.y,0)))
        for v in boot.data.vertices:
            t=np.interp(v.co.z,(.065,.12,.18),(0,.55,1))
            v.co.x=ankle.x+(v.co.x-ankle.x)*(1-.40*t)-s*.010*t
            v.co.y=ankle.y+(v.co.y-ankle.y)*(1-.35*t)
        hiking_shoe(boot,ankle)
        bind(boot,rig,side+"Foot")
        pieces.append(boot)
    pieces.append(headgear(body,rig))
    jacket = suit
    # Select the trunk before lowering the sleeves; a hanging sleeve would
    # otherwise be the first surface found by a side ray.
    jacket.data.calc_loop_triangles()
    trunk = [tuple(t.vertices) for t in jacket.data.loop_triangles
             if all(abs(jacket.data.vertices[i].co.x)<.228 and
                    jacket.data.vertices[i].co.z>.90 for i in t.vertices)]
    bake_standing_rest(rig, pieces)
    # Move the relaxed sleeve and its pivots together. Translate each glove
    # rigidly above its cuff; the original finger lengths and pose are preserved.
    for side,sign in (("Left",1),("Right",-1)):
        arm,elbow,hand=[rig.data.bones[PREFIX+side+k].head_local.z for k in ("Arm","ForeArm","Hand")]
        def shift(z):
            return float(np.interp(z,(hand+.04,elbow,arm),(.032,1.195-elbow,0)))
        for obj in (jacket,bpy.data.objects["worker_body"]):
            groups={g.index for g in obj.vertex_groups if g.name.startswith(PREFIX+side)
                    and any(k in g.name for k in ("Arm","Hand"))}
            for v in obj.data.vertices:
                w=min(1,sum(g.weight for g in v.groups if g.group in groups))
                v.co.z+=w*shift(v.co.z)
                v.co.x+=sign*.008*w
        activate(rig)
        bpy.ops.object.mode_set(mode="EDIT")
        root=rig.data.edit_bones[PREFIX+side+"Arm"]
        bones=[root,*root.children_recursive]
        positions=[(b,b.head.copy(),b.tail.copy()) for b in bones]
        for bone,h,t in positions:
            bone.head=h+Vector((sign*.008,0,shift(h.z)))
            bone.tail=t+Vector((sign*.008,0,shift(t.z)))
        bpy.ops.object.mode_set(mode="OBJECT")
    from worker_workwear import shape_cloth, paint, smooth_uniform_normals, square_shoulders
    shape_cloth(jacket)
    from worker_vest import tailor
    vest=tailor(rig,jacket,trunk,bpy.data.objects["gear_harness"],gear,skin_from_suit)
    pieces.append(vest)
    square_shoulders(body,jacket,vest)
    bands = paint(jacket)
    if armholes is not None:
        armholes.extend(bands)
    from worker_workwear import hem_rows
    added_hem_triangles=hem_rows(jacket)
    close_collar(jacket,rig)
    smooth_uniform_normals(jacket.data)
    collar = turned_collar(jacket,rig,vest)
    pieces.append(collar)
    upright_rest(rig,pieces)
    layer_counts(rig)
    check_collar(collar,body,rig)
    print("STANDING JOINT                  X (m)      Y (m)      Z (m)",flush=True)
    for bone in rig.data.bones:
        x,y,z = bone.head_local
        print(f"JOINT {bone.name.removeprefix(PREFIX):27} {x: .6f}  {y: .6f}  {z: .6f}",flush=True)
    count = 0
    for obj in pieces:
        obj.data.calc_loop_triangles()
        bone_groups={g.index for g in obj.vertex_groups if g.name in rig.data.bones}
        unweighted=sum(not any(w.group in bone_groups and w.weight>0 for w in v.groups) for v in obj.data.vertices)
        if unweighted:
            raise ValueError(f"{obj.name}: {unweighted} vertices without Mixamo weights")
        n = len(obj.data.loop_triangles)
        print("WORKER",obj.name,n,flush=True)
        count += n
    print("TOTAL",count,flush=True)
    if count-len(collar.data.loop_triangles)-added_hem_triangles>39704:
        raise ValueError("Worker exceeds the round-one triangle budget outside the collar")
    for img in bpy.data.images:
        if img.users:
            print("TEXTURE",img.name,tuple(img.size))
    return rig, old, pieces


def upright_rest(rig, pieces):
    bones = rig.pose.bones
    def bone(name):
        return bones[PREFIX+name]
    def rotate(name, axis, degrees):
        pb = bone(name)
        frame = pb.matrix
        turn = Quaternion(axis, math.radians(degrees)).to_matrix().to_4x4()
        rotated = turn @ frame
        rotated.translation = frame.translation
        pb.matrix = rotated
        bpy.context.view_layer.update()
    def angle(a,b):
        d = bone(b).head-bone(a).head
        return math.degrees(math.atan2(-d.y,d.z))
    def posture():
        return (angle("Hips","Spine2"),angle("Spine2","Neck"),angle("Neck","Head"),
                100*(bone("Spine2").head.y-(bone("LeftShoulder").head.y+bone("RightShoulder").head.y)/2))
    initial = posture()
    old = {b.name:(b.head.copy(),b.length) for b in bones}
    arms = {side:bone(side+"Arm").matrix.copy() for side in ("Left","Right")}
    axis = (1,0,0)
    rotate("Spine",axis,3)
    rotate("Spine1",axis,-5)
    # Hips stays fixed, so the measured segment starts below the rotating joint.
    for _ in range(6):
        rotate("Spine",axis,(-4-angle("Hips","Spine2"))*1.40)
    rotate("Spine2",axis,7-angle("Spine2","Neck"))
    rotate("Neck",axis,2-angle("Neck","Head"))
    rotate("Head",axis,-5)
    for side,sign in (("Left",1),("Right",-1)):
        rotate(side+"Shoulder",(0,0,1),sign*8)
        rotate(side+"Shoulder",(0,1,0),sign*2)
        clavicle=bone(side+"Shoulder")
        frame=clavicle.matrix.copy()
        frame.translation.y += .015
        clavicle.matrix=frame
        bpy.context.view_layer.update()
        frame=arms[side]
        frame.translation=bone(side+"Arm").head
        bone(side+"Arm").matrix=frame
        bpy.context.view_layer.update()
    mirror=Matrix.Diagonal(Vector((-1,1,1,1)))
    # Match joint positions parent-first before baking the upper-body mesh.
    left=[b for b in bones if b.name.startswith(PREFIX+"Left")]
    for b in sorted(left,key=lambda b:len(b.parent_recursive)):
        right=bones[b.name.replace("Left","Right")]
        # Rolls describe local axes. Applying a mirrored roll to the posed
        # mesh would twist the glove and tip one boot. Set rolls only in edit mode.
        if any(part in b.name for part in ("Leg","Foot","Toe")):
            continue
        swing=(right.tail-right.head).rotation_difference(mirror @ (b.tail-b.head))
        frame=swing.to_matrix().to_4x4() @ right.matrix
        frame.translation=mirror @ b.head
        right.matrix=frame
        bpy.context.view_layer.update()
    bake_pose(rig,pieces)
    activate(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    edit=rig.data.edit_bones
    for b in sorted([b for b in edit if b.name.startswith(PREFIX+"Left")],key=lambda b:len(b.parent_recursive)):
        right=edit[b.name.replace("Left","Right")]
        right.head=mirror @ b.head
        right.tail=mirror @ b.tail
        right.roll=-b.roll
        if b.name==PREFIX+"LeftHand":
            # The source Hand tails differ by 10.939 mm. Preserve both lengths
            # and mirror every joint origin, including all finger joints.
            right.length=old[right.name][1]
    roll_error=max(abs(math.remainder(b.roll+edit[b.name.replace("Left","Right")].roll,math.tau))
                   for b in edit if b.name.startswith(PREFIX+"Left"))
    print("MIRROR worst roll degrees",math.degrees(roll_error),flush=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
    def pair_error(b):
        right=bones[b.name.replace("Left","Right")]
        return max((mirror @ b.head-right.head).length,(mirror @ b.tail-right.tail).length)
    worst=max(left,key=pair_error)
    others=max(pair_error(b) for b in left if b.name!=PREFIX+"LeftHand")
    final=posture()
    print("POSTURE old/new",initial,final,flush=True)
    print("MIRROR worst mm",pair_error(worst)*1000,worst.name,"other pairs mm",others*1000,flush=True)
    assert others<.002 and roll_error<1e-5
    assert all(abs(a-b)<=2 for a,b in zip(final,(-4,7,2))) and final[3]<=3
    for pb in bones:
        print(f"HEIGHT {pb.name} {old[pb.name][0].z:.6f} {pb.head.z:.6f}")
        if pb.name.removeprefix(PREFIX).removeprefix("Left").removeprefix("Right") in ("Arm","ForeArm","Hand","UpLeg","Leg"):
            print(f"LENGTH {pb.name} {old[pb.name][1]:.6f} {pb.length:.6f}")
            assert abs(pb.length/old[pb.name][1]-1)<.01
    assert all((mirror @ b.head-bones[b.name.replace("Left","Right")].head).length < .002 for b in left)


def layer_counts(rig):
    pairs=(("worker_uniform","worker_body"),("gear_vest","worker_uniform"),
           ("gear_harness","gear_vest"),("gear_harness","worker_uniform"),
           ("gear_legloop_L","worker_uniform"),("gear_legloop_R","worker_uniform"))
    # Triangle faces on the first named mesh, measured with the original build.
    baseline={"rest":(139,0,2,8,11,16),"walk":(139,34,2,8,24,16),
              "crouch":(136,209,7,89,49,52)}
    for attempt in range(20):
        fitted=True
        for pose,limits in baseline.items():
            for pb in rig.pose.bones:
                pb.matrix_basis=Matrix.Identity(4)
            bpy.context.view_layer.update()
            if pose=="walk":
                for side,dy in (("Left",-.40),("Right",.36)):
                    aim(rig,side+"UpLeg",(0,dy,-1))
                    aim(rig,side+"Leg",(0,dy+.26,-1))
            if pose=="crouch":
                pose_worker(rig,pose)
            graph=bpy.context.evaluated_depsgraph_get()
            counts=[]
            for (outer,inner),limit in zip(pairs,limits):
                obj=bpy.data.objects[outer]
                mesh=obj.evaluated_get(graph).data
                tree,tris=surface(obj.evaluated_get(graph))
                support,_=surface(bpy.data.objects[inner].evaluated_get(graph))
                cuts={i for i,_ in tree.overlap(support)}
                counts.append(len(cuts))
                if len(cuts)<=limit:
                    continue
                fitted=False
                # Fit the contacting cloth in the posed frame. Convert each
                # displacement back through its linear blend skin transform.
                matrices={g.index:rig.pose.bones[g.name].matrix.to_3x3() @
                          rig.data.bones[g.name].matrix_local.to_3x3().inverted()
                          for g in obj.vertex_groups if g.name in rig.pose.bones}
                moves=[]
                for i in {v for tri in cuts for v in tris[tri]}:
                    v=obj.data.vertices[i]
                    q=mesh.vertices[i].co
                    hit,n,_,_=support.find_nearest(q)
                    weights=[(matrices[w.group],w.weight) for w in v.groups if w.group in matrices]
                    blend=sum((m*w for m,w in weights),Matrix.Identity(3)*0)
                    step=min(.0025,max(.0005,.001-(q-hit).dot(n)))
                    moves.append((i,blend.inverted_safe() @ (n*step)))
                for i,delta in moves:
                    obj.data.vertices[i].co+=delta
                obj.data.update()
                bpy.context.view_layer.update()
            print("LAYERS",attempt,pose,"before",limits,"after",counts,flush=True)
        if fitted:
            break
    if not fitted:
        raise ValueError("Layer fit exceeds the original worker")
    for pb in rig.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()


def bake_standing_rest(rig, pieces):
    rig.location = (0, 0, 0)
    pose_worker(rig, "front")
    bake_pose(rig,pieces)


def bake_pose(rig,pieces):
    for obj in pieces:
        # dress() already resolved the MPFB shape keys before binding.
        activate(obj)
        bpy.ops.object.modifier_apply(modifier=obj.modifiers["Mixamo skin"].name)
    activate(rig)
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    for obj in pieces:
        bind(obj, rig)
    bpy.context.view_layer.update()


def export_worker(path, rig, pieces):
    allowed_path = HERE.parent / "preview3" / "tex" / "worker.glb"
    if path != allowed_path.resolve():
        raise ValueError(f"Export the worker only to {allowed_path}")
    materials = {m for obj in pieces for m in obj.data.materials if m}
    for mat in materials:
        shader = mat.node_tree.nodes.get("Principled BSDF")
        # The procedural grain varies around the socket's original dye colour.
        for key, source in (("Base Color", "VALTORGB"), ("Normal", "BUMP")):
            for link in list(shader.inputs[key].links):
                if link.from_node.type == source:
                    mat.node_tree.links.remove(link)
        for key in ("Metallic", "Emission Strength", "Anisotropic IOR Level",
                    "Subsurface Weight", "Sheen Weight"):
            if key in shader.inputs:
                shader.inputs[key].default_value = 0
        shader.inputs["Specular IOR Level"].default_value = .5
        shader.inputs["IOR"].default_value = 1.5
        for node in mat.node_tree.nodes:
            if node.type == "TEX_IMAGE":
                img = node.image
                limit = 512 if mat.name in ("Brown iris", "Cropped dark hair") else 1024
                if max(img.size) > limit:
                    img.scale(*(round(n * limit / max(img.size)) for n in img.size))
                if img.is_dirty:
                    img.pack()
                # Keep the garment atlas and normal map lossless, and keep the
                # two opaque skin textures at their round-one JPEG quality.
                if mat.name in ("Middleage Asian male", "Middleage Asian male - face detail"):
                    with tempfile.TemporaryDirectory(dir=HERE/"out") as directory:
                        jpeg = Path(directory) / (Path(img.name).stem + ".jpg")
                        original_format = img.file_format
                        try:
                            img.file_format = "JPEG"
                            img.save(filepath=str(jpeg), quality=82, save_copy=True)
                        finally:
                            img.file_format = original_format
                        node.image = bpy.data.images.load(str(jpeg))
                        node.image.pack()
    activate(rig)
    for obj in pieces:
        obj.select_set(True)
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", use_selection=True,
        export_skins=True, export_animations=False, export_cameras=False,
        export_lights=False, export_yup=True, export_image_format="AUTO",
        export_image_quality=82, export_draco_mesh_compression_enable=True,
        export_draco_mesh_compression_level=7, export_draco_position_quantization=14,
        export_draco_normal_quantization=10, export_draco_texcoord_quantization=12,
        export_draco_generic_quantization=0)
    print("EXPORTED", path, path.stat().st_size, flush=True)
    if path.stat().st_size > 2_000_000:
        raise ValueError("Worker GLB exceeds 2.0 MB")


def render(out, rig, old, only=None, draft=False, *, bands=()):
    out.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault("OPTIX_CACHE_PATH",str(HERE/"out"/"cycles_cache"))
    cam = driver.studio()
    bg=scn.world.node_tree.nodes["Background"]
    for link in list(bg.inputs["Color"].links):
        scn.world.node_tree.links.remove(link)
    bg.inputs["Color"].default_value=(.78,.78,.78,1)
    bg.inputs["Strength"].default_value=1
    curve = bpy.data.curves.new("Snapped front armholes", "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = .0015
    curve.bevel_resolution = 2
    for band, _ in bands:
        spline = curve.splines.new("POLY")
        spline.points.add(len(band)-1)
        for point, (x,y,z) in zip(spline.points, band):
            point.co = (x,y,z,1)
    red = gear.pm("Red armhole guide",0xff1818,.65)
    shader = red.node_tree.nodes["Principled BSDF"]
    shader.inputs["Emission Color"].default_value = (1,.006,.006,1)
    shader.inputs["Emission Strength"].default_value = .6
    curve.materials.append(red)
    guide = bpy.data.objects.new(curve.name,curve)
    scn.collection.objects.link(guide)
    for name, direction, target, height, size in [
        ("compare",(.52,.16,1),(0,.89,0),1.99,(1000,880)),
        ("front",(0,.07,1),(0,.89,0),1.98,(640,900)),
        ("three_quarter",(.74,.07,1),(0,.89,0),1.98,(640,900)),
        ("back",(0,.07,-1),(0,.89,0),1.98,(640,900)),
        ("side",(1,.07,0),(0,.89,0),1.98,(640,900)),
        ("chest",(0,0,1),(0,1.34,0),.46,(920,820)),
        ("collar_vest",(0,0,1),(0,1.46,0),.37,(920,820)),
        ("neck_back",(0,.04,-1),(0,1.48,0),.37,(920,820)),
        ("collar_vest_34",(.74,.08,1),(0,1.44,0),.43,(920,820)),
        ("blue_check_front",(0,.08,1),(0,1.36,0),.53,(920,820)),
        ("blue_check_34",(.74,.08,1),(0,1.36,0),.53,(920,820)),
        ("crouch",(1,.08,.43),(0,.59,.17),1.68,(680,760)),
        ("equipped",(.72,.07,1),(0,.89,0),1.98,(640,900)),
        ("crouch_equipped",(1,.08,.43),(0,.59,.17),1.68,(680,760)),
        ("pose",(-1.14,.14,1),(0,.89,.04),2.04,(760,900)),
        ("face",(.30,.06,1),(.081,1.578,.085),.48,(880,800))]:
        if only and name not in only:
            continue
        compare = name=="compare"
        old.users_collection[0].hide_render = not compare
        offset = gear.B(1,0,-.52).normalized()*.42
        old.location = -offset
        rig.location = offset if compare else (0,0,0)
        if name.startswith("crouch"):
            pose_worker(rig,"crouch")
            graph=bpy.context.evaluated_depsgraph_get()
            low=min(v.co.z for side in ("L","R") for v in
                    bpy.data.objects["worker_boot_"+side].evaluated_get(graph).data.vertices)
            rig.location.z=-low
        elif name in ("face","pose"):
            pose_worker(rig,name)
        else:
            for bone in rig.pose.bones:
                bone.matrix_basis=Matrix.Identity(4)
        blue_check = name.startswith("blue_check_")
        guide.hide_render = not blue_check
        for part in ("gear_vest","gear_harness","gear_legloop_L","gear_legloop_R"):
            bpy.data.objects[part].hide_render = blue_check or name in (
                "chest","crouch")
        scn.cycles.samples = 4 if draft else (36 if name=="face" else 20)
        cam.data.type = "PERSP" if name == "chest" else "ORTHO"
        if name == "chest":
            # The target is on the front of the chest, 0.6 m from the camera.
            jacket, _ = surface(bpy.data.objects["worker_uniform"])
            hit = jacket.ray_cast(Vector((0,-.4,1.34)),Vector((0,1,0)),.4)[0]
            target = (0,1.34,-hit.y)
            cam.data.lens = 42
        cam.location = gear.B(*target)+gear.B(*direction).normalized()*(.6 if name == "chest" else 5)
        cam.rotation_euler = (-gear.B(*direction)).to_track_quat("-Z","Y").to_euler()
        cam.data.ortho_scale = height*max(1,size[0]/size[1])
        scn.render.resolution_x,scn.render.resolution_y = size
        scn.render.resolution_percentage = 55 if draft else 100
        scn.render.filepath = str(out/((name if blue_check else "worker_"+name)+".png"))
        bpy.ops.render.render(write_still=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--only",nargs="+")
    parser.add_argument("--draft",action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    if not (args.shots or args.export):
        parser.error("supply --shots and/or --export")
    bands = []
    rig, old, pieces = build_worker(armholes=bands)
    if args.shots:
        render(args.shots.resolve(), rig, old, args.only, args.draft, bands=bands)
    if args.export:
        rig.location=(0,0,0)
        for bone in rig.pose.bones:
            bone.matrix_basis=Matrix.Identity(4)
        for obj in pieces:
            obj.hide_render=False
        bpy.context.view_layer.update()
        export_worker(args.export.resolve(), rig, pieces)
