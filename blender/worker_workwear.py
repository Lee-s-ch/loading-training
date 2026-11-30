"""Pattern cutting and colour atlas for the fitted depot uniform (standing metres)."""
import heapq
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from build_driver import gear


SHOULDER_BAND_RADIUS = .00875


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


def hem_rows(suit, anatomy):
    """Separate the two source patterns at the waistband and face the free hem."""
    mesh = suit.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    marker=bm.verts.layers.int.new("waist_sample")
    part = bm.faces.layers.int["cloth_panel"]
    shirt = [f for f in bm.faces if f[part] == 1]
    pants = [f for f in bm.faces if f[part] == 3]
    seam = [e for e in bm.edges if {f[part] for f in e.link_faces} == {1,3}]
    rim = [e for f in pants for e in f.edges if e.is_boundary and min(v.co.z for v in e.verts)>.93]
    seam_points = [v.co.copy() for e in (seam or rim) for v in e.verts]
    print("PATTERN panels, waist",len(shirt),len(pants),len(seam),len(rim),flush=True)
    if not shirt or not pants or not seam_points:
        raise ValueError("Missing shirt-to-trouser pattern seam")
    def tree(faces):
        return BVHTree.FromPolygons([v.co for v in bm.verts],
                                    [[v.index for v in f.verts] for f in faces])
    cloth = tree(shirt + pants)
    trousers = tree(pants)
    anatomy.data.calc_loop_triangles()
    arm_groups={g.index for g in anatomy.vertex_groups if any(k in g.name for k in ("Arm","Hand"))}
    arm_ids={v.index for v in anatomy.data.vertices if sum(g.weight for g in v.groups if g.group in arm_groups)>.5}
    body = BVHTree.FromPolygons([v.co for v in anatomy.data.vertices],
                                [t.vertices[:] for t in anatomy.data.loop_triangles if not any(i in arm_ids for i in t.vertices)],all_triangles=True)
    def radial(angle,z):
        u = Vector((math.sin(angle),-math.cos(angle),0))
        return Vector((0,0,z)),u
    def reach(tree,origin,u):
        hit = tree.ray_cast(origin,u,.36)[0]
        return (hit-origin).dot(u) if hit is not None else 0.
    def support(origin,u):
        return max(reach(body,origin,u),reach(trousers,origin,u))
    def clearance(q):
        return min(body.find_nearest(q)[3],trousers.find_nearest(q)[3])
    def offset(o,u,target):
        lo=support(o,u)
        hi=lo+.085
        for _ in range(12):
            mid=(lo+hi)*.5
            if clearance(o+u*mid)<target: lo=mid
            else: hi=mid
        return hi
    def measure(label,tree):
        for name,z in (("underarm",1.31),("chest",1.245),("waist",1.078),("hem top",1.007),("hem bottom",.967)):
            samples=[]
            for a in np.arange(72)*math.tau/72:
                o,u=radial(a,z)
                r=reach(tree,o,u)
                if r:
                    q=o+r*u
                    samples.append(1000*min(body.find_nearest(q)[3],trousers.find_nearest(q)[3]))
            if samples:
                print("EASE mm",label,name,np.round(np.percentile(samples,[0,50,100]),2),flush=True)
    measure("old",cloth)
    for a in (0,math.pi/2,math.pi, -math.pi/2):
        q=min(seam_points,key=lambda p:abs(math.remainder(math.atan2(p.x,-p.y)-a,math.tau)))
        old=.855+.003*math.cos(2*a)
        print("WAIST/HEM/OVERLAP mm angle",round(math.degrees(a)),"old",np.round([q.z*1000,old*1000,(q.z-old)*1000],1),
              "new",np.round([q.z*1000,(q.z-.040)*1000,40],1),flush=True)
    if seam:
        bmesh.ops.split_edges(bm,edges=seam)
    waist_angles=[math.atan2(q.x,-q.y) for q in seam_points]
    waist_z=[q.z for q in seam_points]
    boundary=[e for f in shirt for e in f.edges if e.is_boundary and all(v.co.z<1.06 for v in e.verts)]
    ids={tuple(q):i+1 for i,q in enumerate(sorted(set(tuple(p) for p in seam_points)))}
    pairs={v:ids[tuple(v.co)] for e in boundary for v in e.verts}
    for f in pants:
        for v in f.verts:
            if tuple(v.co) in ids: v[marker]=ids[tuple(v.co)]
    band_slot=len(mesh.materials)
    for name,color in (("Hem twill",0x7A7D80),("Hem topstitch",0x595D60),("Trouser waist",0x24262B)):
        mesh.materials.append(gear.pm(name,color,.9))
    for f in pants:
        if f.calc_center_median().z>.935:
            f.material_index=band_slot+2
    shirt_vertices={v for f in shirt for v in f.verts}
    for v in shirt_vertices:
        x,y,z=v.co
        if z>=1.32: continue
        a=math.atan2(x,-y)
        o,u=radial(a,z)
        radius=math.hypot(x,y)
        hem_base=support(*radial(a,.97))+.024
        waist,axis=radial(a,1.078)
        target=offset(waist,axis,.028)
        if z<1.078:
            target=float(np.interp(z,(1.005,1.078),(hem_base+.002,target)))
        mix=float(np.interp(z,(1.18,1.32),(1,0)))
        v.co=o+u*(radius+(target-radius)*mix)
    weights=bm.verts.layers.deform.active
    rails={}
    for v in {v for e in boundary for v in e.verts}:
        a=math.atan2(v.co.x,-v.co.y)
        top=float(np.interp(a,waist_angles,waist_z,period=math.tau))
        radius=max(support(*radial(a,top-d)) for d in (0,.02,.04))+.023
        axis=radial(a,top)[1]
        for d in (.003,.020,.040):
            o,_=radial(a,top-d)
            gap=clearance(o+axis*radius)
            if gap<.016: radius+=(.016-gap)*1.15
            if gap>.027: radius-=(gap-.027)
        v.co=radial(a,top)[0]+radial(a,top)[1]*(radius+.002)
        rails[v]=[v]
        for d,inset in ((.003,0),(.004,0),(.040,0),(.040,-.002)):
            q=bm.verts.new()
            for idx,w in v[weights].items():
                q[weights][idx]=w
            o,u=radial(a,top-d)
            q.co=o+u*(radius+inset)
            if d==.040 and inset==0: q[marker]=-pairs[v]
            rails[v].append(q)
    def girth(row):
        return sum((rails[e.verts[0]][row].co.to_2d()-rails[e.verts[1]][row].co.to_2d()).length for e in set(boundary))
    print("BLOUSING panel and band girth, difference mm",np.round([1000*girth(0),1000*girth(1),1000*(girth(0)-girth(1))],2),flush=True)
    for label,row in (("band top",1),("band bottom",3)):
        values=[1000*clearance(rail[row].co) for rail in rails.values()]
        print("BAND ease mm",label,np.round(np.percentile(values,[0,50,100]),2),flush=True)
    for e in set(boundary):
        loop=e.link_loops[0]
        a,b=rails[loop.vert],rails[loop.link_loop_next.vert]
        for j in range(4):
            f=bm.faces.new((b[j],a[j],a[j+1],b[j+1]))
            f[part]=1
            f.material_index=band_slot+(j==1)
            f.smooth=True
    bm.verts.index_update()
    measure("new",tree([f for f in bm.faces if f[part]==1]))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def standing_drape(jacket, anatomy):
    """Fit the front in the approved standing frame, after the rest-pose bake."""
    mesh=jacket.data
    mesh.calc_loop_triangles()
    labels=mesh.attributes["cloth_panel"].data
    points=[v.co.copy() for v in mesh.vertices]
    def panel_tree(panel):
        return BVHTree.FromPolygons(points,[t.vertices[:] for t in mesh.loop_triangles
                                    if labels[t.polygon_index].value==panel],all_triangles=True)
    pants=panel_tree(3)
    arm_groups={g.index for g in anatomy.vertex_groups if any(n in g.name for n in ("Arm","Hand"))}
    limb={v.index for v in anatomy.data.vertices if sum(w.weight for w in v.groups if w.group in arm_groups)>.5}
    body=BVHTree.FromPolygons([v.co for v in anatomy.data.vertices],
                              [f.vertices[:] for f in anatomy.data.polygons if limb.isdisjoint(f.vertices)])
    def gap(q):
        return min(tree.find_nearest(q)[3] for tree in (body,pants))
    def radius(axis,z,ease):
        o=Vector((0,0,z))
        hits=[tree.ray_cast(o,axis,.36)[0] for tree in (body,pants)]
        lo=max(((p-o).dot(axis) for p in hits if p is not None),default=.09)
        hi=lo+.08
        for _ in range(13):
            mid=(lo+hi)*.5
            if gap(o+mid*axis)<ease: lo=mid
            else: hi=mid
        return hi
    markers=mesh.attributes["waist_sample"].data
    rim=[points[i] for i,m in enumerate(markers) if m.value<0]
    angles=[math.atan2(p.x,-p.y) for p in rim]
    band_radius=[math.hypot(p.x,p.y) for p in rim]
    def band(a):
        return float(np.interp(a,angles,band_radius,period=math.tau))
    shirt={i for f in mesh.polygons if labels[f.index].value==1 and f.material_index==0 for i in f.vertices}
    for i in shirt:
        x,y,z=points[i]
        a=math.atan2(x,-y)
        base=float(np.interp(a,angles,[p.z+.040 for p in rim],period=math.tau))
        if z<=base+.002 or z>=1.29: continue
        axis=Vector((math.sin(a),-math.cos(a),0))
        waist=radius(axis,1.078,.029)
        chest=radius(axis,1.275,.016)
        target=np.interp(z,(base,1.078,1.275),(band(a)+.002,waist,chest))
        t=np.interp(z,(base,base+.015,1.21,1.29),(0,1,1,0))
        mesh.vertices[i].co+=axis*((target-math.hypot(x,y))*t)
    mesh.update()
    points[:]=[v.co.copy() for v in mesh.vertices]
    shell=panel_tree(1)
    for label,z in (("underarm",1.31),("chest",1.245),("waist",1.078)):
        distances=[]
        for a in np.arange(144)*math.tau/144:
            hit=shell.ray_cast(Vector((0,0,z)),Vector((math.sin(a),-math.cos(a),0)),.35)[0]
            if hit is not None: distances.append(1000*gap(hit))
        print("STANDING EASE mm",label,np.round(np.percentile(distances,[0,50,100]),2),flush=True)
    hem_slot=mesh.materials.find("Hem twill")
    band_ids={i for f in mesh.polygons if f.material_index==hem_slot for i in f.vertices}
    for label,rows in (("hem bottom",rim),("hem top",[points[i] for i in band_ids if
                       points[i].z>np.interp(math.atan2(points[i].x,-points[i].y),angles,[q.z for q in rim],period=math.tau)+.030])):
        print("STANDING EASE mm",label,np.round(np.percentile([1000*gap(q) for q in rows],[0,50,100]),2),flush=True)


