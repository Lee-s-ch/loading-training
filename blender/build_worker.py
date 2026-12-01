"""Build the MPFB operator in metres. Use -- --shots DIRECTORY and/or --export FILE.glb."""
import argparse
import heapq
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
from mathutils.kdtree import KDTree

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


def skin_from_suit(obj, rig, suit, tree, triangles, *, exact=False, vertices=None):
    for v in (obj.data.vertices if vertices is None else vertices):
        p, _, index, _ = tree.find_nearest(v.co)
        tri = [suit.data.vertices[i] for i in triangles[index]]
        uv = barycentric_transform(p, *(u.co for u in tri), Vector((1,0,0)), Vector((0,1,0)), Vector((0,0,1)))
        weights = {}
        for u, w in zip(tri, uv):
            for g in u.groups:
                name = suit.vertex_groups[g.group].name
                if name.startswith(PREFIX):
                    if not exact and obj.name.startswith("gear_legloop"):
                        side = "Left" if obj.name.endswith("L") else "Right"
                        if ("Leg" in name and side not in name) or "Arm" in name:
                            continue
                    elif not exact and not obj.data.attributes.get("fit_depth") and any(part in name for part in ("Arm","Hand","Leg","Thumb","Index","Middle","Ring","Pinky")):
                        continue
                    weights[name] = weights.get(name, 0) + max(0,w) * g.weight
        top = sorted(weights.items(), key=lambda item:-item[1])[:4]
        if not top or sum(w for _,w in top)<=1e-9:
            top = [(PREFIX+("Spine2" if v.co.z>1.25 else "Hips"),1)]
        total = sum(w for _,w in top)
        if exact:
            for g in list(v.groups):
                group = obj.vertex_groups[g.group]
                if group.name in rig.data.bones:
                    group.remove([v.index])
        for name,w in top:
            if w>0:
                group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                group.add([v.index], w/total, "REPLACE")
    if not any(m.type=="ARMATURE" for m in obj.modifiers):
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
            inside=max(0,(z-1.435)*.91)
            for width in np.arange(inside+.002,.103,.002):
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


def close_neck_seam(suit,rig,pattern,center_y):
    """Sew the replacement facing to the actual cut edge of the old collar."""
    mesh=suit.data
    bm=bmesh.new()
    bm.from_mesh(mesh)
    edges=[e for e in bm.edges if e.is_boundary and e.link_faces[0].material_index==0
           and all(v.co.z>1.30 and abs(v.co.x)<.19 for v in e.verts)]
    material=gear.pm("Yoke facing",0x3C4045,.9)
    mesh.materials.append(material)
    slot=len(mesh.materials)-1
    weights=bm.verts.layers.deform.verify()
    spine=suit.vertex_groups[PREFIX+"Spine2"].index
    rails={}
    for v in {v for edge in edges for v in edge.verts}:
        x,y,z=v.co
        angle=math.atan2(x,center_y-y)
        r,h,s=pattern(angle)
        reach=.0425/math.hypot(1,s)
        # The inner seam sits under the fold and overlaps its continuous facing.
        radius=r+.55*reach
        end=Vector((math.sin(angle)*radius,center_y-math.cos(angle)*radius,h-s*.55*reach-.003))
        rail=[v]
        for t in (.25,.5,.75,1.):
            q=bm.verts.new(v.co.lerp(end,t))
            for k,w in v[weights].items():
                q[weights][k]=w*(1-t)
            q[weights][spine]=q[weights].get(spine,0)+t
            rail.append(q)
        rails[v]=rail
    for e in edges:
        a,b=e.verts
        u,v=rails[a],rails[b]
        for i in range(4):
            face=bm.faces.new((u[i],v[i],v[i+1],u[i+1]))
            face.material_index=slot
            face.smooth=True
            if face.normal.z<0: face.normal_flip()
    bm.normal_update()
    for f in bm.faces:
        if f.material_index==slot and f.normal.z<0: f.normal_flip()
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def turned_collar(suit, rig):
    """Fit the facing and turnover on a shared, smooth neckline in upright rest."""
    angles = (0, 30, 60, 90, 120, 150, 180)
    center_y = -.006
    def pattern(angle):
        t = math.degrees(math.acos(max(-1., min(1., math.cos(angle)))))
        radius = np.interp(t, angles, (.087,.087,.084,.077,.070,.064,.061))
        height = np.interp(t, angles, (1.479,1.488,1.519,1.542,1.544,1.541,1.538))
        slope = np.interp(t, angles, (1.25,1.21,.95,.88,.9,1.12,1.5))
        return radius,height,slope

    def position(a,r,z):
        return Vector((math.sin(a)*r, center_y-math.cos(a)*r,z))

    # Turn the original high lapels under the facing. Ease the change into
    # the yoke outside the fold line, retaining its UVs and pocket details.
    for v in suit.data.vertices:
        x,y,z=v.co
        r=math.hypot(x,y-center_y)
        if z<1.42 or r>.16:
            continue
        a=math.atan2(x,center_y-y)
        r0,h,s=pattern(a)
        fall=.0425/math.hypot(1,s)
        excess=max(0., z-(h-s*(r-r0)-.002))
        taper=max(0.,min(1.,(r0+fall+.022-r)/.020))
        v.co.z-=excess*taper
    suit.data.update()

    close_neck_seam(suit,rig,pattern,center_y)

    def fabric(name,coords,faces,material):
        mesh=bpy.data.meshes.new(name)
        mesh.from_pydata(coords,[],faces)
        mesh.materials.append(material)
        mesh.update()
        for face in mesh.polygons:
            face.use_smooth=True
        obj=bpy.data.objects.new(name,mesh)
        scn.collection.objects.link(obj)
        bind(obj,rig,"Spine2")
        return obj

    mat=gear.pm("Charcoal turnover collar",0x34373C,.9)
    coords,faces=[],[]
    segments=192
    yoke,_=surface(suit)
    ends=[]
    def lining(a):
        r,h,s=pattern(a)
        reach=.0425/math.hypot(1,s)
        return r+reach,h-s*reach,.017+.034*abs(math.sin(a))
    for i in range(segments):
        a=math.tau*i/segments
        start,height,width=lining(a)
        hit=yoke.ray_cast(position(a,start+width,1.58),Vector((0,0,-1)),.25)[0]
        ends.append(hit.z if hit is not None else height-.026)
    ends=np.array(ends)
    for _ in range(5):
        ends=(np.roll(ends,1)+2*ends+np.roll(ends,-1))*.25
    # Recess the yoke beneath the collar facing.
    for v in suit.data.vertices:
        x,y,z=v.co
        a=math.atan2(x,center_y-y)
        start,height,width=lining(a)
        t=(math.hypot(x,y-center_y)-start)/width
        if 0<t<1 and z>1.40:
            end=ends[round(a*segments/math.tau)%segments]
            limit=height+(end-height)*t-.003
            v.co.z-=max(0.,z-limit)*min(1.,(1-t)*5)
    for i in range(segments):
        a=math.tau*i/segments
        r,h,s=pattern(a)
        start,height,width=lining(a)
        coords.extend((position(a,r-.019,h-.005),position(a,r,h),position(a,start,height)))
        for t in (.25,.5,.75,1.):
            coords.append(position(a,start+width*t,height+(ends[i]-.002-height)*t))
        j=7*i
        k=7*((i+1)%segments)
        faces.extend((j+n,k+n,k+n+1,j+n+1) for n in range(6))
    facing=fabric("Neck facing",coords,[tuple(reversed(f)) for f in faces],mat)
    facing.data.materials.append(gear.pm("Neckline yoke twill",0x3C4045,.9))
    for f in facing.data.polygons:
        if f.index%6>=2: f.material_index=1
    activate(suit)
    facing.select_set(True)
    bpy.ops.object.join()
    coords,faces=[],[]
    for i in range(segments+1):
        a=math.radians(4+352*i/segments)
        r,h,s=pattern(a)
        norm=math.hypot(1,s)
        for j in range(9):
            f=j/8
            dr=.0425*f/norm
            clearance=.0033
            coords.append(position(a,r+dr+clearance*s/norm,h-s*dr+clearance/norm))
        if i:
            k=9*(i-1)
            faces.extend((k+j,k+j+9,k+j+10,k+j+1) for j in range(8))
    collar=fabric("worker_collar",coords,faces,mat)
    activate(collar)
    solid=collar.modifiers.new("Closed folded edge","SOLIDIFY")
    solid.thickness=.001
    solid.offset=1
    bpy.ops.object.modifier_move_to_index(modifier=solid.name,index=0)
    bpy.ops.object.modifier_apply(modifier=solid.name)
    shell,_=surface(suit)
    gaps=[1000*shell.find_nearest(collar.data.vertices[i].co)[3]
          for start in (0,9*segments) for i in range(start,start+9)]
    print("COLLAR CUT fall 42.50 mm, front point clearance mm",min(gaps),max(gaps),flush=True)
    return collar


def exterior_twill(jacket):
    for name in ("Work blouson and trousers","Gusset twill"):
        jacket.data.materials[name].use_backface_culling = False


