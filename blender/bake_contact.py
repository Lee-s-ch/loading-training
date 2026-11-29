"""Short-range cosine-weighted visibility for static meshes in Blender coordinates."""
import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def geometry_tree(objects):
    points, faces = [], []
    for obj in objects:
        offset = len(points)
        points.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
        faces.extend(tuple(offset + i for i in f.vertices) for f in obj.data.polygons)
    return BVHTree.FromPolygons(points, faces)


def hemisphere(count):
    rays = []
    for i in range(count):
        radius = math.sqrt((i + .5) / count)
        angle = i * 2.39996323
        rays.append(Vector((radius * math.cos(angle), radius * math.sin(angle),
                            math.sqrt(1 - radius * radius))))
    return rays


def visibility(tree, origin, directions, reach):
    blocked = 0
    for direction in directions:
        distance = tree.ray_cast(origin, direction, reach)[3]
        if distance is not None:
            blocked += (1 - distance / reach) ** 1.3
    return 1 - .8 * blocked / len(directions)


def bake_vertices(objects):
    tree = geometry_tree(objects)
    rays = hemisphere(20)
    for obj in objects:
        mesh = obj.data
        layer = mesh.color_attributes.active_color
        if layer is None:
            layer = mesh.color_attributes.new(name="Contact", type="BYTE_COLOR", domain="CORNER")
        cache, directions = {}, {}
        for face in mesh.polygons:
            normal = face.normal
            key = tuple(round(v, 3) for v in normal)
            if key not in directions:
                rotation = Vector((0, 0, 1)).rotation_difference(normal)
                directions[key] = [rotation @ r for r in rays]
            for i in face.loop_indices:
                vertex = mesh.vertices[mesh.loops[i].vertex_index]
                sample = (vertex.index, key)
                if sample not in cache:
                    # Nudge away from the shared edge, onto this face.
                    origin = vertex.co.lerp(face.center, .002) + normal * .006
                    cache[sample] = visibility(tree, origin, directions[key], 1.65)
                value = cache[sample]
                old = layer.data[i].color
                layer.data[i].color = tuple(c * value for c in old[:3]) + (1,) if layer.name == "Patina" else (value,value,value,1)
