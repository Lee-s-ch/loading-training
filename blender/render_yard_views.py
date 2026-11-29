"""Blender-only, asset inspection views using the simulator's parked coordinates."""
from pathlib import Path
import math
import bpy
from mathutils import Vector

root = Path(__file__).resolve().parents[1]
tex = root / "preview2" / "tex"
out = root / "blender" / "out" / "round5_shots"
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
def B(p):
    return Vector((p[0], -p[2], p[1]))

for asset in ("canopy", "bay", "equipment", "tanker", "worker"):
    bpy.ops.import_scene.gltf(filepath=str(tex / (asset + ".glb")))
obj = bpy.data.objects
for item in obj:
    if item.type=='MESH':
        item.rotation_mode='XYZ'
obj["roof_skin"].visible_shadow=False

def place(name, xyz):
    obj[name].location = B(xyz)
    return obj[name]

def copy(name, xyz):
    item = obj[name].copy()
    scene.collection.objects.link(item)
    item.location = B(xyz)
    return item

for name in ("bay_lite", "neighbour"):
    for k in range(-6, 7):
        if k:
            copy(name, (0, 0, 6.6*k))
    obj[name].hide_render = True
for x,z,k in [(-121,-48,1.04),(-145,-31,1.1),(-118,-71,.96),(110,43,1.06),(133,58,1.15),(114,69,.94)]:
    copy("storage_tank", (x,0,z)).scale *= k
obj["storage_tank"].hide_render = True
for z in (0,13.2):
    body = copy("tanker_body", (.6,0,z))
    body.scale.x = -1
    if z:
        for slot in body.material_slots:
            if slot.material.name.startswith("cab_paint"):
                cab=slot.material.copy()
                slot.link='OBJECT'
                slot.material=cab
                cab.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value=(.19,.27,.32,1)
    for x in (-4.7,-3.55,-2.4,3.9):
        for side in (-1,1):
            wheel = copy("tanker_wheel", (.6-x,.52,z+side))
            wheel.scale.x = -1
            wheel.rotation_euler.z = math.pi if side < 0 else 0
for name in ("tanker_body","tanker_wheel"):
    obj[name].hide_render = True

placements = {"touch_rod":(-4.2,.68,-3.1),"lower_lc":(1.3,1.5,-3.1),"upper_lc":(.8,4.55,.6),
    "vapour_port":(2.75,1.5,-1.24),"earth_socket":(-1.4,1.05,-1.29),"bypass_clamp":(-.32,1,-2.92),
    "rack_belt":(6.2,0,-3.05),"wheel_chock":(2.3,.12,-2.8),"valve_handle":(-.57,1.14,-1.36),
    "trolley":(6.8,5.34,-.3),"life_hook":(7.1,1.85,-1.25),"earth_plug":(-1.02,.98,-2.95),
    "breakaway_a":(-.4,1,-2.92),"breakaway_b":(-.32,1,-2.92),"worker_rig":(-3.3,0,-2.25),
    "fire_bottle":(4.6,0,-3.4)}
for name,xyz in placements.items():
    place(name,xyz)
obj["worker_rig"].rotation_euler.z = math.pi
# Parked upper arm uses the same two-link solution as updateArm.
j, d = B((.2,5.1,-3.55)), B((.2,5.01,-1.9))
v = d-j
a = math.atan2(v.z,-v.y)+math.acos((1.9**2+v.length_squared-1.8**2)/(3.8*v.length))
elbow = j + Vector((0,-1.9*math.cos(a),1.9*math.sin(a)))
for name,start,end in [("arm_inner",j,elbow),("arm_outer",elbow,d)]:
    item=obj[name]
    item.location=(start+end)*.5
    item.rotation_euler=(end-start).to_track_quat('Z','Y').to_euler()
    item.scale.z=(end-start).length
for name,pos in [("riser_swivel",j),("elbow_swivel",elbow),("end_swivel",d),
                 ("counterweight",j+(j-elbow).normalized()*.45)]:
    obj[name].location=pos
