"""Small PBR mesh library for the preview GLBs. Dimensions and pivots use Three.js metres."""
import argparse
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector


def B(p):
    return Vector((p[0], -p[2], p[1]))


bpy.ops.wm.read_factory_settings(use_empty=True)
materials = {}


def material(name, rgb, rough, metal=0, glow=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bs = m.node_tree.nodes["Principled BSDF"]
    color = [int(rgb[i:i+2], 16) / 255 for i in (0, 2, 4)]
    color = [c / 12.92 if c <= .04045 else ((c+.055)/1.055)**2.4 for c in color] + [1]
    bs.inputs["Base Color"].default_value = color
    bs.inputs["Metallic"].default_value = metal
    bs.inputs["Roughness"].default_value = rough
    if glow:
        bs.inputs["Emission Color"].default_value = color
        bs.inputs["Emission Strength"].default_value = glow
    materials[name] = m


for spec in [
    ("zinc", "a5aeac", .46, .66), ("steel", "606c70", .49, .56),
    ("alloy", "cbd2d0", .32, .76), ("white", "e2e4de", .48, .25),
    ("yellow", "e6b825", .45, .19), ("red", "b83730", .38, .22),
    ("black", "303536", .72, .06), ("cabinet", "9aabaa", .47, .32),
    ("brass", "ab8953", .38, .66), ("green", "29835e", .48, .13),
    ("orange", "dc591e", .56), ("lamp", "fff6df", .32, .04, 1.2),
    ("blue", "647f93", .46, .29)]:
    material(*spec)


class Part:
    """Bake primitive transforms into one mesh with its origin at the attachment pivot."""
    def __init__(self, name):
        self.name = name
        self.bm = bmesh.new()
        self.slots = []

    def finish(self, verts, mat):
        if mat not in self.slots:
            self.slots.append(mat)
        idx = self.slots.index(mat)
        for v in verts:
            for face in v.link_faces:
                face.material_index = idx

    def box(self, p, size, mat, bevel=.007, tilt=0, yaw=0):
        bm = self.bm
        vs = bmesh.ops.create_cube(bm, size=1)["verts"]
        rot = Matrix.Rotation(yaw, 3, 'Z') @ Matrix.Rotation(-tilt, 3, 'Y')
        for v in vs:
            v.co = B(p) + rot @ Vector((v.co.x*size[0], v.co.y*size[2], v.co.z*size[1]))
        self.finish(vs, mat)
        if bevel:
            edges = {e for v in vs for e in v.link_edges}
            bmesh.ops.bevel(bm, geom=list(edges), offset=min(bevel, min(size)*.24),
                            segments=1, affect='EDGES', material=self.slots.index(mat))

    def tube(self, a, b, r, mat, r2=None, n=16):
        start, end = B(a), B(b)
        axis = end-start
        xf = Matrix.Translation((start+end)/2) @ axis.to_track_quat('Z','Y').to_matrix().to_4x4()
        vs = bmesh.ops.create_cone(self.bm, cap_ends=True, segments=n, radius1=r,
                radius2=r if r2 is None else r2, depth=axis.length, matrix=xf)["verts"]
        self.finish(vs, mat)
        for v in vs:
            for f in v.link_faces:
                f.smooth = len(f.verts) == 4 and n > 8

    def cyl(self, p, r, h, mat, axis=1, **kwargs):
        a, b = list(p), list(p)
        a[axis] -= h/2
        b[axis] += h/2
        self.tube(a, b, r, mat, **kwargs)

    def ball(self, p, scale, mat):
        vs = bmesh.ops.create_uvsphere(self.bm, u_segments=16, v_segments=10, radius=1)["verts"]
        for v in vs:
            v.co = B(p) + Vector((v.co.x*scale[0], v.co.y*scale[2], v.co.z*scale[1]))
            for f in v.link_faces:
                f.smooth = True
        self.finish(vs, mat)

    def object(self):
        mesh = bpy.data.meshes.new(self.name)
        for m in self.slots:
            mesh.materials.append(materials[m])
        self.bm.to_mesh(mesh)
        self.bm.free()
        o = bpy.data.objects.new(self.name, mesh)
        bpy.context.scene.collection.objects.link(o)
        return o


def output(parts, camera, target, width, stage=None, weather=False):
    parser = argparse.ArgumentParser()
    parser.add_argument('--export')
    parser.add_argument('--shots')
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    objects = {p.name: p.object() for p in parts}
    if weather:
        # Corner colours retain sharp contact gradients across floor plates and fittings.
        for name,obj in objects.items():
            mesh = obj.data
            layer = mesh.color_attributes.new(name="Patina",type="BYTE_COLOR",domain="CORNER")
            for face in mesh.polygons:
                underside = max(0,-face.normal.z)
                for i in face.loop_indices:
                    x,y,z = mesh.vertices[mesh.loops[i].vertex_index].co
                    base = math.exp(-abs(z-.16)*3.8) if name in ("island_gear","canopy","neighbour") else 0
                    streak = .5+.5*math.sin(x*27+y*19)
                    grime = .13*underside + base*(.19+.19*streak)
                    layer.data[i].color = (1-grime*.81,1-grime*.96,1-grime,1)
        from bake_contact import bake_vertices
        for group in [("canopy", "roof_skin"), ("neighbour",), ("island_gear", "upper_gear"),
                      ("bottom_gear",), ("lower_lc",), ("upper_lc",)]:
            if all(key in objects for key in group):
                bake_vertices([objects[key] for key in group])
    if args.export:
        bpy.ops.export_scene.gltf(filepath=os.path.abspath(args.export), export_format='GLB',
            export_draco_mesh_compression_enable=True, export_draco_mesh_compression_level=7,
            export_vertex_color="ACTIVE" if weather else "MATERIAL",
            export_draco_position_quantization=14, export_draco_normal_quantization=10)
    if args.shots:
        if stage:
            stage(objects)
        sc = bpy.context.scene
        sc.render.engine = 'CYCLES'
        sc.cycles.samples = 2
        sc.cycles.use_denoising = True
        sc.world = bpy.data.worlds.new("Overcast")
        sc.world.color = (.54,.54,.54)
        bpy.ops.object.light_add(type='SUN')
        bpy.context.object.rotation_euler = (.52,-.55,-.3)
        bpy.context.object.data.energy = 3
        bpy.ops.object.camera_add(location=B(camera))
        cam = bpy.context.object
        cam.rotation_euler = (B(target)-cam.location).to_track_quat('-Z','Y').to_euler()
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = width
        sc.camera = cam
        sc.render.resolution_x, sc.render.resolution_y = 960, 540
        sc.render.resolution_percentage = 100
        os.makedirs(args.shots, exist_ok=True)
        sc.render.filepath = os.path.abspath(os.path.join(args.shots, parts[0].name+'.png'))
        bpy.ops.render.render(write_still=True)