def close_armholes(suit,rig):
    """Give each gusset a closed return so the sleeve can rotate over the yoke."""
    mesh=suit.data
    bm=bmesh.new()
    bm.from_mesh(mesh)
    part=bm.faces.layers.int["cloth_panel"]
    weights=bm.verts.layers.deform.active
    seam=[e for e in bm.edges if {f[part] for f in e.link_faces}=={1,2}]
    ends={tuple(v.co) for e in seam for v in e.verts}
    bmesh.ops.split_edges(bm,edges=seam)
    slot=len(mesh.materials)
    mesh.materials.append(gear.pm("Gusset twill",0x777A7D,.9))
    for sign in (-1,1):
        for layer in (1,2):
            edges=[e for e in bm.edges if e.is_boundary and e.link_faces[0][part]==layer
                   and all(tuple(v.co) in ends and sign*v.co.x>0 for v in e.verts)]
            if not edges: raise ValueError("Missing armscye edge")
            verts={v for e in edges for v in e.verts}
            centre=sum((v.co for v in verts),Vector())/len(verts)
            pivot=rig.data.bones["mixamorig:"+("LeftArm" if sign>0 else "RightArm")].head_local
            centre=pivot.copy()
            rails={v:[v] for v in verts}
            for v in verts:
                for t in (.33,.67):
                    p=v.co.lerp(centre,t)
                    p.x+=sign*.008*math.sin(t*math.pi)
                    q=bm.verts.new(p)
                    for idx,w in v[weights].items(): q[weights][idx]=w
                    rails[v].append(q)
            pole=bm.verts.new(centre)
            for idx,w in next(iter(verts))[weights].items(): pole[weights][idx]=w
            for e in edges:
                l=e.link_loops[0]
                a,b=rails[l.vert],rails[l.link_loop_next.vert]
                for face in ((b[0],a[0],a[1],b[1]),(b[1],a[1],a[2],b[2]),(b[2],a[2],pole)):
                    f=bm.faces.new(face)
                    f.material_index=slot
                    f[part]=layer
                    f.smooth=True
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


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

    collar_ids = {face.index for face in collar}
    waist_seam=[v.co.copy() for e in cuts if any(f in jacket for f in e.link_faces) and
                any(f in trousers[0] or f in trousers[1] for f in e.link_faces) for v in e.verts]
    waist_pattern=np.array([(math.atan2(q.x,-q.y),q.z) for q in waist_seam]).T
    jacket_ids = {f.index for f in jacket}
    panel_code = bm.faces.layers.int.new("cloth_panel")
    for f in bm.faces:
        f[panel_code] = 1 if f.index in jacket_ids else 2 if f.index in sleeve_faces else 3
    bm.to_mesh(mesh)
    bm.free()
    return sleeve_faces, np.vstack(cuff_edges), collar_ids, waist_pattern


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