place("drop_pipe",(.2,4.53,-1.9))
place("arm_lever",(.34,5.07,-1.88))

top = ["upper_gear","upper_lc","arm_inner","arm_outer","drop_pipe","arm_lever","riser_swivel",
       "elbow_swivel","end_swivel","counterweight","truck_valves","valve_handle"]
bottom = ["bottom_gear","truck_ports","vapour_port","hose_coupling","vapour_coupling"]
def hose(name, points, radius, colour):
    curve = bpy.data.curves.new(name,'CURVE')
    curve.dimensions='3D'
    curve.bevel_depth=radius
    curve.bevel_resolution=2
    spline=curve.splines.new('BEZIER')
    spline.bezier_points.add(len(points)-1)
    for bp,xyz in zip(spline.bezier_points,points):
        bp.co=B(xyz)
        bp.handle_left_type=bp.handle_right_type='AUTO'
    item=bpy.data.objects.new(name,curve)
    scene.collection.objects.link(item)
    mat=bpy.data.materials.new(name)
    mat.use_nodes=True
    rubber=mat.node_tree.nodes["Principled BSDF"]
    rubber.inputs["Base Color"].default_value=(*colour,1)
    rubber.inputs["Roughness"].default_value=.72
    curve.materials.append(mat)
    bottom.append(name)
for i,x in enumerate((.5,1.9)):
    hose("Product hose "+str(i),[(x,4.4,-2.95),(x,2.7,-2.91),(x,1.7,-2.82),(x,1.3,-2.82)],.062,(.038,.044,.041))
    if i:
        bottom.append(copy("hose_coupling",(x,1.3,-2.82)).name)
    else:
        place("hose_coupling",(x,1.3,-2.82))
hose("Vapour hose",[(3.95,.3,-3.55),(3.95,1.6,-3.45),(3.72,2.07,-3.1),(3.82,1.6,-2.93),(3.82,1.2,-2.93)],.056,(.13,.16,.14))
place("vapour_coupling",(3.82,1.2,-2.93))
for name in ("vapour_port","earth_socket"):
    obj[name].rotation_euler.x=math.pi/2

# Project the same maps in site coordinates. UV origin matches the Three plane.
bpy.ops.mesh.primitive_plane_add(size=400)
floor=bpy.context.object
mat=bpy.data.materials.new("Yard")
mat.use_nodes=True
floor.data.materials.append(mat)
nodes=mat.node_tree.nodes
link=mat.node_tree.links.new
def projected(image, scale, offset, colour=False):
    mapping=nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value=scale
    mapping.inputs["Location"].default_value=offset
    link(nodes.new("ShaderNodeTexCoord").outputs["UV"],mapping.inputs[0])
    t=nodes.new("ShaderNodeTexImage")
    t.image=bpy.data.images.load(str(tex/image))
    if not colour:
        t.image.colorspace_settings.name="Non-Color"
    link(mapping.outputs[0],t.inputs[0])
    return t.outputs[0]
def multiply(a,b):
    mix=nodes.new("ShaderNodeMixRGB")
    mix.blend_type='MULTIPLY'
    mix.inputs[0].default_value=1
    link(a,mix.inputs[1])
    link(b,mix.inputs[2])
    return mix.outputs[0]
