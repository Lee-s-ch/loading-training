"""Pattern cutting and colour atlas for the fitted depot uniform (standing metres)."""
import heapq
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from build_driver import gear


def square_shoulders(*objects):
    def smooth(t):
        return t*t*(3-2*t)

    def falloff(value, low, peak, high):
        t = max(0., min((value-low)/(peak-low), (high-value)/(high-peak), 1.))
        return smooth(t)

    for obj in objects:
        for v in obj.data.vertices:
            x,y,z = v.co
            a = abs(x)
            v.co.z += .006 * falloff(a,.10,.17,.22) * falloff(z,1.38,1.45,1.50)
            if y < -.04:
                v.co.y += (.006 * falloff(a,.15,.19,.23) * falloff(z,1.28,1.37,1.46) *
                           smooth(min(1.,(-.04-y)/.025)))
        obj.data.update()


def smooth_uniform_normals(mesh):
    for face in mesh.polygons:
        face.use_smooth = True
    mesh.update()
    normals = np.array([normal.vector[:] for normal in mesh.vertex_normals])
    edges = np.array([edge.vertices[:] for edge in mesh.edges])
    first, second = np.concatenate((edges, edges[:,::-1])).T
    degree = np.bincount(first, minlength=len(normals))
    x,_,z = np.array([v.co[:] for v in mesh.vertices]).T
    a = abs(x)
    # Ease normals over the tight folds at the armscyes after reshaping the shoulders.
    blend = (.65*np.clip((a-.148)/.062,0,1)*np.clip((.33-a)/.075,0,1) *
             np.clip((z-1.20)/.105,0,1)*np.clip((1.48-z)/.075,0,1))[:,None]
    for _ in range(5):
        avg = np.zeros_like(normals)
        np.add.at(avg, first, normals[second])
        normals = normals*(1-blend) + avg/np.maximum(degree[:,None],1)*blend
        normals /= np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-9)
    mesh.normals_split_custom_set_from_vertices(normals.tolist())


def shape_cloth(suit):
    for v in suit.data.vertices:
        x, y, z = v.co
        a = abs(x)
        # Creases bunch against the knee and the vamp. Keep the hip fit for the leg loops.
        if z < .75:
            phase = 64*z + 12*x + 8*y
            ease = .005*math.exp(-((z-.48)/.085)**2) + .006*math.exp(-((z-.145)/.060)**2)
            v.co += v.normal * ease * math.sin(phase)
        if a < .209 and .84 < z < 1.00:
            angle = math.atan2(x, -y)
            hem = .855 + .003*math.cos(angle*2)
            gather = math.exp(-((z-hem-.039)/.044)**2)
            v.co += v.normal * gather * (.004 * min(1., max(0., (z-hem-.040)/.020)))
    suit.data.update()


def hem_rows(suit):
    """Cut through the shared hip shell, interpolating both UVs and skin weights."""
    mesh=suit.data
    mesh.calc_loop_triangles()
    original=len(mesh.loop_triangles)
    bm=bmesh.new()
    bm.from_mesh(mesh)
    def wave(p):
        return .003*math.cos(2*math.atan2(p.x,-p.y))
    for v in bm.verts:
        v.co.z-=wave(v.co)
    for z in (.853,.855,.895,.920):
        faces=[f for f in bm.faces if all(abs(v.co.x)<.232 for v in f.verts)
               and min(v.co.z for v in f.verts)<z<max(v.co.z for v in f.verts)]
        edges={e for f in faces for e in f.edges}
        geom=[*faces,*edges,*{v for e in edges for v in e.verts}]
        cut=bmesh.ops.bisect_plane(bm,geom=geom,dist=.000001,plane_co=(0,0,z),plane_no=(0,0,1))
        if z in (.855,.895):
            for v in cut["geom_cut"]:
                if isinstance(v,bmesh.types.BMVert):
                    v.co+=.0015*Vector((v.co.x,v.co.y,0)).normalized()
    for v in bm.verts:
        v.co.z+=wave(v.co)
    bm.to_mesh(mesh)
    bm.free()
    mesh.calc_loop_triangles()
    return len(mesh.loop_triangles)-original