def paint(suit, report_shoulder_symmetry, seams, island_ids):
    mesh = suit.data
    sleeve_faces, cuff_edges, collar_ids, waist_pattern = seams
    mesh.calc_loop_triangles()
    positions = np.array([v.co[:] for v in mesh.vertices])
    panels = mesh.attributes["cloth_panel"].data
    def armhole_curves(sign):
        edge_faces = {}
        for face in mesh.polygons:
            for edge in face.edge_keys:
                i, j = edge
                if (sign * positions[i, 0] > 0 and sign * positions[j, 0] > 0
                        and positions[i, 2] > 1.20 and positions[j, 2] > 1.20):
                    edge_faces.setdefault(edge, []).append(face.index in sleeve_faces)
        neighbours = {}
        for (i, j), sides in edge_faces.items():
            if len(sides) == 2 and sides[0] != sides[1]:
                neighbours.setdefault(i, []).append(j)
                neighbours.setdefault(j, []).append(i)
        ends = [i for i, adjacent in neighbours.items() if len(adjacent) == 1]
        if not neighbours or len(ends) not in (0, 2) or any(
            len(adjacent) > 2 for adjacent in neighbours.values()
        ):
            raise ValueError("Expected one unbranched upper armhole chain")
        closed = not ends
        start = min(ends or neighbours.keys())
        chain = [start]
        previous = None
        while True:
            following = next((j for j in sorted(neighbours[chain[-1]]) if j != previous), None)
            if following is None or following == start:
                break
            previous = chain[-1]
            chain.append(following)
        if len(chain) != len(neighbours):
            raise ValueError("Upper armhole has more than one chain")
        seam_points = positions[chain + [start] if closed else chain]
        arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(seam_points, axis=0), axis=1))]
        steps = math.ceil(arc[-1] / .002)
        stations = np.linspace(0, arc[-1], steps if closed else steps + 1, endpoint=not closed)
        armhole = np.column_stack([np.interp(stations, arc, axis) for axis in seam_points.T])
        def smooth_curve(values, passes):
            for _ in range(passes):
                if closed:
                    values = np.mean([np.roll(values, i, axis=0) for i in range(-7, 8)], axis=0)
                else:
                    values = np.array([values[max(0, i-7):i+8].mean(axis=0)
                                       for i in range(len(values))])
            return values

        def unit(vectors):
            return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

        armhole = smooth_curve(armhole, 6)
        jacket_ids = sorted({i for face in mesh.polygons if panels[face.index].value in (1, 2)
                             for i in face.vertices})
        jacket_positions = positions[jacket_ids]
        jacket_normals = np.array([mesh.vertices[i].normal[:] for i in jacket_ids])
        normals = []
        for point in armhole:
            distance_sq = np.sum((jacket_positions - point)**2, axis=1)
            nearby = distance_sq <= .015**2
            normals.append(jacket_normals[nearby].mean(axis=0) if nearby.any()
                           else jacket_normals[distance_sq.argmin()])
        tangents = unit(np.roll(armhole, -1, axis=0) - np.roll(armhole, 1, axis=0)
                        if closed else np.gradient(armhole, axis=0))
        sleeve_side = unit(np.cross(tangents, normals))
        sleeve_side[sign * sleeve_side[:, 0] < 0] *= -1
        mid_curve = armhole + SHOULDER_BAND_RADIUS * unit(smooth_curve(sleeve_side, 4))
        if closed:
            armhole = np.vstack((armhole, armhole[0]))
            mid_curve = np.vstack((mid_curve, mid_curve[0]))
        return armhole, mid_curve

    curves = {sign: armhole_curves(sign) for sign in (1, -1)}
    mids = {sign: mid for sign, (_, mid) in curves.items()}
    size = 1024
    atlas = np.array([p.uv[:] for p in mesh.uv_layers.active.data])*size-.5
    samples = np.zeros((4,size,size,4),np.float32)
    sample_area = np.zeros((4,size,size),np.float32)
    coverage = np.zeros((4,size,size),bool)
    owner = np.full((size,size),-1,np.int16)
    offsets = np.array([[-.25,-.25],[.25,-.25],[-.25,.25],[.25,.25]])
    world_transform = np.array(suit.matrix_world.to_3x3())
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
        triangle = positions[list(tri.vertices)]
        samples[sample,iy,ix,:3] = basis @ triangle
        samples[sample,iy,ix,3] = panels[tri.polygon_index].value
        world_edges = (triangle[1:] - triangle[0]) @ world_transform.T
        # UV coordinates are already in texel units, with four samples per texel.
        sample_area[sample,iy,ix] = np.linalg.norm(np.cross(*world_edges)) / (4 * abs(det))
        coverage[sample,iy,ix] = True

    rgb = np.zeros((size,size,3),np.float32)
    regular_sleeve = np.ones((size,size),bool)
    any_sleeve = np.zeros((size,size),bool)
    blue_points = []
    blue_areas = []
    for field, inside, areas in zip(samples, coverage, sample_area):
        covered = field[inside]
        colour, sleeve, regular, blue = colour_field(
            covered, cuff_edges, waist_pattern, mids)
        rgb[inside] += colour
        regular_sleeve[inside] &= regular
        any_sleeve[inside] |= sleeve
        blue_points.append(covered[blue, :3])
        blue_areas.append(areas[inside][blue])
    points = np.concatenate(blue_points)
    areas = np.concatenate(blue_areas)
    right_mask, left_mask = points[:, 0] > 0, points[:, 0] < 0
    right, left = points[right_mask], points[left_mask]
    print(f"BAND texels R {len(right)} L {len(left)}", flush=True)
    if not len(right) or not len(left):
        raise ValueError("Expected blue samples on both shoulders")
    ar, al = (areas[mask].sum(dtype=np.float64) for mask in (right_mask, left_mask))
    print(f"BAND area R {ar:.8f} L {al:.8f} m² difference {200*abs(ar-al)/(ar+al):.3f} %", flush=True)
    report_shoulder_symmetry(mesh, positions, panels, right, left)
    for sign, label, blue_side in ((1, "R", right), (-1, "L", left)):
        curve = curves[sign][0]
        _, y, z = blue_side.T
        clearance = (z - shoulder_seam(y)) / np.hypot(1, np.where(abs(y) < .045, 1/3, 0))
        widths = 1000 * distance_to_curve(blue_side[clearance > .003], curve)
        print(f"BAND side {label} width p0.5 / p50 / p99.5 mm", np.round(np.percentile(widths, [.5, 50, 99.5]), 3), flush=True)
        active = curve[curve[:, 2] >= shoulder_seam(curve[:, 1])]
        gaps = [np.linalg.norm(blue_side - point, axis=1).min() for point in active]
        print(f"BAND side {label} seam gap mm {1000*np.percentile(gaps, 95):.3f}", flush=True)
        print(f"BAND ends z front/back {label} {z[y < 0].min():.6f} {z[y > 0].min():.6f}", flush=True)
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
    # The replacement collar has its own facing. Remove the old folded
    # pattern at its original seam so its free points cannot protrude.
    bm=bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.delete(bm,geom=[f for f in bm.faces if f.index in collar_ids],context="FACES")
    bm.to_mesh(mesh)
    bm.free()