slab=projected("yard_slab.jpg",(400/6,400/6,1),(0,0,0),True)
macro=projected("yard_variation.jpg",(400/128,-400/128,1),(.5-200/128,.5+200/128,0))
base=multiply(slab,macro)
bs=nodes["Principled BSDF"]
link(base,bs.inputs["Base Color"])
bs.inputs["Roughness"].default_value=.94
# Mask off the repeated bay bake at the shed perimeter, matching its world-space footprint.
def rack_colour(material, base):
    nt=material.node_tree
    n=nt.nodes
    wire=nt.links.new
    geo=n.new("ShaderNodeNewGeometry")
    mapping=n.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value=(1/24,-1/6.6,1)
    mapping.inputs["Location"].default_value=(.5,4.95/6.6,0)
    wire(geo.outputs["Position"],mapping.inputs[0])
    t=n.new("ShaderNodeTexImage")
    t.image=bpy.data.images.load(str(tex/"rack_surface.jpg"),check_existing=True)
    t.image.colorspace_settings.name="Non-Color"
    wire(mapping.outputs[0],t.inputs[0])
    sep=n.new("ShaderNodeSeparateXYZ")
    wire(geo.outputs["Position"],sep.inputs[0])
    def within(axis,distance):
        absnode=n.new("ShaderNodeMath")
        absnode.operation="ABSOLUTE"
        wire(sep.outputs[axis],absnode.inputs[0])
        limit=n.new("ShaderNodeMath")
        limit.operation="LESS_THAN"
        wire(absnode.outputs[0],limit.inputs[0])
        limit.inputs[1].default_value=distance
        return limit.outputs[0]
    cover=n.new("ShaderNodeMath")
    cover.operation="MULTIPLY"
    wire(within("X",11),cover.inputs[0])
    wire(within("Y",42),cover.inputs[1])
    gain=n.new("ShaderNodeVectorMath")
    gain.operation="SCALE"
    wire(t.outputs[0],gain.inputs[0])
    gain.inputs["Scale"].default_value=1.32
    mix=n.new("ShaderNodeMixRGB")
    mix.blend_type="MULTIPLY"
    wire(cover.outputs[0],mix.inputs[0])
    if isinstance(base,tuple):
        mix.inputs[1].default_value=(*base,1)
    else:
        wire(base,mix.inputs[1])
    wire(gain.outputs[0],mix.inputs[2])
    wire(mix.outputs[0],n.get("Principled BSDF").inputs["Base Color"])
rack_colour(mat,base)
lane=bpy.data.materials["lane_concrete"]
lane_base=lane.node_tree.nodes["Principled BSDF"].inputs["Base Color"].links[0].from_socket
lane_mix=lane.node_tree.nodes.new("ShaderNodeMixRGB")
lane_mix.blend_type='MULTIPLY'
lane_mix.inputs[0].default_value=1
lane_mix.inputs[2].default_value=(.37,.38,.37,1)
lane.node_tree.links.new(lane_base,lane_mix.inputs[1])
rack_colour(lane,lane_mix.outputs[0])

oil=bpy.data.materials.new("Oil film")
oil.use_nodes=True
oil_bs=oil.node_tree.nodes["Principled BSDF"]
oil_bs.inputs["Base Color"].default_value=(.030,.026,.021,1)
oil_bs.inputs["Roughness"].default_value=.36
oil_map=oil.node_tree.nodes.new("ShaderNodeTexImage")
oil_map.image=bpy.data.images.load(str(tex/"oil_mask.jpg"))
oil_map.image.colorspace_settings.name="Non-Color"
oil.node_tree.links.new(oil_map.outputs[0],oil_bs.inputs["Alpha"])
for x,z,w,d,a in [(-3.76,-2.12,1.52,.98,.38),(-1.45,-2.61,.83,.55,-.78),(3.47,-.87,1.75,1.22,2.28)]:
    bpy.ops.mesh.primitive_plane_add(size=1,location=B((x,.046 if z < -1.5 else .012,z)))
    patch=bpy.context.object
    patch.scale=(w,d,1)
    patch.rotation_euler.z=a
    patch.data.materials.append(oil)