def finish_yoke_shading(suit):
    """Share a smooth cloth normal across the two sewn surfaces at the neckline."""
    from mathutils.kdtree import KDTree
    mesh=suit.data
    mesh.calc_loop_triangles()
    slots={mesh.materials.find(name) for name in ("Work blouson and trousers","Neckline yoke twill","Yoke facing")}
    samples=[]
    for t in mesh.loop_triangles:
        f=mesh.polygons[t.polygon_index]
        if f.material_index not in slots or f.center.z<1.36 or abs(f.center.x)>.20: continue
        a,b,c=[mesh.vertices[i].co for i in t.vertices]
        area=(b-a).cross(c-a)
        if area.z>0: samples.append(((a+b+c)/3,area))
    tree=KDTree(len(samples))
    for i,(p,n) in enumerate(samples): tree.insert(p,i)
    tree.balance()
    normals=[c.vector.copy() for c in mesh.corner_normals]
    field={}
    for f in mesh.polygons:
        if f.material_index not in slots: continue
        for j in f.loop_indices:
            i=mesh.loops[j].vertex_index
            p=mesh.vertices[i].co
            if p.z<1.38 or abs(p.x)>.175: continue
            if i not in field:
                normal=Vector((0,0,0))
                for _,k,d in tree.find_range(p,.036):
                    normal+=samples[k][1]*math.exp(-.5*(d/.012)**2)
                field[i]=normal.normalized()
            if field[i].length:
                blend=min(1.,(p.z-1.38)/.022,(.175-abs(p.x))/.020)
                normals[j]=normals[j].lerp(field[i],blend).normalized()
    mesh.normals_split_custom_set(normals)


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
        jacket, _ = collision_mesh(bpy.data.objects["worker_uniform"])
        harness, _ = collision_mesh(bpy.data.objects["gear_harness"])
        counts = {label: [] for label in ("jacket", "harness", "neck")}
        for degrees in (-30,0,30):
            head.rotation_mode = "QUATERNION"
            head.rotation_quaternion = Quaternion(axis,math.radians(degrees))
            bpy.context.view_layer.update()
            shell, faces = collision_mesh(collar)
            neck, _ = collision_mesh(body, skin_only=True)
            missed=equipped_missed=total=0
            for azimuth in range(0,360,15):
                a=math.radians(azimuth)
                radial=Vector((math.sin(a),-math.cos(a),0))
                # Aim through the original opening at witnesses below the facing.
                rim=collar.data.vertices[9*round(np.clip((azimuth-4)/352,0,1)*192)].co
                for lift in (-.035,.045,.16):
                    camera=torso_frame @ (Vector((0,-.006,1.49+lift))+radial*.55)
                    for shift in (.008,.016,.022):
                        tip=torso_frame @ (Vector((0,-.006,rim.z-.055))+radial*(math.hypot(rim.x,rim.y+.006)+shift))
                        ray=tip-camera
                        hits=[tree.ray_cast(camera,ray.normalized(),ray.length)[0] for tree in (shell,jacket)]
                        total+=1
                        open_ray=all(hit is None for hit in hits)
                        missed+=open_ray
                        equipped_missed+=open_ray and harness.ray_cast(camera,ray.normalized(),ray.length)[0] is None
            print("NECK witness rays",pose,degrees,"off/on",missed,equipped_missed,"of",total,flush=True)
            for label, tree in (("jacket", jacket), ("harness", harness), ("neck", neck)):
                counts[label].append(len({faces[i] for i, _ in shell.overlap(tree)}))
        print(f"COLLAR {pose} -30/0/+30 deg: jacket {counts['jacket']}, "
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


def report_shoulder_symmetry(mesh, positions, panels, right=None, left=None):
    jacket_triangles = [tuple(tri.vertices) for tri in mesh.loop_triangles
                        if panels[tri.polygon_index].value in (1, 2)]
    jacket_ids = sorted({i for tri in jacket_triangles for i in tri})
    shoulder = positions[jacket_ids]
    shoulder = shoulder[(abs(shoulder[:, 0]) > .15) & (shoulder[:, 2] > 1.28)]

    def pairs(source, target, direction):
        tree = KDTree(len(target))
        for i, point in enumerate(target):
            tree.insert(point, i)
        tree.balance()
        matches = []
        for x, y, z in source:
            nearest, _, distance = tree.find((-x, y, z))
            matches.append((1000 * distance, direction, (x, y, z), tuple(nearest)))
        return matches

    def coords(point):
        return "(" + ", ".join(f"{value:.6f}" for value in point) + ")"

    surface_pairs = []
    surfaces = {}
    for direction, sign in (("R->L", 1), ("L->R", -1)):
        on_source = sign * shoulder[:, 0] > 0
        matches = pairs(shoulder[on_source], shoulder[~on_source], direction)
        distances = [match[0] for match in matches]
        print(f"SURFACE mirror mm {direction} max {max(distances):.3f} "
              f"p95 {np.percentile(distances, 95):.3f}", flush=True)
        surface_pairs.extend(heapq.nlargest(5, matches))
        triangles = [tri for tri in jacket_triangles if any(sign * positions[i, 0] < 0 for i in tri)]
        surfaces[direction] = BVHTree.FromPolygons(positions.tolist(), triangles, all_triangles=True)
    for distance, direction, source, target in heapq.nlargest(5, surface_pairs):
        print(f"SURFACE mirror point {direction} {distance:.3f} mm "
              f"{coords(source)} -> {coords(target)}", flush=True)

    if right is None:
        return
    worst_pairs = []
    for direction, source, target in (("R->L", right, left), ("L->R", left, right)):
        worst = heapq.nlargest(5, pairs(source, target, direction))
        print(f"BAND mirror worst mm {direction} {worst[0][0]:.3f}", flush=True)
        worst_pairs.extend(worst)
    for distance, direction, source, target in heapq.nlargest(5, worst_pairs):
        print(f"BAND mirror point {direction} {distance:.3f} mm "
              f"{coords(source)} -> {coords(target)}", flush=True)
        x, y, z = source
        gap = surfaces[direction].find_nearest((-x, y, z))[3]
        print(f"SURFACE gap at band pair mm {1000 * gap:.3f}", flush=True)


def build_worker():
    for mat in (*driver.M.values(), *gear.M.values()):
        mat.use_fake_user = True
    rig, body, suit, *features = human()
    rig.name = "worker_rig"
    anatomy = body.copy()
    anatomy.data = body.data.copy()
    scn.collection.objects.link(anatomy)
    for mod in list(anatomy.modifiers):
        if mod.type=="MASK":
            anatomy.modifiers.remove(mod)
    rest_mesh(anatomy)
    bind(anatomy,rig)
    pieces = dress(rig, body, suit, *features)
    template = driver.collection("Worker equipment template")
    old = driver.empty("template", template)
    parts = {}
    straps = driver.collection("Torso straps")
    loops = {sign: driver.collection(f"Loop {sign}") for sign in (-1,1)}
    gear.new_harness(0, straps, loops, 1)
    for index, obj in enumerate(straps.objects, 1):
        label = obj.name.split(".")[0]
        attr = obj.data.attributes.new("fit_depth", "FLOAT", "POINT")
        ribbon = label in ("shoulder_strap","chest_strap","back_pad","belt")
        for vertex in obj.data.vertices:
            outer = vertex.index % 4 >= 2
            attr.data[vertex.index].value = (
                (.0045 if label in ("shoulder_strap","belt") else .006)
                + (.003 if outer else 0)) if ribbon else 0
        part = obj.data.attributes.new("fit_part","INT","POINT")
        for item in part.data:
            item.value = index
    labels = {str(i):obj.name for i,obj in enumerate(straps.objects,1)}
    for col in loops.values():
        for obj in col.objects:
            if obj.name.startswith("subpelvic"):
                marker=obj.data.attributes.new("rear_link","INT","POINT")
                marker.data.foreach_set("value",[1]*len(obj.data.vertices))
    parts["gear_harness"] = driver.finish("gear_harness",straps,(0,0,0),old,template)
    parts["gear_harness"].data["fit_labels"] = labels
    for sign,side in ((1,"L"),(-1,"R")):
        foot = driver.collection("Boot "+side)
        driver.boot(sign,foot)
        for key,col,pivot in (("drv_boot_",foot,(sign*.1,.08,0)),
                              ("gear_legloop_",loops[sign],(sign*.1,.92,0))):
            parts[key+side] = driver.finish(key+side,col,pivot,old,template)
    equipment = fit_equipment(rig,suit,parts)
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
    bake_standing_rest(rig, [*pieces,anatomy])
    # Move the relaxed sleeve and its pivots together. Translate each glove
    # rigidly above its cuff; the original finger lengths and pose are preserved.
    for side,sign in (("Left",1),("Right",-1)):
        arm,elbow,hand=[rig.data.bones[PREFIX+side+k].head_local.z for k in ("Arm","ForeArm","Hand")]
        def shift(z):
            return float(np.interp(z,(hand+.04,elbow,arm),(.032,1.195-elbow,0)))
        for obj in (jacket,bpy.data.objects["worker_body"],anatomy):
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
    from worker_workwear import shape_cloth, paint, smooth_uniform_normals
    shape_cloth(jacket)
    shoulder_tree,_ = surface(anatomy)
    for v in jacket.data.vertices:
        x,y,z = v.co
        if .07<abs(x)<.27 and z>1.36:
            hit = shoulder_tree.ray_cast(Vector((x,y,1.56)),Vector((0,0,-1)),.22)[0]
            if hit is not None and hit.z>1.36:
                ease = min(1.,(abs(x)-.07)/.025,(.27-abs(x))/.025,(z-1.36)/.04)
                v.co.z -= ease*max(0.,z-hit.z-.016)
    jacket.data.update()
    # Relax the crown into the sleeve head and take the sharpest folds out
    # of the waist where the belt compresses the fabric.
    mesh=jacket.data
    points=np.array([v.co[:] for v in mesh.vertices])
    x,y,z=points.T.copy()
    a=np.abs(x)
    crown=np.interp(a,(.08,.145,.26,.30),(0,1,1,0))*np.interp(z,(1.32,1.40),(0,1))
    waist=np.interp(z,(.925,.96,1.026,1.07),(0,1,1,0))*np.interp(a,(.19,.235),(1,0))
    edges=np.array([e.vertices[:] for e in mesh.edges])
    src,dst=np.vstack((edges,edges[:,::-1])).T
    count=np.maximum(1,np.bincount(src,minlength=len(points)))[:,None]
    for _ in range(7):
        avg=np.zeros_like(points)
        np.add.at(avg,src,points[dst])
        points+=(avg/count-points)*(.47*np.maximum(crown,waist))[:,None]
    mesh.vertices.foreach_set("co",points.astype("f").ravel())
    mesh.update()
    from worker_workwear import garment_seams, unwrap
    from worker_workwear import shoulder_seam
    height = mesh.attributes.new("yoke_height","FLOAT","POINT")
    height.data.foreach_set("value",(points[:,2]-shoulder_seam(points[:,1])).astype("f"))
    seams = garment_seams(mesh)
    relax_left_crown(mesh, seams[0], shoulder_tree)
    island_ids = unwrap(jacket)
    paint(jacket, report_shoulder_symmetry, seams, island_ids)
    from worker_workwear import hem_rows, close_armholes, standing_drape
    hem_rows(jacket,anatomy)
    close_collar(jacket,rig)
    smooth_uniform_normals(jacket.data)
    upright_rest(rig,[*pieces,anatomy])
    standing_drape(jacket,anatomy)
    close_armholes(jacket,rig)
    collar = turned_collar(jacket,rig)
    pieces.append(collar)
    finish_yoke_shading(jacket)
    exterior_twill(jacket)
    jacket_tree,_ = surface(jacket)
    anatomy_tree,_ = surface(anatomy)
    for sign in (1,-1):
        offsets=[]
        for x in np.linspace(.105,.195,32):
            for y in np.linspace(-.032,.032,15):
                ray=Vector((sign*x,y,1.55))
                a=jacket_tree.ray_cast(ray,Vector((0,0,-1)),.22)[0]
                b=anatomy_tree.ray_cast(ray,Vector((0,0,-1)),.22)[0]
                if a is not None and b is not None:
                    offsets.append(1000*(a.z-b.z))
        print("SHOULDER crown max mm",sign,max(offsets),flush=True)
    anatomy.hide_render=True
    layer_counts(rig, audit=True)
    hip_fold(jacket)
    from worker_vest import refit_harness
    refit_harness(rig,jacket,equipment[0],skin_from_suit)
    from worker_vest import rear_connectors
    rear_connectors(jacket,equipment[1:])
    sleeve = {i for p in jacket.data.polygons if jacket.data.attributes["cloth_panel"].data[p.index].value==2 for i in p.vertices}
    trunk = {i for p in jacket.data.polygons if jacket.data.attributes["cloth_panel"].data[p.index].value==1 for i in p.vertices}
    for obj in (jacket,*equipment):
        lower_skin(obj)
    yoke_skin(equipment[0])
    poses=raised_arm_poses()
    jacket_weights(rig,jacket,sleeve,trunk)
    fit_pose_weights(rig,jacket,equipment)
    # glTF exports four influences per vertex. Check exactly that skin.
    for obj in (jacket,*equipment):
        for v in obj.data.vertices:
            weights=sorted(((g.weight,obj.vertex_groups[g.group]) for g in v.groups
                            if obj.vertex_groups[g.group].name in rig.data.bones),
                           key=lambda pair:-pair[0])
            total=sum(w for w,_ in weights[:4])
            for i,(w,group) in enumerate(weights):
                if i<4 and w>0:
                    group.add([v.index],w/total,"REPLACE")
                else:
                    group.remove([v.index])
    settle_underarms(rig,jacket,anatomy,equipment[0],poses)
    clips = clip_poses()
    limit_sleeve_strain(rig,jacket,poses)
    belt=equipment[0]
    labels=belt.data["fit_labels"]
    surface_tree,_=surface(jacket)
    for v in belt.data.vertices:
        label=labels[str(belt.data.attributes["fit_part"].data[v.index].value)]
        if label=="belt":
            hit,n,_,d=surface_tree.find_nearest(v.co)
            wanted=belt.data.attributes["fit_depth"].data[v.index].value
            v.co=hit+(v.co-hit).normalized()*wanted
        if v.co.z<1.095 and labels[str(belt.data.attributes["fit_part"].data[v.index].value)] in ("belt","back_pad","Cube","Torus","Torus.001","shoulder_strap","shoulder_strap.001"):
            for g in list(v.groups): belt.vertex_groups[g.group].remove([v.index])
            for name,w in (("Hips",.66),("Spine",.34)):
                belt.vertex_groups[PREFIX+name].add([v.index],w,"REPLACE")
    layer_counts(rig)
    # The MPFB base includes disconnected fitting shells and joint markers.
    # Keep its continuous skin for section cuts and nearest-skin sampling.
    full_anatomy=anatomy
    anatomy=full_anatomy.copy()
    anatomy.data=full_anatomy.data.copy()
    scn.collection.objects.link(anatomy)
    bm=bmesh.new()
    bm.from_mesh(anatomy.data)
    pending=set(bm.verts)
    components=[]
    while pending:
        connected=[pending.pop()]
        for v in connected:
            for e in v.link_edges:
                u=e.other_vert(v)
                if u in pending:
                    pending.remove(u)
                    connected.append(u)
        components.append(connected)
    components.sort(key=len,reverse=True)
    print("ANATOMY connected component sizes",[len(c) for c in components[:8]],flush=True)
    bmesh.ops.delete(bm,geom=[v for c in components[1:] for v in c],context="VERTS")
    bm.to_mesh(anatomy.data)
    bm.free()
    round4_checks("before", rig, body, anatomy, jacket, equipment[0], clips)
    round4_back(rig, jacket, trunk, sleeve)
    refine_joint_rows(rig,jacket)
    round4_joints(rig, body, anatomy, jacket)
    round4_shoulders(rig,(body,anatomy,jacket))
    clear_visible_skin(body,jacket)
    limit_sleeve_strain(rig,jacket,{**poses, **{n: clips[n] for n in
                        ("bend_103", "bend_117", "crouch_work", "ladder_knee")}})
    weld_jacket_seams(rig, jacket, {**{"raised_"+k if k in clips else k: v for k, v in poses.items()}, **clips})
    cloth_checks(rig,jacket,full_anatomy,poses)
    bpy.data.objects.remove(full_anatomy,do_unlink=True)
    for obj in equipment:
        panel = 3 if obj.name.startswith("gear_legloop") else 1
        mesh = jacket.data
        mesh.calc_loop_triangles()
        panels = mesh.attributes["cloth_panel"].data
        allowed = (3,) if panel==3 else (1,2)
        tris = [t.vertices[:] for t in mesh.loop_triangles if panels[t.polygon_index].value in allowed]
        tree = BVHTree.FromPolygons([v.co for v in mesh.vertices], tris, all_triangles=True)
        skin_from_suit(obj, rig, jacket, tree, tris, exact=True)
    copy_main_legs(rig, pieces)
    # Draw each rear web between its existing sewn ends. A smooth change of
    # influence along its length keeps adjacent rows together when the thigh lifts.
    for loop in equipment[1:]:
        marker = loop.data.attributes.get("rear_link")
        if not marker:
            continue
        link = [v for v in loop.data.vertices if marker.data[v.index].value]
        low, high = min(v.co.z for v in link), max(v.co.z for v in link)
        thigh = PREFIX + ("Left" if loop.name.endswith("L") else "Right") + "UpLeg"
        for v in link:
            t = smooth_ramp((v.co.z-low)/(high-low))
            for g in list(v.groups):
                if loop.vertex_groups[g.group].name in rig.data.bones:
                    loop.vertex_groups[g.group].remove([v.index])
            loop.vertex_groups[thigh].add([v.index],1-t,"REPLACE")
            loop.vertex_groups[PREFIX+"Hips"].add([v.index],t,"REPLACE")
    for v in belt.data.vertices:
        label = labels[str(belt.data.attributes["fit_part"].data[v.index].value)]
        if not label.startswith("shoulder_strap"):
            continue
        # The lower web goes underneath the waistband. Keep the crossover
        # immediately below the dorsal plate on the same thoracic segment.
        if 1.0 < v.co.z < 1.105:
            v.co.y -= math.copysign(.007*smooth_ramp((1.105-v.co.z)/.045),v.co.y)
        if v.co.y>0 and abs(v.co.x)<.075 and 1.235<v.co.z<1.38:
            t = smooth_ramp((.075-abs(v.co.x))/.045)*smooth_ramp((v.co.z-1.235)/.05)
            for g in list(v.groups):
                if belt.vertex_groups[g.group].name in rig.data.bones:
                    belt.vertex_groups[g.group].add([v.index],g.weight*(1-t),"REPLACE")
            belt.vertex_groups[PREFIX+"Spine2"].add([v.index],t,"ADD")
    round4_checks("after", rig, body, anatomy, jacket, equipment[0], clips)
    bpy.data.objects.remove(anatomy,do_unlink=True)
    for pose in ("rest","walk","crouch"):
        check_pose(rig,pose)
        report_clearances(equipment,jacket,pose)
    check_pose(rig,"rest")
    marks=jacket.data.attributes["waist_sample"].data
    rim=np.array([v.co[:] for v in jacket.data.vertices if marks[v.index].value<0])
    az=np.arctan2(rim[:,0],-rim[:,1])
    belt_points=[v.co for v in belt.data.vertices if labels[str(belt.data.attributes["fit_part"].data[v.index].value)]=="belt"]
    separation=min(p.z-np.interp(math.atan2(p.x,-p.y),az,rim[:,2]+.040,period=math.tau) for p in belt_points)
    print("FITTED BELT bottom / minimum height above band mm",round(1000*min(p.z for p in belt_points),2),round(1000*separation,2),flush=True)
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
    for img in {node.image for obj in pieces for mat in obj.data.materials if mat and mat.use_nodes
                for node in mat.node_tree.nodes if node.type=="TEX_IMAGE" and node.image}:
        if img.users:
            print("TEXTURE",img.name,tuple(img.size))
    baseline = os.environ.get("ROUND3H_BASELINE")
    if baseline:
        reference = np.load(baseline)
        current = np.array([v.co[:] for v in jacket.data.vertices])
        if reference.shape != current.shape:
            raise ValueError("HEAD jacket vertex count differs")
        # Mesh assembly can reorder vertices. Compare both position multisets in XYZ order.
        current = current[np.lexsort(current.T[::-1])]
        reference = reference[np.lexsort(reference.T[::-1])]
        diff_mm = 1000 * np.linalg.norm(current - reference, axis=1).max()
        print(f"GEOMETRY jacket max vertex diff vs HEAD-build mm {diff_mm:.8f}", flush=True)
    jacket.shape_key_add(name="Basis")
    for side in ("Left", "Right"):
        shoulder = rig.data.bones[PREFIX+side+"Arm"].head_local
        sign = 1 if shoulder.x > 0 else -1
        key = jacket.shape_key_add(name="Underarm"+side)
        for point in key.data:
            d = point.co-shoulder
            radius = (d.x/.080)**2 + (d.y/.095)**2 + ((d.z+.085)/.075)**2
            point.co.x += sign*.013*max(0., 1-radius)**2
    for side in ("Left", "Right"):
        pose = clips["ladder_knee"]
        if side == "Right":
            pose = {name.replace("Left","@").replace("Right","Left").replace("@","Right"):
                    Vector((-d.x,d.y,d.z)) for name,d in pose.items()}
        fit_knee_cap(rig, jacket, side, pose)
    check_pose(rig,"rest")
    set_cloth_pose(rig,jacket)
    return rig, old, pieces


def fit_knee_cap(rig, jacket, side, pose):
    shin = rig.pose.bones[PREFIX+side+"Leg"]
    graph = bpy.context.evaluated_depsgraph_get()

    def section():
        normal = (shin.vector.normalized()+shin.parent.vector.normalized()).normalized()
        front = shin.matrix.to_quaternion() @ shin.bone.matrix_local.to_quaternion().inverted() @ Vector((0,-1,0))
        front = (front-normal*front.dot(normal)).normalized()
        lateral = normal.cross(front).normalized()
        tree,_ = surface(jacket.evaluated_get(graph))
        radii = [tree.ray_cast(shin.head+lateral*x,front)[3] for x in (-.012,0,.012)]
        return normal,front,lateral,np.array(radii)

    check_pose(rig,"rest")
    rest = section()[3]
    apply_arm_pose(rig,pose)
    normal,front,lateral,before = section()
    target = max(.86*rest-before)
    key = jacket.shape_key_add(name="Knee"+side)
    evaluated = jacket.evaluated_get(graph).data
    transforms = {g.index:rig.pose.bones[g.name].matrix.to_3x3() @
                  rig.data.bones[g.name].matrix_local.to_3x3().inverted()
                  for g in jacket.vertex_groups if g.name in rig.pose.bones}
    for v in jacket.data.vertices:
        if (v.co-shin.bone.head_local).length > .21:
            continue
        d = evaluated.vertices[v.index].co-shin.head
        w = smooth_ramp((.09-abs(d.dot(lateral)))/.055)*smooth_ramp((.14-abs(d.dot(normal)))/.095)
        w *= smooth_ramp(d.dot(front)/.025)
        if w > 0:
            blend = sum((transforms[g.group]*g.weight for g in v.groups if g.group in transforms),Matrix.Identity(3)*0)
            key.data[v.index].co += blend.inverted_safe() @ (front*w*target)
    key.value = 1
    bpy.context.view_layer.update()
    ratio = section()[3]/rest
    print("KNEE cap / rest",side,ratio,flush=True)
    if min(ratio) < .85:
        raise ValueError("Knee corrective below 85 percent")
    key.value = 0


def set_cloth_pose(rig, jacket):
    keys = jacket.data.shape_keys.key_blocks
    for side in ("Left","Right"):
        arm = rig.pose.bones[PREFIX+side+"Arm"]
        shin = rig.pose.bones[PREFIX+side+"Leg"]
        keys["Knee"+side].value = smooth_ramp((shin.vector.angle(shin.parent.vector)-.35)/1.55)
        down = rig.pose.bones[PREFIX+"Hips"].head-rig.pose.bones[PREFIX+"Spine2"].head
        keys["Underarm"+side].value = smooth_ramp((arm.vector.angle(down)-.7)/1.75)
    bpy.context.view_layer.update()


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
        if old[pb.name][1]>0:
            print(f"LENGTH {pb.name} {old[pb.name][1]:.6f} {pb.length:.6f}")

    assert all((mirror @ b.head-bones[b.name.replace("Left","Right")].head).length < .002 for b in left)


def hip_fold(obj):
    """Share the hip bend through the compressing front of the cloth."""
    hips=obj.vertex_groups.get(PREFIX+"Hips") or obj.vertex_groups.new(name=PREFIX+"Hips")
    for v in obj.data.vertices:
        x,y,z=v.co
        if not .54<z<1.04 or abs(x)>.225: continue
        amount=np.interp(z,(.54,.67,.75,.82,.89,.96,1.04),(0,.22,.44,.56,.54,.36,0))*np.interp(y,(-.09,-.03,.025),(1,.90,0))
        for w in list(v.groups):
            group=obj.vertex_groups[w.group]
            if group.name.endswith("UpLeg"):
                transfer=w.weight*amount
                group.add([v.index],w.weight-transfer,"REPLACE")
                hips.add([v.index],transfer,"ADD")


def relax_left_crown(mesh, sleeve_faces, body_tree):
    adjacent = {}
    for f in mesh.polygons:
        for edge in f.edge_keys:
            adjacent.setdefault(edge,set()).add(f.index in sleeve_faces)
    rail = {}
    for (i,j), sides in adjacent.items():
        if len(sides)==2:
            rail.setdefault(i,[]).append(j)
            rail.setdefault(j,[]).append(i)
    def angles(sign):
        result = {}
        for i, neighbors in rail.items():
            p = mesh.vertices[i].co
            if p.z<=1.40 or sign*p.x<=0 or len(neighbors)!=2:
                continue
            samples = []
            for j in neighbors:
                prev, curr, remaining = i,j,.005
                while remaining>0:
                    a,b = mesh.vertices[prev].co,mesh.vertices[curr].co
                    length=(b-a).length
                    if remaining<=length:
                        samples.append(a.lerp(b,remaining/length)-p)
                        break
                    remaining-=length
                    nxt=[k for k in rail[curr] if k!=prev]
                    if len(nxt)!=1:
                        break
                    prev,curr=curr,nxt[0]
            if len(samples)==2:
                result[i]=math.degrees((-samples[0]).angle(samples[1],0))
        return result
    right = max(angles(-1).values())
    left = angles(1)
    print("CROWN before max deg L/R",max(left.values()),right,flush=True)
    sleeve = {i for f in mesh.polygons if f.index in sleeve_faces for i in f.vertices}
    neighbors = {i:[] for i in sleeve}
    for a,b in mesh.edge_keys:
        if a in sleeve and b in sleeve:
            neighbors[a].append(b)
            neighbors[b].append(a)
    for _ in range(24):
        if max(left.values())<=right+5:
            break
        worst = mesh.vertices[max(left,key=left.get)].co.copy()
        moves = []
        for i in sleeve:
            p=mesh.vertices[i].co
            w=max(0.,1-(p-worst).length/.030)
            ids=rail.get(i,neighbors[i])
            if w and ids:
                q=p.lerp(sum((mesh.vertices[j].co for j in ids),Vector())/len(ids),.35*w)
                hit,n,_,_=body_tree.find_nearest(q)
                q+=n*max(0.,.001-(q-hit).dot(n))
                moves.append((i,q))
        for i,q in moves:
            mesh.vertices[i].co=q
        left=angles(1)
    mesh.update()
    print("CROWN after max deg L/R",max(left.values()),right,flush=True)


def smooth_ramp(value):
    t = min(1., max(0., value))
    return t*t*(3.-2.*t)


def clear_visible_skin(body,jacket):
    mesh = jacket.data
    visible,_ = surface(body)
    mesh.calc_loop_triangles()
    panel = mesh.attributes["cloth_panel"].data
    triangles = [t.vertices[:] for t in mesh.loop_triangles if panel[t.polygon_index].value in (1,2)]
    for iteration in range(32):
        cloth = BVHTree.FromPolygons([v.co for v in mesh.vertices],triangles,all_triangles=True)
        pairs = cloth.overlap(visible)
        if not pairs:
            break
        ids = {i for a,_ in pairs for i in triangles[a]}
        regions={}
        depth = 0.
        for i in ids:
            p = mesh.vertices[i].co
            hit,n,_,_=visible.find_nearest(p)
            inside = (hit-p).dot(n)
            if iteration==0:
                region=("neck" if p.z>1.37 and abs(p.x)<.14 else
                        "cuff" if abs(p.x)>.22 and p.z<1.08 else
                        "waist" if p.z<1.08 else "upper torso")
                regions.setdefault(region,[]).append((*p,max(0.,inside)))
            depth=max(depth,inside)
            p+=n*min(.0025,max(.0001,.0006+inside))
        if iteration==0:
            for region,values in regions.items():
                coords=np.array(values)
                print("VISIBLE rest",region,"vertices",len(values),"bounds m",
                      coords[:,:3].min(axis=0),coords[:,:3].max(axis=0),
                      "vertex penetration mm",1000*coords[:,3].max(),flush=True)
        mesh.update()


def round4_shoulders(rig,objects):
    for side in ("Left","Right"):
        joint = rig.data.bones[PREFIX+side+"Arm"].head_local
        axis = rig.data.bones[PREFIX+side+"Shoulder"].vector.normalized()
        for obj in objects:
            arm = obj.vertex_groups.get(PREFIX+side+"Arm")
            shoulder = obj.vertex_groups.get(PREFIX+side+"Shoulder") or obj.vertex_groups.new(name=PREFIX+side+"Shoulder")
            for v in obj.data.vertices:
                delta=v.co-joint
                along=delta.dot(axis)
                if abs(along)>=.060 or delta.length>.105 or delta.z<-.035:
                    continue
                total=sum(g.weight for g in v.groups if g.group in (arm.index,shoulder.index))
                if total:
                    blend=smooth_ramp(.5+along/.12)
                    arm.add([v.index],total*blend,"REPLACE")
                    shoulder.add([v.index],total*(1-blend),"REPLACE")


def section_area(points, triangles, joint, normal):
    """Integrate oriented triangle/plane segments by signed projected area."""
    tri = points[triangles]-joint
    level = tri @ normal
    cut = (level.min(axis=1)<0) & (level.max(axis=1)>=0)
    tri, level = tri[cut], level[cut]
    ends = [np.zeros((len(tri),3)) for _ in range(2)]
    for i in range(3):
        j = (i+1)%3
        for k, mask in enumerate(((level[:,i]<0)&(level[:,j]>=0),
                                  (level[:,i]>=0)&(level[:,j]<0))):
            t = level[mask,i]/(level[mask,i]-level[mask,j])
            ends[k][mask] = tri[mask,i]+t[:,None]*(tri[mask,j]-tri[mask,i])
    return abs(np.cross(*ends).sum(axis=0) @ normal)*.5


def round4_checks(stage, rig, body, anatomy, jacket, harness, clips):
    def topology(obj):
        obj.data.calc_loop_triangles()
        return np.array([t.vertices[:] for t in obj.data.loop_triangles])
    cloth = topology(jacket)
    skin = topology(anatomy)
    panel = jacket.data.attributes["cloth_panel"].data
    codes = np.array([panel[t.polygon_index].value for t in jacket.data.loop_triangles])
    def coordinates(obj):
        return np.array([v.co[:] for v in obj.data.vertices])
    rest = coordinates(jacket)
    body_rest = coordinates(anatomy)
    height = np.array([v.value for v in jacket.data.attributes["yoke_height"].data])
    gusset=jacket.data.materials.find("Gusset twill")
    exterior=np.array([t.material_index!=gusset for t in jacket.data.loop_triangles])
    band = cloth[(codes==1)&exterior&((rest[:,1]>0)&(abs(height)<=.060))[cloth].all(axis=1)]
    base = {}
    joint_skin = {}
    for side in ("Left","Right"):
        for parent,child in (("UpLeg","Leg"),("Arm","ForeArm")):
            groups={anatomy.vertex_groups[PREFIX+side+b].index for b in (parent,child)}
            mass=np.array([sum(w.weight for w in v.groups if w.group in groups) for v in anatomy.data.vertices])
            joint_skin[side,child]=skin[(mass[skin].mean(axis=1)>.4)]
    for pose in ("rest","crouch",*clips):
        if pose in clips:
            apply_arm_pose(rig, clips[pose])
        else:
            check_pose(rig,pose)
        graph = bpy.context.evaluated_depsgraph_get()
        outer = coordinates(jacket.evaluated_get(graph))
        inner = coordinates(anatomy.evaluated_get(graph))
        visible,_ = surface(body.evaluated_get(graph))
        tree = lambda ids: BVHTree.FromPolygons(outer,cloth[ids],all_triangles=True)
        shell, sleeves, pants = (tree(codes==p) for p in (1,2,3))
        equipment = harness.evaluated_get(graph)
        gear_tree,_ = surface(equipment)
        distances = [1000*min(shell.find_nearest(v.co)[3],sleeves.find_nearest(v.co)[3]) for v in equipment.data.vertices]
        print("ROUND4",stage,pose,"harness max/p95 mm",np.round(np.percentile(distances,[100,95]),3),
              "gear/jacket gear/body jacket/body pants/body sleeve/trunk pairs",
              len(gear_tree.overlap(shell))+len(gear_tree.overlap(sleeves)),len(gear_tree.overlap(visible)),
              len(shell.overlap(visible))+len(sleeves.overlap(visible)),len(pants.overlap(visible)),
              len(sleeves.overlap(shell)),flush=True)
        if pose.startswith("bend_"):
            support = BVHTree.FromPolygons(inner,skin,all_triangles=True)
            view=gear.B(.35,.55,-1).normalized()
            exposed=tree((codes==1)|(codes==2))
            inside=0
            for tri in outer[band]:
                centre=Vector(tri.mean(axis=0))
                normal=Vector(np.cross(tri[1]-tri[0],tri[2]-tri[0]))
                if normal.dot(view)<0:
                    hit=exposed.ray_cast(centre+2*view,-view)[0]
                    inside+=hit is not None and (hit-centre).length<1.e-5
            print("ROUND4",stage,pose,"yoke max mm/stretch %",
                  round(max(support.find_nearest(outer[i])[3] for i in np.unique(band))*1000,2),
                  round(face_extension(rest[band],outer[band]).max(),2),"visible inside",inside,flush=True)
        for side in ("Left","Right"):
            shoulder=rig.data.bones[PREFIX+side+"Arm"].head_local
            near=np.linalg.norm(rest-np.array(shoulder),axis=1)<.090
            deltoid=cloth[exterior&(codes==2)&near[cloth].all(axis=1)]
            skin_near=(np.linalg.norm(body_rest-np.array(shoulder),axis=1)<.090)&(
                       body_rest[:,2]>shoulder.z-.05)
            cap=skin[skin_near[skin].all(axis=1)]
            print("DELTOID",stage,pose,side,"body/jacket max stretch %",
                  round(face_extension(body_rest[cap],inner[cap]).max(),2),
                  round(face_extension(rest[deltoid],outer[deltoid]).max(),2),flush=True)
            knee=rig.data.bones[PREFIX+side+"Leg"].head_local
            leg=cloth[(codes==3)&(rest[cloth,0]*knee.x>0).all(axis=1)]
            upper=leg[(rest[leg,2]>knee.z).all(axis=1)]
            lower=leg[(rest[leg,2]<knee.z).all(axis=1)]
            thigh=BVHTree.FromPolygons(outer,upper,all_triangles=True)
            calf=BVHTree.FromPolygons(outer,lower,all_triangles=True)
            print("TROUSERS",stage,pose,side,"thigh/calf pairs",len(thigh.overlap(calf)),flush=True)
            for parent,child,p in (("UpLeg","Leg",3),("Arm","ForeArm",2)):
                pb = rig.pose.bones[PREFIX+side+child]
                normal = ((pb.tail-pb.head).normalized()+
                          (pb.parent.tail-pb.parent.head).normalized()).normalized()
                joint = np.array(pb.head)
                areas = []
                for points,triangles,source in ((inner,joint_skin[side,child],body_rest),(outer,cloth[codes==p],rest)):
                    # Select the joint neighbourhood in material coordinates so
                    # the other leg or the torso cannot enter a folded section.
                    dist = np.linalg.norm(source-np.array(pb.bone.head_local),axis=1)
                    local = triangles[(dist[triangles]<(.22 if p==3 else .145)).all(axis=1)]
                    areas.append(section_area(points,local,joint,np.array(normal)))
                    if p==3:
                        tree_leg=BVHTree.FromPolygons(points,local,all_triangles=True)
                        forward=np.array(pb.matrix.to_quaternion() @ pb.bone.matrix_local.to_quaternion().inverted() @ Vector((0,-1,0)))
                        forward-=np.array(normal)*np.dot(forward,normal)
                        lateral=np.cross(normal, forward)
                        lateral/=max(1e-10,np.linalg.norm(lateral))
                        rays=[tree_leg.ray_cast(joint+offset*lateral,forward)[3]
                              for offset in (-.012,0,.012)]
                        print("CAP",stage,pose,side,"body" if source is body_rest else "trousers",
                              "mm at -12/0/+12", [None if r is None else round(1000*r,3) for r in rays],flush=True)
                key = (side,child)
                if pose=="rest":
                    base[key] = np.array(areas)
                print("SECTION",stage,pose,side,child,"body/cloth %",np.round(
                      100*np.array(areas)/np.maximum(base[key],1e-12),2),flush=True)
    check_pose(rig,"rest")


def round4_back(rig, jacket, trunk, sleeve):
    mesh = jacket.data
    gusset=mesh.materials.find("Gusset twill")
    edges={}
    panels=mesh.attributes["cloth_panel"].data
    for f in mesh.polygons:
        if panels[f.index].value==1:
            for edge in f.edge_keys:
                edges.setdefault(edge,set()).add(f.material_index==gusset)
    rim=[(mesh.vertices[i].co.copy(),mesh.vertices[j].co.copy())
         for (i,j),kinds in edges.items() if len(kinds)==2]
    if not rim:
        raise ValueError("Missing split armscye")
    changed=0
    peak=0.
    for i in trunk - sleeve:
        v = mesh.vertices[i]
        if v.co.y <= 0:
            continue
        side = "Left" if v.co.x > 0 else "Right"
        arm = jacket.vertex_groups[PREFIX+side+"Arm"]
        w = sum(g.weight for g in v.groups if g.group == arm.index)
        if w<=0 or v.co.z<1.20:
            continue
        closest=[]
        for a,b in rim:
            delta=b-a
            t=max(0.,min(1.,(v.co-a).dot(delta)/max(delta.length_squared,1.e-14)))
            point=a+t*delta
            closest.append(((point-v.co).length,point))
        d,seam=min(closest,key=lambda item:item[0])
        if abs(v.co.x)>abs(seam.x):
            continue
        peak=max(peak,w)
        removed = w*smooth_ramp(d/.080)
        if removed:
            changed+=1
            shoulder = rig.data.bones[PREFIX+side+"Arm"].head_local
            share = .30*smooth_ramp(1-(v.co-shoulder).length/.040)
            arm.add([i], w-removed, "REPLACE")
            for name, amount in ((side+"Shoulder", share), ("Spine2", 1-share)):
                group = jacket.vertex_groups.get(PREFIX+name) or jacket.vertex_groups.new(name=PREFIX+name)
                group.add([i], removed*amount, "ADD")
    print("BACK arm weights transferred vertices / original max",changed,peak,flush=True)


def refine_joint_rows(rig,jacket):
    bm=bmesh.new()
    bm.from_mesh(jacket.data)
    panel=bm.faces.layers.int["cloth_panel"]
    for side in ("Left","Right"):
        for parent,child,code,half in (("UpLeg","Leg",3,.060),("Arm","ForeArm",2,.050)):
            joint=rig.data.bones[PREFIX+side+child].head_local
            axis=(joint-rig.data.bones[PREFIX+side+parent].head_local).normalized()
            faces=[f for f in bm.faces if f[panel]==code and f.calc_center_median().x*joint.x>0]
            verts={v for f in faces for v in f.verts}
            edges={e for f in faces for e in f.edges}
            levels={v:(v.co-joint).dot(axis) for v in verts}
            # Every longitudinal path across the band must cross three rows.
            queue=[(v,0) for v in verts if levels[v]<-half and any(
                levels.get(e.other_vert(v),-half)>=-half for e in v.link_edges if e in edges)]
            seen={v for v,_ in queue}
            minimum=None
            for v,count in queue:
                if levels[v]>half:
                    minimum=count-1
                    break
                for e in v.link_edges:
                    u=e.other_vert(v)
                    if e in edges and u not in seen and levels[u]>=-half:
                        seen.add(u)
                        queue.append((u,count+1))
            if minimum is None:
                raise ValueError(f"No longitudinal path through {side} {child}")
            print("JOINT ROWS",side,child,"minimum",minimum,flush=True)
            if minimum<3:
                for h in (-.67*half,0.,.67*half):
                    crossing=[f for f in bm.faces if f[panel]==code and f.calc_center_median().x*joint.x>0
                              and min((v.co-joint).dot(axis) for v in f.verts)<h
                              and max((v.co-joint).dot(axis) for v in f.verts)>h]
                    geom={v for f in crossing for v in f.verts}|{e for f in crossing for e in f.edges}|set(crossing)
                    bmesh.ops.bisect_plane(bm,geom=list(geom),dist=.00001,plane_co=joint+h*axis,plane_no=axis)
    bm.to_mesh(jacket.data)
    bm.free()
    jacket.data.update()


def round4_joints(rig, body, anatomy, jacket):
    mesh = jacket.data
    panels = mesh.attributes["cloth_panel"].data
    members = {p: {i for f in mesh.polygons if panels[f.index].value == p for i in f.vertices}
               for p in (2, 3)}
    for side in ("Left", "Right"):
        for parent, child, width, taper, room, panel in (
                ("UpLeg","Leg",.120,.100,.009,3), ("Arm","ForeArm",.100,.080,.007,2)):
            start = rig.data.bones[PREFIX+side+parent].head_local
            joint = rig.data.bones[PREFIX+side+child].head_local
            axis = (joint-start).normalized()
            def station(v):
                delta = v.co-joint
                along = delta.dot(axis)
                return along, (delta-along*axis).length
            for obj in (body, anatomy):
                groups = [obj.vertex_groups[PREFIX+side+b] for b in (parent,child)]
                for v in obj.data.vertices:
                    along, radius = station(v)
                    if abs(along) >= width/2 or radius > .14:
                        continue
                    mass = sum(w.weight for w in v.groups if w.group in (groups[0].index,groups[1].index))
                    if mass < .001:
                        continue
                    blend = smooth_ramp(.5+along/width)
                    cap = (joint.y-v.co.y)*(1 if panel==3 else -1)
                    bias = (.15 if panel==3 else .10)*smooth_ramp(cap/.03)
                    blend += bias*smooth_ramp(1-abs(along)/(.04 if panel==3 else .03))
                    blend = min(1., blend)
                    for group, weight in zip(groups, (1-blend,blend)):
                        group.add([v.index],mass*weight,"REPLACE")
            verts = []
            for i in members[panel]:
                v = mesh.vertices[i]
                along, radius = station(v)
                if abs(along)<taper and radius<.14 and v.co.x*joint.x>0:
                    verts.append(v)
            tree, triangles = surface(anatomy)
            skin_from_suit(jacket,rig,anatomy,tree,triangles,exact=True,vertices=verts)
            offsets = [(v, v.normal.copy()*room*smooth_ramp(1-abs(station(v)[0])/taper)) for v in verts]
            for v, offset in offsets:
                v.co += offset
            mesh.update()


def lower_skin(obj):
    for v in obj.data.vertices:
        x,y,z=v.co
        if z<.54 or z>=1.26 or abs(x)>.235: continue
        strength=float(np.interp(z,(.54,.66,1.15,1.26),(0,1,1,0)))
        thigh=float(np.interp(z,(.54,.65,.76,.81,.875,.93),(.62,.62,.40,.40,.14,0)))
        spine=float(np.interp(z,(.79,.93,1.055,1.17),(0,.34,.34,1)))
        for w in list(v.groups):
            grp=obj.vertex_groups[w.group]
            if grp.name.startswith(PREFIX): grp.add([v.index],w.weight*(1-strength),"REPLACE")
        left=float(np.interp(x,(-.035,.035),(0,1)))
        for name,amount in (("LeftUpLeg",thigh*left),("RightUpLeg",thigh*(1-left)),
                            ("Spine",spine),("Hips",1-thigh-spine)):
            grp=obj.vertex_groups.get(PREFIX+name) or obj.vertex_groups.new(name=PREFIX+name)
            grp.add([v.index],strength*amount,"ADD")

def yoke_skin(obj):
    for v in obj.data.vertices:
        x,y,z=v.co
        f=float(np.interp(z,(1.22,1.32),(0,1))*np.interp(abs(x),(.28,.31),(1,0)))
        if not f: continue
        arm=float(np.interp(abs(x),(.223,.282),(0,1)))
        side="Left" if x>0 else "Right"
        for w in list(v.groups):
            grp=obj.vertex_groups[w.group]
            if grp.name.startswith(PREFIX): grp.add([v.index],w.weight*(1-f),"REPLACE")
        for name,amount in (("Spine2",1-arm),(side+"Arm",arm)):
            grp=obj.vertex_groups.get(PREFIX+name) or obj.vertex_groups.new(name=PREFIX+name)
            grp.add([v.index],f*amount,"ADD")

def jacket_weights(rig,jacket,sleeve,trunk):
    mesh=jacket.data
    xyz=np.array([v.co[:] for v in mesh.vertices])
    n=len(xyz)
    x,y,z=xyz.T
    sleeve_mask=np.isin(np.arange(n),list(sleeve))
    core=np.isin(np.arange(n),list(trunk))
    def assign(i,weights):
        for g in list(mesh.vertices[i].groups):
            jacket.vertex_groups[g.group].remove([i])
        for name,w in weights:
            if w>1.e-6:
                jacket.vertex_groups[PREFIX+name].add([i],float(w),"REPLACE")
    # Carry both layers at the belt together through the hip bend.
    for i in np.flatnonzero(core & (z<1.31)):
        t=np.interp(z[i],(1.13,1.21,1.29),(.34,1,2))
        if t<=1:
            assign(int(i),[("Hips",1-t),("Spine",t)])
        else:
            assign(int(i),[("Spine",2-t),("Spine2",t-1)])
    for side,sign in (("Left",1),("Right",-1)):
        arm=side+"Arm"
        fore=side+"ForeArm"
        eb=rig.data.bones[PREFIX+fore].head_local.z
        for i in np.flatnonzero((x*sign>0) & sleeve_mask):
            fw=float(np.interp(z[i],(eb-.105,eb+.105),(1,0)))
            # Six centimetres of the underarm return share the torso bend.
            gusset=.40*float(np.interp(z[i],(1.20,1.32),(0,1)))
            assign(int(i),[("Spine2",gusset),(arm,(1-gusset)*(1-fw)),(fore,(1-gusset)*fw)])
    for i in np.flatnonzero(core & (z>=1.29)):
        assign(int(i),[("Spine2",1.)])
    check_pose(rig,"rest")


def settle_underarms(rig,jacket,anatomy,harness,poses):
    mesh=jacket.data
    mesh.calc_loop_triangles()
    parts=mesh.attributes["cloth_panel"].data
    sleeves=[t.vertices[:] for t in mesh.loop_triangles if parts[t.polygon_index].value==2]
    torso={i for f in mesh.polygons if parts[f.index].value==1 for i in f.vertices}
    seam=[i for i in torso if .94<mesh.vertices[i].co.z<1.37 and abs(mesh.vertices[i].co.x)>.115
          and abs(mesh.vertices[i].co.y)<.060]
    for directions in poses.values():
        apply_arm_pose(rig,directions)
        graph=bpy.context.evaluated_depsgraph_get()
        body,_=surface(anatomy.evaluated_get(graph))
        skin=jacket.evaluated_get(graph).data
        spine=rig.pose.bones[PREFIX+"Spine2"]
        inverse=(spine.matrix @ spine.bone.matrix_local.inverted()).to_3x3().inverted()
        for i in seam:
            p=skin.vertices[i].co.copy()
            q,_,_,d=body.find_nearest(p)
            if d>.038:
                mesh.vertices[i].co+=inverse @ ((q-p)*(1-.0375/d))
        mesh.update()
        bpy.context.view_layer.update()
    check_pose(rig,"rest")


def fit_pose_weights(rig, jacket, pieces):
    """Fit four-weight skins to corresponding cloth triangles in both bent poses."""

    tree, triangles=surface(jacket)
    points=np.array([v.co[:] for v in jacket.data.vertices])
    poses=[]
    for pose in ("walk","crouch"):
        check_pose(rig,pose)
        graph=bpy.context.evaluated_depsgraph_get()
        posed=np.array([v.co[:] for v in jacket.evaluated_get(graph).data.vertices])
        transforms={b.name:np.array(b.matrix @ b.bone.matrix_local.inverted())[:3]
                    for b in rig.pose.bones}
        poses.append((posed,transforms))
    check_pose(rig,"rest")
    for obj in pieces:
        loop=obj.name.startswith("gear_legloop")
        sign=1 if obj.name.endswith("L") else -1
        faces=[t for t in triangles if all(points[i,2]<1.05 and sign*points[i,0]>-.006 for i in t)] if loop else [
            t for t,f in zip(triangles,jacket.data.loop_triangles)
            if jacket.data.attributes["cloth_panel"].data[f.polygon_index].value!=2]
        support=BVHTree.FromPolygons(points,faces,all_triangles=True)
        old=[[(obj.vertex_groups[g.group].name,g.weight) for g in v.groups] for v in obj.data.vertices]
        obj.vertex_groups.clear()
        for v in obj.data.vertices:
            q=v.co
            p,n,idx,_=support.find_nearest(q)
            tri=list(faces[idx])
            src=[jacket.data.vertices[i] for i in tri]
            uv=barycentric_transform(p, *(u.co for u in src),Vector((1,0,0)),Vector((0,1,0)),Vector((0,0,1)))
            weights={}
            for u,w in zip(src,uv):
                total=sum(g.weight for g in u.groups if jacket.vertex_groups[g.group].name.startswith(PREFIX))
                for g in u.groups:
                    name=jacket.vertex_groups[g.group].name
                    if name.startswith(PREFIX):
                        weights[name]=weights.get(name,0.)+g.weight*max(0.,w)/max(.00001,total)
            for name,w in old[v.index]:
                if name.startswith(PREFIX):
                    weights.setdefault(name,.00001)
            names=sorted(weights,key=weights.get,reverse=True)[:4]
            previous=np.array([weights[name] for name in names])
            previous/=max(.00001,sum(previous))
            coord=np.array([*q,1])
            rows=[]; targets=[]
            a,b,c=points[tri]
            frame=np.column_stack((b-a,c-a,np.array(n)))
            local=np.linalg.lstsq(frame,np.array(q-p),rcond=1e-5)[0]
            for posed,transforms in poses:
                a,b,c=posed[tri]
                normal=np.cross(b-a,c-a)
                normal/=max(1e-10,np.linalg.norm(normal))
                target=np.asarray(uv)@posed[tri]+np.column_stack((b-a,c-a,normal))@local
                rows.extend(np.column_stack([transforms[name]@coord for name in names]))
                targets.extend(target)
            A=np.array(rows); y=np.array(targets)
            active=list(range(len(names)))
            # Active-set least squares with the partition of unity enforced
            # exactly. Tiny regularization preserves the original twist blend.
            while len(active)>1:
                D=A[:,active[1:]]-A[:,active[0],None]
                x=np.linalg.lstsq(np.vstack((D,np.eye(len(active)-1)*.002)),
                                   np.r_[y-A[:,active[0]],previous[active[1:]]*.002],rcond=1e-6)[0]
                coeff=np.r_[1-x.sum(),x]
                if coeff.min()>=0: break
                del active[int(coeff.argmin())]
            if len(active)==1: coeff=[1.]
            for k,w in zip(active,coeff):
                if w>0:
                    grp=obj.vertex_groups.get(names[k]) or obj.vertex_groups.new(name=names[k])
                    grp.add([v.index],float(w),"REPLACE")
    bpy.context.view_layer.update()


def check_pose(rig, pose):
    for pb in rig.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()
    if pose=="walk":
        for side,dy in (("Left",-.40),("Right",.36)):
            aim(rig,side+"UpLeg",(0,dy,-1))
            aim(rig,side+"Leg",(0,dy+.26,-1))
    if pose=="crouch":
        pose_worker(rig,pose)



def raised_arm_poses():
    import build_motions as motion
    poses = {}
    for label,angle,lateral in (("forward_120",120,False),("side_120",120,True),("up_160",160,True)):
        a=math.radians(angle)
        poses[label]={"LeftArm": Vector((math.sin(a) if lateral else 0,
                                         0 if lateral else -math.sin(a),-math.cos(a)))}
    glb=motion.GLB(HERE.parent/"preview3"/"tex"/"driver.glb")
    skeleton=motion.Skeleton(glb)
    for clip in ("ladder_up","reach_up"):
        action=next(a for a in glb.animations if a["name"]==clip)
        end=max(glb.stream(s["input"])[-1,0] for s in action["samplers"])
        peak=-2
        for t in np.linspace(0,end,round(end*30)+1):
            pose=skeleton.state(skeleton.sample(glb,action,t))
            directions={}
            for side in ("Left","Right"):
                for parent,child in (("Arm","ForeArm"),("ForeArm","Hand"),("UpLeg","Leg"),("Leg","Foot")):
                    d=pose.get(side+child)-pose.get(side+parent)
                    directions[side+parent]=Vector((d[0],-d[2],d[1])).normalized()
            score=max(directions[side+"Arm"].z for side in ("Left","Right"))
            if score>peak:
                peak=score
                poses[clip]=directions
                frame=round(t*30)
        print("CLIP extreme",clip,"frame",frame,"degrees",round(math.degrees(math.acos(-peak)),2),flush=True)
    return poses


def clip_poses():
    import build_motions as motion
    glb = motion.GLB(HERE.parent / "preview3" / "tex" / "driver.glb")
    skeleton = motion.Skeleton(glb)
    actions = {a["name"]: a for a in glb.animations}
    chains = [("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head")]
    for side in ("Left", "Right"):
        for chain in (("Shoulder", "Arm", "ForeArm", "Hand"), ("UpLeg", "Leg", "Foot", "ToeBase")):
            chains.append(tuple(side + bone for bone in chain))

    def directions(action, time):
        state = skeleton.state(skeleton.sample(glb, action, time))
        result = {}
        for chain in chains:
            for parent, child in zip(chain, chain[1:]):
                d = state.get(child) - state.get(parent)
                result[parent] = Vector((d[0], -d[2], d[1])).normalized()
        return result

    samples = (("bend_103", "bend_place", 1.03), ("bend_117", "bend_place", 1.17),
               ("crouch_work", "crouch_work", .6), ("turn_valve", "turn_valve", 1.47),
               ("press_chest", "press_chest", .75), ("harness_on", "harness_on", 2.2),
               ("pull_down", "pull_down", 1.85), ("reach_up", "reach_up", .9),
               ("idle_0", "idle_sym", 0.), ("idle_1", "idle_sym", 1.),
               ("harness_280", "harness_on", 2.8), ("lever_pull", "lever_pull", .7))
    poses = {name: directions(actions[clip], t) for name, clip, t in samples}
    for clip, label in (("ladder_up", "ladder_knee"), ("walk_sym", "walk_sym")):
        action = actions[clip]
        end = max(glb.stream(s["input"])[-1, 0] for s in action["samplers"])
        frames = [directions(action, i / 30) for i in range(int(end * 30 + 1e-4) + 1)]
        angles = [min((-d[side+"UpLeg"]).angle(d[side+"Leg"]) for side in ("Left", "Right")) for d in frames]
        frame = int(np.argmin(angles))
        poses[label] = frames[frame]
        print("CLIP knee", clip, frame, math.degrees(angles[frame]), flush=True)
        if clip == "walk_sym":
            for side in ("Left", "Right"):
                angles = [math.atan2(-d[side+"UpLeg"].y, -d[side+"UpLeg"].z)
                          - math.atan2(d["Hips"].y, d["Hips"].z) for d in frames]
                poses["walk_hip_"+side.lower()] = frames[int(np.argmax(angles))]
    return poses


def apply_arm_pose(rig,directions):
    check_pose(rig,"rest")
    for bone,direction in directions.items():
        aim(rig,bone,direction)


def weld_jacket_seams(rig, jacket, poses):
    mesh = jacket.data
    rest = np.array([v.co[:] for v in mesh.vertices])
    tree = KDTree(len(rest))
    for i, point in enumerate(rest):
        tree.insert(point, i)
    tree.balance()
    pairs = [(i, j) for i, point in enumerate(rest)
             for _, j, dist in tree.find_range(point, .0005) if i < j and dist < .0005]
    parent = list(range(len(rest)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, j in pairs:
        parent[root(j)] = root(i)
    sets = {}
    for i in sorted({v for pair in pairs for v in pair}):
        sets.setdefault(root(i), []).append(i)
    panels = [set() for _ in rest]
    codes = mesh.attributes["cloth_panel"].data
    for face in mesh.polygons:
        for i in face.vertices:
            panels[i].add(codes[face.index].value)
    counts = dict(armhole=0, yoke=0, side=0, elsewhere=0)
    armhole = set()
    height = mesh.attributes["yoke_height"].data
    for members in sets.values():
        codes_here = set.union(*(panels[i] for i in members))
        i = members[0]
        if {1, 2} <= codes_here:
            kind = "armhole"
            armhole.update(members)
        elif 1 in codes_here and abs(height[i].value) < .025 and rest[i, 1] > 0:
            kind = "yoke"
        elif 1 in codes_here and abs(rest[i, 0]) > .12 and abs(rest[i, 1]) < .06:
            kind = "side"
        else:
            kind = "elsewhere"
        counts[kind] += 1
    print("SPLIT groups", len(sets), "max members", max(map(len, sets.values()), default=0), counts, flush=True)
    mesh.calc_loop_triangles()
    near = {i for a in armhole for _, i, _ in tree.find_range(rest[a], .040)}
    triangles = np.array([t.vertices[:] for t in mesh.loop_triangles
                          if codes[t.polygon_index].value in (1, 2) and near.intersection(t.vertices)])
    pair_ids = np.asarray(pairs, dtype=int).reshape(-1, 2)
    locked_ids = {i for members in sets.values() for i in members}
    fixed_edges = np.asarray([(a, b) for tri in triangles for a, b in zip(tri, np.roll(tri, 1))
                              if a in locked_ids and b in locked_ids and np.linalg.norm(rest[a]-rest[b]) > 1.e-7],
                             dtype=int).reshape(-1, 2)
    def measure(stage):
        for label, directions in poses.items():
            apply_arm_pose(rig, directions)
            evaluated = jacket.evaluated_get(bpy.context.evaluated_depsgraph_get())
            xyz = np.array([v.co[:] for v in evaluated.data.vertices])
            gap = np.linalg.norm(xyz[pair_ids[:, 0]] - xyz[pair_ids[:, 1]], axis=1)
            stretch = face_extension(rest[triangles], xyz[triangles]).max() if len(triangles) else float("nan")
            print("SEAM", stage, label, "gap mm / stretch %", round(1000*gap.max(initial=0), 3),
                  round(stretch, 2), flush=True)
            if stage == "after" and len(fixed_edges):
                fixed = np.array([all(i in locked_ids for i in tri) for tri in triangles])
                if fixed.any():
                    strain = face_extension(rest[triangles[fixed]], xyz[triangles[fixed]])
                    print("FIXED FACE", label, triangles[fixed][strain.argmax()].tolist(),
                          "stretch %", round(strain.max(), 2), flush=True)
                a, b = fixed_edges.T
                ratio = np.linalg.norm(xyz[a]-xyz[b], axis=1)/np.linalg.norm(rest[a]-rest[b], axis=1)
                worst = int(np.argmax(ratio))
                print("FIXED EDGE", label, fixed_edges[worst].tolist(),
                      "rest / posed mm", round(1000*np.linalg.norm(rest[a[worst]]-rest[b[worst]]), 3),
                      round(1000*np.linalg.norm(xyz[a[worst]]-xyz[b[worst]]), 3), flush=True)
            if label in ("bend_103", "bend_117"):
                print("BLADE", stage, label, blade_first_hits(rig, evaluated, label), flush=True)
        check_pose(rig, "rest")
    measure("before")
    groups = {g.index: g for g in jacket.vertex_groups if g.name in rig.data.bones}
    def read(i):
        row = {g.group: g.weight for g in mesh.vertices[i].groups if g.group in groups and g.weight > 0}
        total = sum(row.values())
        return {k: w/total for k, w in row.items()}
    def write(i, row):
        top = sorted(row, key=lambda k: (-row[k], k))[:4]
        total = sum(row[k] for k in top)
        for k in list(read(i)):
            groups[k].remove([i])
        for k in top:
            groups[k].add([i], row[k]/total, "REPLACE")
    locked = set()
    for members in sets.values():
        row = {}
        for i in members:
            for k, w in read(i).items():
                row[k] = row.get(k, 0) + w
        for i in members:
            write(i, row)
        locked.update(members)
    neighbors = [[] for _ in rest]
    for edge in mesh.edges:
        a, b = edge.vertices
        neighbors[a].append(b)
        neighbors[b].append(a)
    # Raised arm: the welded armhole moves partly with the arm, so the side panel follows it over its whole length (~30 cm, the jacket rides up as a real one does) and the sleeve over ~15 cm; a narrow band tore (5b: 400-2600 %). Underarm blend by weights: the welded seam now moves half with the arm, so blend each side's weights toward
    # the seam's over a wide band (body side GUSSET_BODY, sleeve side GUSSET_SLEEVE, smooth falloff), instead of two
    # 25 mm rows, so raising the arm spreads the stretch over many faces like a stretch-knit gusset under the arm.
    GUSSET_BODY, GUSSET_SLEEVE = .30, .15
    seam_w = {i: read(i) for i in armhole}
    band = set()
    for panel, reach in ((1, GUSSET_BODY), (2, GUSSET_SLEEVE)):
        best = {i: (0., i) for i in armhole if panel in panels[i]}
        heap = [(0., i, i) for i in best]
        heapq.heapify(heap)
        while heap:
            distance, i, source = heapq.heappop(heap)
            if distance > best.get(i, (math.inf, 0))[0]:
                continue
            for j in neighbors[i]:
                if panel not in panels[j]:
                    continue
                path = distance + np.linalg.norm(rest[i] - rest[j])
                if path <= reach and path < best.get(j, (math.inf, 0))[0]:
                    best[j] = (path, source)
                    heapq.heappush(heap, (path, j, source))
        for j, (distance, source) in best.items():
            if j in locked:
                continue
            t = 1 - distance / reach
            blend = t * t * (3 - 2 * t)
            if panel == 1:  # not below the waist: the hem and belt stay with the hips (crouch collided otherwise)
                blend *= float(np.clip((rest[j][2] - 1.05) / .10, 0, 1))
            own, target = read(j), seam_w[source]
            write(j, {k: (1-blend)*own.get(k, 0) + blend*target.get(k, 0) for k in own.keys() | target.keys()})
        print("GUSSET panel", panel, "vertices blended", len(best) - sum(1 for j in best if j in locked), "reach mm", 1000*reach, flush=True)
        band.update(j for j in best if rest[j][2] > 1.10)  # the strain projection stays above the waist too
    limit_sleeve_strain(rig, jacket, poses, locked, near | band)
    measure("after")


def blade_first_hits(rig, evaluated, label):
    """Probe the magenta pixels marked in the round-5a orthographic closeup."""
    path = HERE/"out"/"worker_body5a"/("blade_suspects_"+label.split("_")[1]+".png")
    if not path.exists():
        return "round-5a probe mask unavailable"
    image = bpy.data.images.load(str(path), check_existing=False)
    width, height = image.size
    pixels = np.empty(width*height*4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    r, g, b, _ = pixels.reshape(height, width, 4).transpose(2, 0, 1)
    ys, xs = np.where((r > 1.35*g) & (b > 1.35*g) & (r > .12))
    direction = gear.B(.35,.55,-1).normalized()
    orient = (-direction).to_track_quat("-Z", "Y")
    right, up = orient @ Vector((1,0,0)), orient @ Vector((0,1,0))
    target = rig.matrix_world @ rig.pose.bones[PREFIX+"RightShoulder"].head.lerp(
        rig.pose.bones[PREFIX+"RightArm"].head,.7)
    target += Vector((0,.05,-.04))
    mesh = evaluated.data
    tree = BVHTree.FromPolygons([evaluated.matrix_world @ v.co for v in mesh.vertices],
                                [f.vertices[:] for f in mesh.polygons])
    hits = back = 0
    for x, y in zip(xs, ys):
        origin = target + direction*5 + right*((x+.5)/width-.5)*.55 + up*((y+.5)/height-.5)*.55
        _, normal, _, _ = tree.ray_cast(origin, -direction)
        if normal is not None:
            hits += 1
            back += int(normal.dot(direction) < 0)
    return {"rays": len(xs), "hits": hits, "back_facing": back}


def limit_sleeve_strain(rig,jacket,poses,locked=(),armhole_band=()):
    """Project sleeve weights onto face-strain bounds for all five poses together."""
    mesh=jacket.data
    mesh.calc_loop_triangles()
    xyz=np.array([v.co[:] for v in mesh.vertices])
    homogeneous=np.column_stack((xyz,np.ones(len(xyz))))
    panels=mesh.attributes["cloth_panel"].data
    for side,sign in (("Left",1),("Right",-1)):
        bones=["Spine2",side+"Arm",side+"ForeArm"]
        if "bend_103" in poses:
            bones.append(side+"Shoulder")
        groups=[jacket.vertex_groups[PREFIX+n] for n in bones]
        triangles=np.array([t.vertices[:] for t in mesh.loop_triangles
                            if sign*xyz[t.vertices[0],0]>0 and (panels[t.polygon_index].value==2
                            or (armhole_band and panels[t.polygon_index].value==1
                                and any(i in armhole_band for i in t.vertices)))])
        ids,tri=np.unique(triangles,return_inverse=True)
        tri=tri.reshape(-1,3)
        movable=np.array([i not in locked for i in ids])
        weights=np.array([[sum(g.weight for g in mesh.vertices[int(i)].groups if g.group==group.index)
                           for group in groups] for i in ids])
        a,b=(xyz[ids][tri[:,1:]]-xyz[ids][tri[:,:1]]).transpose(1,0,2)
        length=np.linalg.norm(a,axis=1)
        height=np.linalg.norm(np.cross(a,b),axis=1)/np.maximum(length,1e-12)
        valid=height>1e-7
        basis=np.zeros((len(tri),2,2))
        basis[:,0,0]=length
        basis[:,0,1]=(a*b).sum(axis=1)/np.maximum(length,1e-12)
        basis[:,1,1]=height
        tri=tri[valid]
        inverse=np.linalg.inv(basis[valid])
        probes=[]
        shoulder=np.array(rig.data.bones[PREFIX+side+"Arm"].head_local)
        deltoid=(np.linalg.norm(xyz[ids][tri]-shoulder,axis=2)<.090).all(axis=1)
        for label,directions in poses.items():
            apply_arm_pose(rig,directions)
            posed=np.array([v.co[:] for v in jacket.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices])[ids]
            transforms=[]
            for group in groups:
                pb=rig.pose.bones[group.name]
                transforms.append(homogeneous[ids] @ np.array(pb.matrix @ pb.bone.matrix_local.inverted())[:3].T)
            motion=np.stack(transforms,axis=1)
            bound=np.full(len(tri),1.575)
            if "bend_103" in poses:
                if label=="side_120":
                    bound[:]=1.5001
                bound[deltoid]=1.30
            probes.append((posed-(weights[:,:,None]*motion).sum(axis=1),motion,bound))
        # Most faces already satisfy the bound. Refresh the active set periodically
        # so a correction at the elbow cannot introduce strain in the adjacent row.
        for iteration in range(1800):
            changed=False
            for k,(base,motion,bound) in enumerate(probes):
                if iteration%12==0:
                    if k==0: active=[]
                    active.append(np.arange(len(tri)))
                idx=active[k]
                if not len(idx): continue
                pos=(base+(weights[:,:,None]*motion).sum(axis=1))[tri[idx]]
                grad=(pos[:,1:]-pos[:,:1]).transpose(0,2,1)@inverse[idx]
                u,d,v=np.linalg.svd(grad,full_matrices=False)
                bad=d[:,0]>bound[idx]
                active[k]=idx[bad]
                if not bad.any(): continue
                changed=True
                hit=idx[bad]
                corners=tri[hit]
                right=(inverse[hit]@v[bad,0,:,None])[:,:,0]
                coeff=np.column_stack((-right.sum(axis=1),right))
                slope=np.einsum("tfkc,tc->tfk",motion[corners],u[bad,:,0])*coeff[:,:,None]
                # Transfer mass between the steepest feasible pair at each corner.
                hi=np.argmax(np.where(weights[corners]>1e-8,slope,-np.inf),axis=2)
                lo=slope.argmin(axis=2)
                rows=np.arange(len(hit))[:,None]
                cols=np.arange(3)
                gain=slope[rows,cols,hi]-slope[rows,cols,lo]
                gain *= movable[corners]
                step=(d[bad,0]-bound[hit]+.015)[:,None]*gain/(gain**2).sum(axis=1).clip(1e-10)[:,None]
                step=np.minimum(weights[corners,hi],np.clip(step,0,.012))*.75
                delta=np.zeros_like(weights)
                np.add.at(delta,(corners,hi),-step)
                np.add.at(delta,(corners,lo),step)
                weights+=delta/np.maximum(1,np.bincount(corners.ravel(),minlength=len(ids)))[:,None]
            if not changed and iteration%12==0: break
        for i,row in zip(ids,weights):
            for group,w in zip(groups,row):
                if w>0: group.add([int(i)],float(w),"REPLACE")
                else: group.remove([int(i)])
    check_pose(rig,"rest")


def face_extension(rest,posed):
    # Largest singular value of the deformation restricted to each triangle plane.
    def basis(tri):
        a=tri[:,1]-tri[:,0]
        b=tri[:,2]-tri[:,0]
        length=np.maximum(1.e-12,np.linalg.norm(a,axis=1))
        result=np.zeros((len(tri),2,2))
        result[:,0,0]=length
        result[:,0,1]=np.sum(a*b,axis=1)/length
        result[:,1,1]=np.linalg.norm(np.cross(a,b),axis=1)/length
        return result
    old=basis(rest)
    valid=old[:,1,1]>1.e-7
    strain=np.zeros(len(old))
    strain[valid]=100*(np.linalg.svd(basis(posed[valid])@np.linalg.inv(old[valid]),compute_uv=False)[:,0]-1)
    return strain


def cloth_checks(rig,jacket,anatomy,poses):
    mesh=jacket.data
    mesh.calc_loop_triangles()
    code=mesh.attributes["cloth_panel"].data
    tris=np.array([t.vertices[:] for t in mesh.loop_triangles])
    parts=np.array([code[t.polygon_index].value for t in mesh.loop_triangles])
    fabric=tris[(parts==1)|(parts==2)]
    pants=tris[parts==3]
    shell=tris[parts==1]
    rest=np.array([v.co[:] for v in mesh.vertices])
    band_slot=mesh.materials.find("Hem twill")
    band={i for f in mesh.polygons if f.material_index==band_slot for i in f.vertices}
    samples=mesh.attributes["waist_sample"].data
    waist={v.value:i for i,v in enumerate(samples) if v.value>0}
    pairs=[(i,waist[-v.value]) for i,v in enumerate(samples) if v.value<0]
    for name,angle in (("front",0),("left",90),("back",180),("right",-90)):
        i,k=min(pairs,key=lambda pair:abs(math.remainder(math.atan2(rest[pair[0],0],-rest[pair[0],1])-math.radians(angle),math.tau)))
        print("STANDING waistband/hem/overlap mm",name,np.round(1000*np.array([rest[k,2],rest[i,2],rest[k,2]-rest[i,2]]),2),flush=True)
    wrist=rig.data.bones[PREFIX+"LeftHand"].head_local.z
    print("HEM vs WRIST mm",np.round(np.percentile([rest[i,2]*1000 for i,k in pairs],[0,50,100]),1),
          round(1000*wrist,1),flush=True)
    def stretch(tri,points):
        old=rest[tri]-np.roll(rest[tri],1,axis=1)
        new=points[tri]-np.roll(points[tri],1,axis=1)
        return 100*(np.max(np.linalg.norm(new,axis=2)/np.maximum(1e-9,np.linalg.norm(old,axis=2)))-1)
    for name in ("rest","walk","crouch",*poses):
        if name in poses: apply_arm_pose(rig,poses[name])
        else: check_pose(rig,name)
        graph=bpy.context.evaluated_depsgraph_get()
        points=np.array([v.co[:] for v in jacket.evaluated_get(graph).data.vertices])
        jacket_tree = BVHTree.FromPolygons(points, fabric, all_triangles=True)
        for support in (anatomy, bpy.data.objects["worker_body"]):
            support_tree, _ = surface(support.evaluated_get(graph))
            print("JACKET BODY triangle pairs", name, support.name,
                  len(jacket_tree.overlap(support_tree)), flush=True)
        if name in poses:
            side=max((n for n in poses[name] if n.endswith("Arm") and "Fore" not in n),
                     key=lambda n:poses[name][n].z)
            sign=1 if side.startswith("Left") else -1
            ids=[i for i in np.unique(shell) if .94<rest[i,2]<1.37 and
                 rest[i,0]*sign>.12 and abs(rest[i,1])<.055]
            body,_=surface(anatomy.evaluated_get(graph))
            measure=face_extension(rest[fabric],points[fabric])
            # Use a fixed material-space patch so folds cannot disappear from
            # the percentile by moving outside a posed bounding box.
            pivot=rig.data.bones[PREFIX+side].head_local
            centre=rest[fabric].mean(axis=1)
            patch=(np.linalg.norm(centre-np.array(pivot),axis=1)<.105)&(centre[:,2]<pivot.z)
            edges=rest[fabric[patch]]
            areas=np.linalg.norm(np.cross(edges[:,1]-edges[:,0],edges[:,2]-edges[:,0]),axis=1)
            if len(areas) and areas.sum()>0:
                order=np.argsort(measure[patch])
                rank=np.searchsorted(np.cumsum(areas[order]),.95*areas.sum())
                print("UNDERARM",name,"faces/max/p95 area weighted %",len(areas),
                      round(measure[patch].max(),2),round(measure[patch][order[rank]],2),flush=True)
            print("ARM",name,"max face extension %",round(measure.max(),2),
                  "worst triangle",fabric[measure.argmax()].tolist(),
                  "max edge extension %",round(stretch(fabric,points),2),
                  "side/body mm",round(1000*max(body.find_nearest(points[i])[3] for i in ids),2),flush=True)
        else:
            overlap=np.array([points[k,2]-points[i,2] for i,k in pairs])
            jacket_tree=BVHTree.FromPolygons(points,shell,all_triangles=True)
            pant_tree=BVHTree.FromPolygons(points,pants,all_triangles=True)
            band_faces=np.array([t for t in shell if set(t)<=band])
            print("HEM band max face strain %",name,round(face_extension(rest[band_faces],points[band_faces]).max(),3),flush=True)
            print("HEM",name,"minimum overlap mm",round(1000*min(overlap),2),
                  "maximum back gap mm",round(max(0,max(points[i,2]-points[k,2] for i,k in pairs if rest[i,1]>0))*1000,2),
                  "band stretch %",round(stretch(np.array([t for t in shell if set(t)<=band]),points),2),
                  "trouser triangle pairs",len(jacket_tree.overlap(pant_tree)),flush=True)
    check_pose(rig,"rest")


def layer_counts(rig, audit=False):
    pairs=[(name,"worker_uniform") for name in ("gear_harness","gear_legloop_L","gear_legloop_R")]
    baseline={pose:(0,0,0) for pose in ("rest","walk","crouch")}
    for attempt in range(1 if audit else 60):
        fitted=True
        for pose,limits in baseline.items():
            check_pose(rig,pose)
            graph=bpy.context.evaluated_depsgraph_get()
            counts=[]
            for (outer,inner),limit in zip(pairs,limits):
                obj=bpy.data.objects[outer]
                mesh=obj.evaluated_get(graph).data
                tree,tris=surface(obj.evaluated_get(graph))
                support,_=surface(bpy.data.objects[inner].evaluated_get(graph))
                cuts={i for i,_ in tree.overlap(support)}
                counts.append(len(cuts))
                if audit or len(cuts)<=limit:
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
            print("LAYERS","before" if audit else "fit",attempt,pose,counts,flush=True)
        if fitted:
            break
    if not fitted:
        raise ValueError("Harness still intersects the uniform")
    for pb in rig.pose.bones:
        pb.matrix_basis=Matrix.Identity(4)
    bpy.context.view_layer.update()


def report_clearances(equipment,jacket,pose):
    graph=bpy.context.evaluated_depsgraph_get()
    shell,_=surface(jacket.evaluated_get(graph))
    for obj in equipment:
        mesh=obj.evaluated_get(graph).data
        mesh.calc_loop_triangles()
        labels=mesh.get("fit_labels",{})
        depth=mesh.attributes.get("fit_depth")
        parts=mesh.attributes.get("fit_part")
        link=mesh.attributes.get("rear_link")
        limits={}
        if parts:
            bases={}
            for i in range(len(mesh.vertices)):
                part=parts.data[i].value
                bases[part]=min(bases.get(part,1.),depth.data[i].value)
        for tri in mesh.loop_triangles:
            ids=tri.vertices[:]
            if parts:
                part=parts.data[ids[0]].value
                key=labels[str(part)]
                d=max(depth.data[i].value for i in ids)
                if key.startswith(("Cube","Torus")):
                    key="hardware "+key
                elif d>bases[part]+1e-6:
                    if key!="belt": continue
                    key="belt outside"
            elif link and link.data[ids[0]].value:
                if max(mesh.attributes["link_depth"].data[i].value for i in ids)>.00456:
                    continue
                key="rear link"
            else:
                key="thigh loop incl buckle"
            a,b,c=[mesh.vertices[i].co for i in ids]
            low,high=limits.get(key,(float("inf"),0))
            for u in range(5):
                for v in range(5-u):
                    q=a+(b-a)*(u/4)+(c-a)*(v/4)
                    d=shell.find_nearest(q)[3]*1000
                    low,high=min(low,d),max(high,d)
            limits[key]=(low,high)
        print("CLEARANCE mm min/max",pose,obj.name,{k:(round(a,2),round(b,2))
                                                   for k,(a,b) in limits.items()},flush=True)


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



def copy_main_legs(rig, pieces):
    """Legs as on the main site: from commit 5fe2b55 on, lower_skin/hip_fold left the trouser thighs only 40-62 %
    on UpLeg and the thigh caved in when the hip bent far (crouch, high ladder step). The main model
    (blender/out/ref_main/worker_main.glb = 33b8502:preview3/tex/worker.glb) has normal thighs, so its leg weights
    are copied as they are: trousers and body below the waist, both leg loops, the harness below the waist."""
    path = HERE/"out"/"ref_main"/"worker_main.glb"
    if not path.exists():  # blender/out is not in git: take the reference from the repository history
        import subprocess
        path.parent.mkdir(parents=True, exist_ok=True)
        data = subprocess.run(["git", "show", "33b8502:preview3/tex/worker.glb"], cwd=HERE.parent, capture_output=True).stdout
        if not data:
            raise RuntimeError("LEG COPY: reference model missing (git show 33b8502:preview3/tex/worker.glb failed); "
                               "without it the thighs cave in again")
        path.write_bytes(data)
        print("LEG COPY reference taken from git 33b8502", flush=True)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported = [o for o in bpy.data.objects if o not in before]
    ref = {o.name.split(".")[0]: o for o in imported if o.type == "MESH"}
    ref_rig = next((o for o in imported if o.type == "ARMATURE"), None)
    # align the reference rest pose to ours by the hip joints (the upright rest changed after 33b8502)
    def joints(arm):
        return [arm.matrix_world @ arm.data.bones[PREFIX+n].head_local for n in ("LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg")]
    shift = Vector((0, 0, 0))
    if ref_rig is not None and all(PREFIX+n in ref_rig.data.bones for n in ("LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg")):
        ours, theirs = joints(rig), joints(ref_rig)
        shift = sum((a - b for a, b in zip(ours[:2], theirs[:2])), Vector((0, 0, 0))) / 2
        residual = max((a - (b + shift)).length for a, b in zip(ours, theirs))
        print(f"LEG COPY alignment shift mm {tuple(round(1000*c, 2) for c in shift)} residual mm {1000*residual:.2f}", flush=True)
    def waist(z):  # 1 = copy fully (below 0.90 m), 0 = keep (above 0.95 m)
        return float(np.interp(z, (.90, .95), (1., 0.)))
    targets = (("worker_uniform", None), ("worker_body", None), ("gear_legloop_L", None), ("gear_legloop_R", None), ("gear_harness", None))
    for name, _ in targets:
        obj = next((o for o in pieces if o.name == name), None)
        src = ref.get(name)
        if obj is None or src is None:  # a skipped part would mix leg weights of two generations
            raise RuntimeError(f"LEG COPY {name} missing in {'our build' if obj is None else 'the reference'}")
        smesh = src.data
        smesh.calc_loop_triangles()
        sw = src.matrix_world
        spts = [sw @ v.co + shift for v in smesh.vertices]
        tris = [tuple(t.vertices) for t in smesh.loop_triangles]
        tree = BVHTree.FromPolygons(spts, tris, all_triangles=True)
        sgroups = {g.index: g.name for g in src.vertex_groups}
        loop = name.startswith("gear_legloop")
        ow = obj.matrix_world
        copied = kept = 0
        dists = []
        for v in obj.data.vertices:
            p = ow @ v.co
            k = 1. if loop else waist(p.z)
            if k <= 0:
                continue
            hit, _, index, dist = tree.find_nearest(p)
            if hit is None or dist > .030:
                kept += 1
                continue
            dists.append(dist)
            tri = [smesh.vertices[i] for i in tris[index]]
            uvw = barycentric_transform(hit, *(spts[u.index] for u in tri), Vector((1,0,0)), Vector((0,1,0)), Vector((0,0,1)))
            new = {}
            for u, w in zip(tri, uvw):
                for g in u.groups:
                    gname = sgroups.get(g.group, "")
                    if gname.startswith(PREFIX) and gname in rig.data.bones:
                        new[gname] = new.get(gname, 0) + max(0, w) * g.weight
            total = sum(new.values())
            if total <= 1e-9:
                kept += 1
                continue
            old = {obj.vertex_groups[g.group].name: g.weight for g in v.groups if obj.vertex_groups[g.group].name in rig.data.bones}
            otot = sum(old.values()) or 1
            mix = {n: k * new.get(n, 0) / total + (1 - k) * old.get(n, 0) / otot for n in set(new) | set(old)}
            top = sorted(mix.items(), key=lambda item: -item[1])[:4]
            ttot = sum(w for _, w in top)
            for n in old:
                obj.vertex_groups[n].remove([v.index])
            for n, w in top:
                if w > 0:
                    group = obj.vertex_groups.get(n) or obj.vertex_groups.new(name=n)
                    group.add([v.index], w / ttot, "REPLACE")
            copied += 1
        print(f"LEG COPY {name} vertices {copied} kept {kept} max distance mm {1000*max(dists, default=0):.2f} "
              f"mean {1000*(sum(dists)/len(dists) if dists else 0):.2f}", flush=True)
    for o in imported:
        bpy.data.objects.remove(o, do_unlink=True)


def export_worker(path, rig, pieces):
    allowed_path = HERE.parent / "preview3" / "tex" / "worker.glb"
    if path != allowed_path.resolve():
        raise ValueError(f"Export the worker only to {allowed_path}")
    materials = {m for obj in pieces for m in obj.data.materials if m}
    for mat in materials:
        for output in list(mat.node_tree.nodes):
            if output.type=="OUTPUT_MATERIAL" and output.target=="CYCLES":
                mat.node_tree.nodes.remove(output)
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
        export_try_sparse_sk=True, export_morph_normal=False,
        export_skins=True, export_animations=False, export_cameras=False,
        export_lights=False, export_yup=True, export_image_format="AUTO",
        export_image_quality=82, export_draco_mesh_compression_enable=True,
        export_draco_mesh_compression_level=7, export_draco_position_quantization=14,
        export_draco_normal_quantization=10, export_draco_texcoord_quantization=12,
        export_draco_generic_quantization=0)
    import json
    data=path.read_bytes()
    manifest=json.loads(data[20:20+int.from_bytes(data[12:16],"little")])
    print("MATERIAL SIDES", {m["name"]: m.get("doubleSided", False) for m in manifest["materials"]}, flush=True)
    print("MATERIAL ALPHA", {m["name"]: m.get("alphaMode","OPAQUE") for m in manifest["materials"]}, flush=True)
    print("MESH NODES", [n["name"] for n in manifest["nodes"] if "mesh" in n],flush=True)
    print("EXPORTED", path, len(data), flush=True)
    if path.stat().st_size > 2_300_000:
        raise ValueError("Worker GLB exceeds 2.3 MB")


def audit_underarm_pixels(rig, cam, directions, png):
    """Associate the rendered dark pixels with the first visible cloth polygon."""
    from bpy_extras.object_utils import world_to_camera_view
    jacket = bpy.data.objects["worker_uniform"]
    side = max(("LeftArm", "RightArm"), key=lambda s: directions[s].z if s in directions else -2)
    pivot = rig.data.bones[PREFIX+side].head_local
    panel = jacket.data.attributes["cloth_panel"].data
    patch = {p.index for p in jacket.data.polygons if panel[p.index].value in (1,2)
             and (p.center-pivot).length < .105 and p.center.z < pivot.z}
    graph = bpy.context.evaluated_depsgraph_get()
    posed = jacket.evaluated_get(graph)
    # Templates and temporarily hidden equipment can still be ray-cast in
    # the viewport. Build the depth test only from the rendered character.
    trees = []
    for obj in scn.objects:
        if obj.type != "MESH" or obj.hide_render or obj.find_armature() != rig:
            continue
        evaluated = obj.evaluated_get(graph)
        trees.append((obj, BVHTree.FromPolygons(
            [evaluated.matrix_world @ v.co for v in evaluated.data.vertices],
            [p.vertices[:] for p in evaluated.data.polygons])))
    ids = {i for f in patch for i in jacket.data.polygons[f].vertices}
    screen = [world_to_camera_view(scn,cam,posed.matrix_world @ posed.data.vertices[i].co) for i in ids]
    img = bpy.data.images.load(str(png),check_existing=False)
    try:
        w,h = img.size
        rgba = np.empty(w*h*4,dtype=np.float32)
        img.pixels.foreach_get(rgba)
        pixels = rgba.reshape(h,w,4)
        frame = cam.data.view_frame(scene=scn)
        x0,x1 = min(p.x for p in frame),max(p.x for p in frame)
        y0,y1 = min(p.y for p in frame),max(p.y for p in frame)
        direction = cam.matrix_world.to_quaternion() @ Vector((0,0,-1))
        counts = {}
        inside = 0
        for y in range(max(0,int(min(p.y for p in screen)*h)),min(h,math.ceil(max(p.y for p in screen)*h))):
            for x in range(max(0,int(min(p.x for p in screen)*w)),min(w,math.ceil(max(p.x for p in screen)*w))):
                origin = cam.matrix_world @ Vector((x0+(x+.5)*(x1-x0)/w,y0+(y+.5)*(y1-y0)/h,0))
                hits = [(distance,obj,normal,face) for obj,tree in trees
                        for _,normal,face,distance in [tree.ray_cast(origin,direction)] if face is not None]
                if not hits:
                    continue
                _,obj,normal,face = min(hits,key=lambda hit:hit[0])
                if obj == jacket and face in patch:
                    inside += normal.dot(direction)>0
                    if pixels[y,x,:3].mean()<.045:
                        counts[face] = counts.get(face,0)+1
        print("UNDERARM PIXELS",png.stem,"inside",inside,"dark linear RGB < .045 by polygon",counts,flush=True)
    finally:
        bpy.data.images.remove(img)


def render(out, rig, old, only=None, draft=False):
    out.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault("OPTIX_CACHE_PATH",str(HERE/"out"/"cycles_cache"))
    cam = driver.studio()
    bg=scn.world.node_tree.nodes["Background"]
    for link in list(bg.inputs["Color"].links):
        scn.world.node_tree.links.remove(link)
    bg.inputs["Color"].default_value=(.78,.78,.78,1)
    bg.inputs["Strength"].default_value=1
    old.users_collection[0].hide_render = True
    views = [(name+"_"+state,direction,(0,.89,0),1.98,(640,900))
             for name,direction in (("front",(0,0,1)),("left",(1,0,0)),
                                    ("back",(0,0,-1)),("three_quarter",(.74,.04,1)))
             for state in ("off","on")]
    views.extend([("neck_front_on",(0,0,1),(0,1.47,0),.29,(800,700)),
                  ("neck_three_quarter_on",(.74,0,1),(0,1.47,0),.29,(800,700)),
                  ("neck_side_on",(1,0,0),(0,1.47,0),.29,(800,700)),
                  ("neck_back_on",(0,0,-1),(0,1.47,0),.29,(800,700))])
    shoulder = rig.matrix_world @ rig.data.bones[PREFIX+"RightArm"].head_local
    shoulder_target = (shoulder.x, shoulder.z, -shoulder.y)
    right_side = math.copysign(1, shoulder.x)
    views.extend((f"shoulder_{name}_off", direction, shoulder_target, .35, (700,700))
                 for name,direction in (("front",(0,0,1)), ("side",(right_side,0,0)),
                                        ("back",(0,0,-1))))
    views.append(("shoulder_side_left_off", (-right_side,0,0),
                  (-shoulder.x,shoulder.z,-shoulder.y), .35, (700,700)))
    arm_poses=raised_arm_poses()
    pose_views={}
    for label in arm_poses:
        for suffix,angle in (("",(.58,.02,1)),("_front",(0,0,1)),("_side",(1,0,0)),("_back",(0,0,-1))):
            name="arm_up_"+label+suffix
            pose_views[name]=arm_poses[label]
            views.append((name,angle,(0,1.04,0),2.15,(640,900)))
    clips = clip_poses()
    clips["rest"] = {}
    hidden = set()
    closeups = set()
    for label, directions in clips.items():
        off = label in ("bend_103", "bend_117", "crouch_work", "ladder_knee")
        for view, direction in (("front",(0,0,1)), ("back",(0,0,-1)), ("side",(1,0,0))):
            if label=="rest" and view=="front":
                continue
            name = f"clip_{label}_{view}"
            pose_views[name] = directions
            views.append((name,direction,(0,.90,0),2.05,(640,900)))
            if off:
                hidden.add(name)
                if label in ("bend_103","ladder_knee") and view in ("back","side"):
                    pose_views[name+"_on"] = directions
                    views.append((name+"_on",direction,(0,.90,0),2.05,(640,900)))
        if label.startswith("bend_"):
            name = f"clip_{label}_blade"
            pose_views[name] = directions
            hidden.add(name)
            closeups.add(name)
            views.append((name,(.35,.55,-1),shoulder_target,.55,(700,700)))
    for name,direction,target,height,size in views:
        if only and name not in only and "worker_"+name not in only:
            continue
        if name in pose_views:
            apply_arm_pose(rig,pose_views[name])
        else:
            check_pose(rig,"rest")
        set_cloth_pose(rig,bpy.data.objects["worker_uniform"])
        for part in ("gear_harness","gear_legloop_L","gear_legloop_R"):
            bpy.data.objects[part].hide_render = name.endswith("_off") or name in hidden
        scn.cycles.samples = 4 if draft else 20
        cam.data.type = "ORTHO"
        if name in closeups:
            blade = rig.matrix_world @ (rig.pose.bones[PREFIX+"RightShoulder"].head.lerp(rig.pose.bones[PREFIX+"RightArm"].head,.7))
            target = (blade.x,blade.z-.04,-blade.y-.05)
        cam.location = gear.B(*target)+gear.B(*direction).normalized()*5
        cam.rotation_euler = (-gear.B(*direction)).to_track_quat("-Z","Y").to_euler()
        cam.data.ortho_scale = height*max(1,size[0]/size[1])
        if name in pose_views and name not in closeups:
            # A sideways reach can extend past the portrait frame. Centre
            # the projected garment and hands while retaining the standing scale.
            right=cam.rotation_euler.to_quaternion() @ Vector((1,0,0))
            graph=bpy.context.evaluated_depsgraph_get()
            projected=[]
            for part in ("worker_body","worker_uniform"):
                obj=bpy.data.objects[part].evaluated_get(graph)
                coords=np.empty(len(obj.data.vertices)*3,dtype=np.float32)
                obj.data.vertices.foreach_get("co",coords)
                projected.extend(coords.reshape(-1,3) @ np.array(right))
            lo,hi=min(projected),max(projected)
            cam.location+=right*((lo+hi)/2-cam.location.dot(right))
            cam.data.ortho_scale=max(cam.data.ortho_scale,(hi-lo+.12)*size[1]/size[0])
        scn.render.resolution_x,scn.render.resolution_y = size
        scn.render.resolution_percentage = 55 if draft else 100
        scn.render.filepath = str(out/((name if name in pose_views else "worker_"+name)+".png"))
        bpy.ops.render.render(write_still=True)
        if name in ("arm_up_up_160_back","arm_up_up_160_side","clip_reach_up_back","arm_up_ladder_up_back"):
            audit_underarm_pixels(rig,cam,pose_views[name],Path(scn.render.filepath))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--only",nargs="+")
    parser.add_argument("--draft",action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    if not (args.shots or args.export):
        parser.error("supply --shots and/or --export")
    rig, old, pieces = build_worker()
    if args.shots:
        render(args.shots.resolve(), rig, old, args.only, args.draft)
    if args.export:
        rig.location=(0,0,0)
        for bone in rig.pose.bones:
            bone.matrix_basis=Matrix.Identity(4)
        for obj in pieces:
            obj.hide_render=False
        bpy.context.view_layer.update()
        set_cloth_pose(rig,bpy.data.objects["worker_uniform"])
        export_worker(args.export.resolve(), rig, pieces)