def shoulder_seam(y):
    return np.interp(y, (-.045, .045), (1.360, 1.330))


def distance_to_curve(points, curve):
    segments = np.diff(curve, axis=0)
    length_sq = np.einsum("ij,ij->i", segments, segments)
    distances = np.empty(len(points))
    for start in range(0, len(points), 4096):
        rows = slice(start, start+4096)
        delta = points[rows, None, :] - curve[:-1]
        fraction = np.einsum("ijk,jk->ij", delta, segments) / length_sq
        np.clip(fraction, 0, 1, out=fraction)
        delta -= fraction[..., None] * segments
        distance_sq = np.einsum("ijk,ijk->ij", delta, delta)
        distances[rows] = np.sqrt(distance_sq.min(axis=1))
    return distances


def colour_field(field, cuff_edges, waist_pattern, mids):
    x,y,z,panel = field.T
    a = abs(x)
    sleeve = panel == 2
    jacket = (panel == 1) | (panel == 2)
    hem = .969 + .003*np.cos(2*np.arctan2(x,-y))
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
    seam = shoulder_seam(y)
    ink((~sleeve & (z>seam)) | sleeve_cap,[60,64,69])
    distance = np.full(len(z), np.inf)
    for sign, mid in mids.items():
        cand = jacket & (z > seam) & (sign*x > (sign*mid[:, 0]).min() - SHOULDER_BAND_RADIUS)
        distance[cand] = distance_to_curve(field[cand, :3], mid)
    blue = jacket & (z > seam) & (distance < SHOULDER_BAND_RADIUS)
    ink((y>0)&~sleeve&(abs(z-1.330)<.0015),[182,185,185])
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
    pocket_z=z-np.interp(np.arctan2(x,-y),*waist_pattern,period=math.tau)-.040
    slit = a-(.105+.22*pocket_z)
    ink(front&(abs(slit)<.006)&(pocket_z>0)&(pocket_z<.126),[86,89,92])
    ink(front&(abs(slit)<.0018)&(pocket_z>.003)&(pocket_z<.123),[46,49,51])
    zipline = front&~pants&(z<1.449)
    ink(zipline&(a<.0055),[46,49,52])
    ink(zipline&(a<.0017),[121,124,124])
    ink(zipline&(a<.0017)&(np.sin(1600*z)>0),[75,77,78])
    # Trouser welts and loop topstitching show just below the blouson.
    ink(pants & front & (abs(a-(.126+.30*(z-.85)))<.0028)&(z>.835),[20,21,22])
    loop = pants & (abs(a-.107)<.006)&(z>.908)&front
    ink(loop,[48,49,49])
    ink(blue, [31, 79, 184])
    return rgb, sleeve, sleeve & ~cuff & ~sleeve_cap & ~blue, blue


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