def face_panels(bm, separates):
    pending = set(bm.faces)
    panels = []
    while pending:
        panel = [pending.pop()]
        for face in panel:
            for edge in face.edges:
                if not separates(edge):
                    for adjacent in edge.link_faces:
                        if adjacent in pending:
                            pending.remove(adjacent)
                            panel.append(adjacent)
        panels.append(panel)
    return sorted(panels, key=len, reverse=True)


def uv_cut(edge, uv):
    if not edge.is_manifold:
        return True
    a, b = edge.link_loops
    return ((a[uv].uv - b.link_loop_next[uv].uv).length > 1e-5 or
            (b[uv].uv - a.link_loop_next[uv].uv).length > 1e-5)


def garment_seams(mesh):
    """Use the source pattern for the armscyes, underarms and trouser inseams."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.verts.index_update()
    bm.faces.index_update()
    uv = bm.loops.layers.uv.active

    panels = face_panels(bm, lambda edge: uv_cut(edge, uv))
    if len(panels) != 6:
        raise ValueError(f"Expected six source workwear panels, found {len(panels)}")
    jacket, sleeves, collar = set(panels[1]), [set(p) for p in panels[3:5]], set(panels[5])
    trousers = [set(panels[i]) for i in (0, 2)]
    sleeve_faces = {f.index for panel in sleeves for f in panel}
    cuts = {e for e in bm.edges if e.is_manifold and uv_cut(e, uv)}
    for edge in bm.edges:
        edge.seam = False

    def vertices(edges):
        return {v for e in edges for v in e.verts}

    def path(start, stop, edges, error):
        """Trace a seam on existing edges, preferring those nearest its guide."""
        distances = {start: 0.}
        queue = [(0., start.index, start)]
        previous = {}
        while queue:
            cost, _, v = heapq.heappop(queue)
            if cost != distances[v]:
                continue
            if v == stop:
                break
            for edge in v.link_edges:
                if edge not in edges:
                    continue
                u = edge.other_vert(v)
                step = edge.calc_length() * (1 + 5e3 * error((v.co + u.co) * .5)**2)
                if cost + step < distances.get(u, math.inf):
                    distances[u] = cost + step
                    previous[u] = (v, edge)
                    heapq.heappush(queue, (cost + step, u.index, u))
        traced = []
        v = stop
        while v != start:
            if v not in previous:
                raise ValueError("Workwear seam guide is disconnected")
            v, edge = previous[v]
            edge.seam = True
            traced.append(edge)
        return traced

    def all_edges(faces):
        return {e for f in faces for e in f.edges}

    def ring(edges, cx, cy, height, height_window):
        edges = {e for e in edges if all(abs(v.co.z - height(v.co)) < height_window for v in e.verts)}
        angle = lambda p: math.atan2(p.x - cx, cy - p.y)

        def angle_error(p, target):
            return math.remainder(angle(p) - target, math.tau)

        anchors = [min(vertices(edges), key=lambda v:
                       (v.co.z - height(v.co))**2 + (.12 * angle_error(v.co, t))**2)
                   for t in (0, math.pi/2, math.pi, -math.pi/2)]
        ring_edges = []
        for i, start in enumerate(anchors):
            stop = anchors[(i+1) % 4]
            center = (i+.5) * math.pi/2
            segment = {e for e in edges if all(abs(angle_error(v.co, center)) < 1.16 for v in e.verts)}
            ring_edges.extend(path(start, stop, segment, lambda p: p.z - height(p)))
        return anchors, vertices(ring_edges)

    trunk_edges = all_edges(jacket | trousers[0] | trousers[1])
    jacket_edges = all_edges(jacket)
    neckline = {e for e in cuts if any(f in collar for f in e.link_faces)}
    for edge in neckline:
        edge.seam = True

    def hem(p):
        return .945 + .003 * math.cos(2 * math.atan2(p.x, -p.y))

    waist, waist_vertices = ring(trunk_edges, 0., 0., hem, .055)
    top, _ = ring(trunk_edges, 0., 0., lambda p: hem(p) + .029, .055)
    cuff_edges = []
    for sleeve in sleeves:
        sleeve_edges = all_edges(sleeve)
        armhole = {e for e in cuts if any(f in sleeve for f in e.link_faces)
                   and any(f in jacket for f in e.link_faces)}
        hole = vertices(armhole)
        upper = max(hole, key=lambda v: v.co.z)
        lower = min(hole, key=lambda v: v.co.z)
        sign = math.copysign(1., upper.co.x)
        side = 1 if sign > 0 else 3
        for edge in armhole:
            edge.seam = True

        # Shoulder and side paths terminate on the actual armscye edges.
        shoulder_y = upper.co.y
        neck = min((v for v in vertices(neckline) if sign*v.co.x > .035),
                   key=lambda v: abs(v.co.y - shoulder_y) - .20 * v.co.z)
        path(upper, neck, {e for e in jacket_edges if all(v.co.z > 1.38 and sign*v.co.x > .025 for v in e.verts)},
             lambda p: p.y - shoulder_y)
        path(lower, top[side], {e for e in trunk_edges if all(sign*v.co.x > .08 for v in e.verts)},
             lambda p: p.y - lower.co.y)

        sleeve_opening = vertices(e for e in sleeve_edges if e.is_boundary)
        cx = sum(v.co.x for v in sleeve_opening) / len(sleeve_opening)
        cy = sum(v.co.y for v in sleeve_opening) / len(sleeve_opening)
        cuff_edges.append([v.co[:] for v in sleeve_opening])
        def cuff_height(p):
            return .950 + .13 * (abs(p.x) - .27)

        _, cuff_vertices = ring(sleeve_edges, cx, cy, cuff_height, .045)
        underarm = (cuts & sleeve_edges) - armhole
        for edge in underarm:
            edge.seam = True
        # The underarm opening must also cut through the cuff strip.
        if not (vertices(underarm) & cuff_vertices):
            end = min(vertices(underarm), key=lambda v: abs(v.co.z - cuff_height(v.co)))
            path(end, min(cuff_vertices, key=lambda v: (v.co - end.co).length),
                 sleeve_edges, lambda p: p.x - end.co.x)

        pant = next(panel for panel in trousers if sign * sum(f.calc_center_median().x for f in panel) > 0)
        pant_edges = all_edges(pant)
        outside = max(vertices(e for e in pant_edges if e.is_boundary), key=lambda v: sign*v.co.x)
        path(waist[side], outside, {e for e in trunk_edges
                                  if all(sign*v.co.x > .055 and v.co.z < 1.00 for v in e.verts)},
             lambda p: p.y - outside.co.y)

    low_neck = min(vertices(e for e in jacket_edges if e.is_boundary), key=lambda v: v.co.z)
    for start, stop in ((low_neck, top[0]), (top[0], waist[0])):
        path(start, stop, {e for e in trunk_edges if all(v.co.y < -.06 and abs(v.co.x) < .07 for v in e.verts)},
             lambda p: p.x)

    # The source rise and inseams meet in the crotch. Trim the rise at the new waist.
    for edge in cuts:
        f, g = edge.link_faces
        if any(f in p and g in p for p in trousers) or (
                ((f in trousers[0] and g in trousers[1]) or (g in trousers[0] and f in trousers[1]))
                and all(v.co.z < hem(v.co) for v in edge.verts)):
            edge.seam = True
    for front in (True, False):
        rise = {v for v in vertices(e for e in bm.edges if e.seam and e in cuts)
                if (v.co.y < 0) == front and abs(v.co.x) < .02 and v.co.z < .96}
        if rise:
            start = max(rise, key=lambda v: v.co.z)
            target = min(waist_vertices, key=lambda v: (v.co - start.co).length)
            path(start, target, trunk_edges, lambda p: p.x)

    bm.to_mesh(mesh)
    bm.free()
    return sleeve_faces, np.vstack(cuff_edges)


def catmull_rom(controls, stations, samples):
    knots = np.vstack((2*controls[0]-controls[1], controls, 2*controls[-1]-controls[-2]))
    for time in samples:
        segment = np.clip(np.searchsorted(stations, time, side="right")-1, 0, len(controls)-2)
        t = (time-stations[segment]) / (stations[segment+1]-stations[segment])
        p, q, r, s = knots[segment:segment+4]
        yield q + .5*t*((r-p) + t*((2*p-5*q+4*r-s) + t*(3*q-3*r+s-p)))


def cross_section(vertices, indices, adjacency, start, point, axis, across):
    """Follow the triangles cut by a plane perpendicular to the guide."""
    distances = (vertices-point) @ axis
    previous = None
    triangle = start
    length = 0.
    yield length, point
    while length < .065:
        exits = []
        for j, k in zip(indices[triangle], np.roll(indices[triangle], -1)):
            edge = tuple(sorted((j,k)))
            if edge == previous or distances[j]*distances[k] > 0 or distances[j] == distances[k]:
                continue
            fraction = distances[j] / (distances[j]-distances[k])
            end = vertices[j] + fraction*(vertices[k]-vertices[j])
            exits.append(((end-point) @ across, edge, end))
        if not exits:
            break
        _, edge, end = max(exits, key=lambda exit: exit[0])
        length += np.linalg.norm(end-point)
        yield length, end
        point = end
        neighbors = adjacency[edge]
        if len(neighbors) != 2:
            break
        triangle = neighbors[1] if neighbors[0] == triangle else neighbors[0]
        previous = edge


def strip_widths(sections, outer, inner):
    widths = []
    for section, start, end in zip(sections, outer, inner):
        distance, coords = zip(*section)
        across = end-start
        projected = (coords-start) @ across
        width = across @ across
        stop = np.flatnonzero(projected >= width)
        if not len(stop):
            raise ValueError("Armhole cross section did not reach the inner rail")
        i = stop[0]
        widths.append(np.interp(width, projected[i-1:i+1], distance[i-1:i+1]))
    return np.array(widths)


def front_armholes(mesh, sleeve_faces):
    # Adjust the supplied guides within 15 mm so both mirrored rails snap to the torso.
    controls = np.array([
        (.23947, -.01344, 1.45506), (.24334, -.07195, 1.41015),
        (.22123, -.10522, 1.36259), (.20064, -.10273, 1.30687),
        (.18284, -.05937, 1.28368), (.18398, -.01981, 1.26234),
    ])
    mesh.calc_loop_triangles()
    triangles = list(mesh.loop_triangles)
    vertices = np.array([v.co[:] for v in mesh.vertices])
    indices = np.array([tri.vertices[:] for tri in triangles])
    surface = BVHTree.FromPolygons(vertices, indices, all_triangles=True)
    adjacency = {}
    for i, (a, b, c) in enumerate(indices):
        for edge in ((a,b), (b,c), (c,a)):
            adjacency.setdefault(tuple(sorted(edge)), []).append(i)
    samples = list(catmull_rom(controls, np.arange(len(controls)),
                               np.linspace(0, len(controls)-1, 40)))
    lines = []
    for sign, side in ((1, "Left"), (-1, "Right")):
        hits = [surface.find_nearest(Vector((sign*x,y,z))) for x,y,z in samples]
        if any(triangles[i].polygon_index in sleeve_faces for _,_,i,_ in hits):
            raise ValueError(f"{side} armhole guide snapped onto a sleeve")
        line = np.array([point[:] for point,_,_,_ in hits])
        print(f"BLUE ARMHOLE {side} S {tuple(line[0].round(5).tolist())} "
              f"A {tuple(line[-1].round(5).tolist())}", flush=True)
        tangent = np.array([line[min(i+3, len(line)-1)]-line[max(i-3, 0)] for i in range(len(line))])
        offsets = []
        sections = []
        previous = Vector((-sign,0,0))
        for (point, normal, triangle, _), axis in zip(hits, tangent):
            axis = Vector(axis)
            across = normal.cross(axis).normalized()
            if across.dot(previous) < 0:
                across.negate()
            previous = across
            sections.append(list(cross_section(vertices, indices, adjacency, triangle,
                                               np.array(point), np.array(axis), np.array(across))))
            distance, coords = zip(*sections[-1])
            offsets.append([np.interp(.035, distance, component) for component in np.array(coords).T])
        knots = np.r_[np.arange(0, len(line), 4), len(line)-1]
        inner = np.array(list(catmull_rom(np.array(offsets)[knots], knots, np.arange(len(line)))))
        # Limit interpolation overshoot on the cloth while keeping the
        # snapped knots fixed. Only the across-band spline tangents move.
        span = inner[knots]-line[knots]
        span /= np.linalg.norm(span, axis=1)[:,None]
        basis = np.zeros((len(line), len(knots)))
        for i, (start, end) in enumerate(zip(knots, knots[1:])):
            t = np.arange(end-start)/(end-start)
            basis[start:end,i] = (end-start)*t*(1-t)**2
            basis[start:end,i+1] = -(end-start)*t*t*(1-t)
        for _ in range(8):
            width = strip_widths(sections, line, inner)
            error = np.clip(width, .0322, .0378)-width
            outside = error != 0
            if not outside.any():
                break
            correction = np.linalg.lstsq(
                np.vstack((basis[outside], .25*np.eye(len(knots)))),
                np.r_[error[outside], np.zeros(len(knots))], rcond=None)[0]
            inner += basis @ (span*correction[:,None])
        width = strip_widths(sections, line, inner)
        print(f"BLUE BAND {side} width min/max: {1000*width.min():.2f}/"
              f"{1000*width.max():.2f} mm", flush=True)
        if width.min() < .032 or width.max() > .038:
            raise ValueError(f"{side} armhole band is outside 35 ± 3 mm")
        lines.append((line, inner))
    return lines


def panel_density(bm, uv):
    for panel in face_panels(bm, lambda edge: uv_cut(edge, uv)):
        uv_area = sum(abs(sum(loop[uv].uv.cross(loop.link_loop_next[uv].uv)
                              for loop in f.loops)) * .5 for f in panel)
        area = sum(f.calc_area() for f in panel)
        if area <= 1e-9:
            continue
        front = leg = 0.
        for face in panel:
            x,y,z = face.calc_center_median()
            if z>1.05 and y<-.04 and abs(x)<.17:
                front += face.calc_area()
            if z<.88:
                leg += face.calc_area()
        label = "jacket front" if front > .035 else "trouser leg" if leg > .035 else ""
        yield panel, 1024 * math.sqrt(uv_area / area), area, label


def unwrap(suit):
    bpy.ops.object.select_all(action="DESELECT")
    suit.select_set(True)
    bpy.context.view_layer.objects.active = suit
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=.004)
    bpy.ops.uv.average_islands_scale()
    bm = bmesh.from_edit_mesh(suit.data)
    uv = bm.loops.layers.uv.active
    charts = list(panel_density(bm, uv))
    leg_density = max(density for _, density, _, label in charts if label == "trouser leg")
    for panel, density, _, label in charts:
        if label == "jacket front" and density < leg_density:
            loops = [loop[uv] for face in panel for loop in face.loops]
            center = sum((loop.uv for loop in loops), Vector((0,0))) / len(loops)
            for loop in loops:
                loop.uv = center + (loop.uv-center) * (leg_density/density) * 1.001
    bmesh.update_edit_mesh(suit.data, loop_triangles=False, destructive=False)
    bpy.ops.uv.pack_islands(rotate=True, margin=.009, margin_method="FRACTION")
    bpy.ops.object.mode_set(mode="OBJECT")

    bm = bmesh.new()
    bm.from_mesh(suit.data)
    uv = bm.loops.layers.uv.active
    charts = list(panel_density(bm, uv))
    density = [d for _, d, area, _ in charts if area > .02]
    print(f"UNIFORM UV ISLANDS {len(charts)}; major panels {min(density):.1f}–"
          f"{max(density):.1f} px/m", flush=True)
    for label in ("jacket front","trouser leg"):
        print(f"UV DENSITY {label}: " + ", ".join(f"{d:.1f}" for _, d, _, kind in charts if kind == label)
              + " px/m", flush=True)
    # Calibrate the separate repeating UV layer to a 60 mm square per tile.
    twill = bm.loops.layers.uv.new("Twill")
    for panel, px_per_m, _, _ in charts:
        scale = 1024 / (.060 * px_per_m)
        for face in panel:
            for loop in face.loops:
                loop[twill].uv = loop[uv].uv * scale
    island_ids = np.empty(len(suit.data.polygons), np.int16)
    for island, (panel, _, _, _) in enumerate(charts):
        island_ids[[face.index for face in panel]] = island
    bm.to_mesh(suit.data)
    bm.free()
    return island_ids


def paint(suit):
    mesh = suit.data
    sleeve_faces, cuff_edges = garment_seams(mesh)
    bands = front_armholes(mesh, sleeve_faces)
    island_ids = unwrap(suit)
    mesh.calc_loop_triangles()
    positions = np.array([v.co[:] for v in mesh.vertices])
    size = 1024
    atlas = np.array([p.uv[:] for p in mesh.uv_layers.active.data])*size-.5
    samples = np.zeros((4,size,size,4),np.float32)
    coverage = np.zeros((4,size,size),bool)
    owner = np.full((size,size),-1,np.int16)
    offsets = np.array([[-.25,-.25],[.25,-.25],[-.25,.25],[.25,.25]])
    for tri in mesh.loop_triangles:
        loops = list(tri.loops)
        a,b,c = atlas[loops]
        lo = np.maximum(0,np.ceil(np.minimum(np.minimum(a,b),c)-.25).astype(int))
        hi = np.minimum(size-1,np.floor(np.maximum(np.maximum(a,b),c)+.25).astype(int))
        if np.any(hi<lo):
            continue
        yy,xx = np.mgrid[lo[1]:hi[1]+1,lo[0]:hi[0]+1]
        p,q = b-a,c-a
        det = p[0]*q[1]-p[1]*q[0]
        if abs(det)<1e-8:
            continue
        dx = xx[None] - a[0] + offsets[:,0,None,None]
        dy = yy[None] - a[1] + offsets[:,1,None,None]
        s = (dx*q[1]-dy*q[0])/det
        t = (dy*p[0]-dx*p[1])/det
        pick = (s>=0)&(t>=0)&(s+t<=1)
        sample,py,px = np.nonzero(pick)
        iy,ix = yy[py,px],xx[py,px]
        island = island_ids[tri.polygon_index]
        if np.any((owner[iy,ix] >= 0) & (owner[iy,ix] != island)):
            raise ValueError("Paint samples from different UV islands share a texel")
        owner[iy,ix] = island
        basis = np.stack((1-s[pick]-t[pick],s[pick],t[pick]),axis=1)
        samples[sample,iy,ix,:3] = basis @ positions[list(tri.vertices)]
        samples[sample,iy,ix,3] = tri.polygon_index in sleeve_faces
        coverage[sample,iy,ix] = True

    rgb = np.zeros((size,size,3),np.float32)
    regular_sleeve = np.ones((size,size),bool)
    any_sleeve = np.zeros((size,size),bool)
    for field, inside in zip(samples, coverage):
        colour, sleeve, regular = colour_field(field[inside], bands, cuff_edges)
        rgb[inside] += colour
        regular_sleeve[inside] &= regular
        any_sleeve[inside] |= sleeve
    count = coverage.sum(axis=0)
    inside = count > 0
    rgb[inside] /= count[inside,None]
    for label, mask in (("plain grey", inside & regular_sleeve), ("all zones", any_sleeve)):
        luma = rgb[mask] @ np.array([.2126,.7152,.0722])
        print(f"SLEEVE sRGB luma {label}: {luma.min():.2f}–{luma.max():.2f} / 255", flush=True)

    pixels = np.ones((size,size,4),np.float32)
    pixels[:,:,:3] = .27
    pixels[inside,:3] = rgb[inside] / 255
    pad_atlas(pixels, owner)
    img = image_from_pixels("Depot uniform twill", pixels)
    mat = gear.pm("Work blouson and trousers",0xffffff,.9)
    nt = mat.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    shader = nt.nodes["Principled BSDF"]
    nt.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
    twill = nt.nodes.new("ShaderNodeTexImage")
    twill.image = twill_normal()
    normal = nt.nodes.new("ShaderNodeNormalMap")
    normal.space = "TANGENT"
    normal.inputs["Strength"].default_value = .20
    normal.uv_map = "Twill"
    twill_uv = nt.nodes.new("ShaderNodeUVMap")
    twill_uv.uv_map = "Twill"
    nt.links.new(twill_uv.outputs["UV"], twill.inputs["Vector"])
    nt.links.new(twill.outputs["Color"], normal.inputs["Color"])
    nt.links.new(normal.outputs["Normal"], shader.inputs["Normal"])
    mesh.materials.clear()
    mesh.materials.append(mat)
    return bands


def colour_field(field, bands, cuff_edges):
    x,y,z,sleeve = field.T
    a = abs(x)
    sleeve = sleeve.astype(bool)
    hem = .855 + .003*np.cos(2*np.arctan2(x,-y))
    pants = (z<hem)&~sleeve
    front = y<-.025
    # Colours here are dye swatches in sRGB. the generated byte image stores the same sRGB bytes.
    rgb = np.tile([122.,125.,128.],(len(z),1))
    def ink(mask, color):
        rgb[mask] = color
    ink(pants,[36,38,43])
    cap = 1.408 + .45*(a-.20)
    sleeve_yoke = 1.352+.015*(1-np.minimum(a/.20,1)**2)+.006*(y>0)
    sleeve_cap = sleeve & (z>sleeve_yoke) & (z>cap)
    ink((~sleeve & (((y<0)&(z>1.360)) | ((y>0)&(z>1.330)))) | sleeve_cap,[60,64,69])
    ink((y>0)&~sleeve&(abs(z-1.330)<.0015),[182,185,185])
    collar = (a<.100)&(z>1.431+.40*a)
    ink(collar,[52,55,60])
    band = (z>=hem)&(z<hem+.040)&~sleeve
    ink(band&(abs(z-hem-.036)<.0015),[86,89,92])
    cuff = np.zeros(len(z), dtype=bool)
    for sign in (-1,1):
        edge = cuff_edges[cuff_edges[:,0]*sign>0]
        design = np.column_stack((edge[:,:2],np.ones(len(edge))))
        dx,dy,c = np.linalg.lstsq(design,edge[:,2],rcond=None)[0]
        height = (z-dx*x-dy*y-c)/math.sqrt(1+dx*dx+dy*dy)
        wrist = sleeve & (sign*x>0)
        cuff |= wrist & (height<.050)
        ink(wrist & (abs(height-.046)<.0015),[86,89,92])
    chest = front&(x>.037)&(x<.138)
    bottom = 1.266+.16*abs(x-.086)
    ink(chest&(z>bottom)&(z<1.354),[111,114,117])
    flap = 1.323+.14*abs(x-.086)
    ink(chest&(z>flap-.002)&(z<1.353),[56,60,65])
    ink(chest&((x-.087)**2+(z-1.337)**2<.005**2),[35,37,39])
    slit = a-(.105+.22*(z-.958))
    ink(front&(abs(slit)<.006)&(z>.953)&(z<1.085),[86,89,92])
    ink(front&(abs(slit)<.0018)&(z>.957)&(z<1.082),[46,49,51])
    zipline = front&~pants&(z<1.449)
    ink(zipline&(a<.0055),[46,49,52])
    ink(zipline&(a<.0017),[121,124,124])
    ink(zipline&(a<.0017)&(np.sin(1600*z)>0),[75,77,78])
    # Trouser welts and loop topstitching show just below the blouson.
    ink(pants & front & (abs(a-(.126+.30*(z-.85)))<.0028)&(z>.835),[20,21,22])
    loop = pants & (abs(a-.107)<.006)&(z>.908)&front
    ink(loop,[48,49,49])
    for outer, inner in bands:
        bounds = np.vstack((outer, inner))
        candidate = (~sleeve & (y<-.005) &
                     np.all(field[:,:3] >= bounds.min(axis=0)-.012, axis=1) &
                     np.all(field[:,:3] <= bounds.max(axis=0)+.012, axis=1))
        points = field[candidate,:3]
        across = inner-outer
        tangent = np.gradient(outer, axis=0)
        planes = tangent - across*(np.sum(tangent*across, axis=1) /
                                  np.sum(across*across, axis=1))[:,None]
        planes /= np.linalg.norm(planes, axis=1)[:,None]
        band = np.zeros(len(points), dtype=bool)
        start = (points-outer[0]) @ planes[0]
        for i in range(len(outer)-1):
            end = (points-outer[i+1]) @ planes[i+1]
            # Adjacent frames share the same crossbar plane, including the
            # two square end caps. Supersampling is done in the UV atlas.
            rows = np.flatnonzero((start >= 0) & (end < 0))
            f = (start[rows]/(start[rows]-end[rows]))[:,None]
            delta = points[rows] - (outer[i]+f*(outer[i+1]-outer[i]))
            span = across[i]+f*(across[i+1]-across[i])
            u = np.sum(delta*span, axis=1)/np.sum(span*span, axis=1)
            height = np.linalg.norm(delta-u[:,None]*span, axis=1)
            band[rows] |= (u >= 0) & (u <= 1) & (height < .022)
            start = end
        rgb[np.flatnonzero(candidate)[band]] = [42,85,200]
    return rgb, sleeve, sleeve & ~cuff & ~sleeve_cap


def pad_atlas(pixels, owner):
    """Dilate each island into its own eight-pixel gutter."""
    padded = np.pad(owner,8,constant_values=-1)
    colour = np.pad(pixels,((8,8),(8,8),(0,0)))
    height,width = owner.shape
    gutter = owner.copy()
    offsets = sorted((dx*dx+dy*dy,dy,dx) for dy in range(-8,9) for dx in range(-8,9)
                     if 0 < dx*dx+dy*dy <= 64)
    for _,dy,dx in offsets:
        window = np.s_[8+dy:8+dy+height,8+dx:8+dx+width]
        source = padded[window]
        if np.any((owner < 0) & (gutter >= 0) & (source >= 0) & (source != gutter)):
            raise ValueError("UV islands need more room for independent eight-pixel gutters")
        take = (gutter < 0) & (source >= 0)
        pixels[take] = colour[window][take]
        gutter[take] = source[take]


def image_from_pixels(name, pixels, colour_space="sRGB"):
    height,width = pixels.shape[:2]
    img = bpy.data.images.new(name,width,height,alpha=False)
    img.colorspace_settings.name = colour_space
    img.pixels.foreach_set(pixels.ravel())
    img.pack()
    return img


def twill_normal():
    y,x = np.mgrid[:512,:512] / 512
    # The 32:24 direction gives 40 ribs per 60 mm measured across the ribs.
    rib = np.cos(math.tau * (32*x + 24*y))
    normals = np.stack((.12*rib,.09*rib,np.ones_like(x)),axis=-1)
    pixels = np.ones((512,512,4),np.float32)
    pixels[:,:,:3] = .5 + .5 * normals / np.linalg.norm(normals,axis=-1,keepdims=True)
    return image_from_pixels("Depot uniform tangent twill",pixels,"Non-Color")