scene.world=bpy.data.worlds.new("Inspection studio")
scene.world.use_nodes=True
env=scene.world.node_tree.nodes.new("ShaderNodeTexEnvironment")
env.image=bpy.data.images.load(str(root/"blender/assets/overcast_industrial_courtyard_2k.hdr"))
scene.world.node_tree.links.new(env.outputs[0],scene.world.node_tree.nodes["Background"].inputs[0])
# Camera sees the display panorama while lighting keeps the inspection HDR.
world_tree=scene.world.node_tree
sky=world_tree.nodes.new("ShaderNodeTexEnvironment")
sky.image=bpy.data.images.load(str(tex/"sky_overcast.jpg"))
mix=world_tree.nodes.new("ShaderNodeMixRGB")
world_tree.links.new(world_tree.nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"],mix.inputs[0])
world_tree.links.new(env.outputs[0],mix.inputs[1])
world_tree.links.new(sky.outputs[0],mix.inputs[2])
world_tree.links.new(mix.outputs[0],world_tree.nodes["Background"].inputs[0])
scene.render.engine="CYCLES"
scene.cycles.samples=4
scene.cycles.use_denoising=True
scene.render.resolution_x,scene.render.resolution_y=960,540
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='JPEG'
scene.render.image_settings.quality=88
bpy.ops.object.camera_add()
cam=scene.camera=bpy.context.object
cam.data.clip_end=500
cam.data.lens=36/(2*math.tan(math.radians(21))*16/9)
views={
    "overview":((11.5,7.2,-11),(1,2.3,-.6)),
    "follow":((-6.2,2.65,-2.45),(-3.3,1.05,-2.25)),
    "island":((-.6,2.4,-2.1),(1.3,.20,-3.66)),
    "cart":((8.95,1.4,-2.62),(7.25,.60,-3.75)),
    "kerb_wear":((-6.74,2.23,-2.86),(-6.27,.17,-3.52)),
    "parked_stainless":((8.6,3.1,3.93),(1.7,1.9,6.6)),
    "work_bottom":((-.7,3.4,-3.5),(1.1,.9,-1.6))}
for name,(eye,target) in views.items():
    for key in top:
        obj[key].hide_render=name=="work_bottom"
    for key in bottom:
        obj[key].hide_render=name!="work_bottom"
    obj["roof_skin"].hide_render=name=="overview"
    cam.location=B(eye)
    cam.rotation_euler=(B(target)-cam.location).to_track_quat('-Z','Y').to_euler()
    scene.render.filepath=str(out/("blender_"+name+".jpg"))
    bpy.ops.render.render(write_still=True)

# Check the deployed product hoses in the same camera, retaining the stowed shot.
for i,(sx,x) in enumerate(((.5,.3),(1.9,1.8))):
    curve=obj["Product hose "+str(i)].data
    for bp,p in zip(curve.splines[0].bezier_points,[(sx,4.4,-2.95),(sx,2.4,-2.91),(x,.95,-1.84),(x,.95,-1.42)]):
        bp.co=B(p)
    curve.splines[0].bezier_points[-2].handle_right_type='VECTOR'
    curve.splines[0].bezier_points[-1].handle_left_type='VECTOR'
    name="hose_coupling" if i==0 else "hose_coupling.001"
    place(name,(x,.95,-1.42)).rotation_euler.x=-math.pi/2
place("vapour_coupling",(2.75,1.5,-1.36)).rotation_euler.x=-math.pi/2
points=obj["Vapour hose"].data.splines[0].bezier_points
points[-2].co=B((2.75,1.5,-1.78))
points[-1].co=B((2.75,1.5,-1.36))
points[-2].handle_right_type=points[-1].handle_left_type='VECTOR'
cam.location=B((1.10,1.30,-2.19))
cam.rotation_euler=(B((.36,.95,-1.50))-cam.location).to_track_quat('-Z','Y').to_euler()
scene.render.filepath=str(out/"blender_work_bottom_connected.jpg")
bpy.ops.render.render(write_still=True)
cam.location=B((3.33,1.91,-2.27))
cam.rotation_euler=(B((2.75,1.5,-1.48))-cam.location).to_track_quat('-Z','Y').to_euler()
scene.render.filepath=str(out/"blender_vapour_connected.jpg")
bpy.ops.render.render(write_still=True)
