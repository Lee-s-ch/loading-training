"""Tailor the hi-vis panels to the standing jacket in metre coordinates."""
import math
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def tailor(rig, jacket, torso_triangles, harness, gear, skin_from_suit):
    points = [v.co.copy() for v in jacket.data.vertices]
    support = BVHTree.FromPolygons(points, torso_triangles, all_triangles=True)
    orange = gear.M["vest"]
    tape = gear.pm("Silver grey reflective textile", 0xbec3c5, .36, .15)
    binding = gear.M["vest_edge"]
    zipper = gear.M["zip"]
    materials = [orange, tape, binding, zipper]
    verts, faces, slots, texcoords = [], [], [], []

    def panel(side, front, u, h, extra=0):
        # Four quarters, meeting across each shoulder and down the side seams.
        angle = .012 + u * (math.pi / 2 - .012)
        hem = 1.008 + .003 * math.cos(3 * angle)
        underarm = 1.265
        v = min(1,max(0,(h-underarm)/.215))
        ease = v*v*(3-2*v)
        radial = Vector((side*math.sin(angle),front*math.cos(angle),0))
        z = min(h, underarm) + (hem-1.008)*max(0,(underarm-h)/.257)
        origin = Vector((0, .002, z))
        def trace(origin, axis):
            loc = support.ray_cast(origin+axis*.48,-axis,.51)[0]
            return loc if loc is not None else support.find_nearest(origin+axis*.14)[0]
        loc=trace(origin,radial)
        axis=radial
        if v>0:
            # Cut the armscye inwards before climbing the shoulder. Sagittal
            # rays stay on the chest and never jump across the armpit to a sleeve.
            inner = .083 * (ease if front<0 else max(0,(v-.62)/.38)**1.3)
            x = abs(loc.x)*(1-ease) + inner + .078*u*ease
            x -= .037*u*u*math.sin(math.pi*v)**.8
            def sample(x,angle):
                axis=Vector((0,front*math.cos(angle),math.sin(angle)))
                return trace(Vector((side*x,.002,underarm)),axis),axis
            angle=v*math.pi/2
            q,axis=sample(x,angle)
            # Measure on the supported panel. The shoulder moves laterally and
            # the lower back cut follows the sagittal surface around the yoke.
            fade=max(0,1-u/.85)**2
            onset=.62 if front>0 else .32
            lateral=min(1,max(0,(v-onset)/(1-onset))) if front>0 else 1.
            sagittal=math.sqrt(1-lateral*lateral)
            amount=.015*fade*min(1,v/onset)
            if amount>.00001:
                origin=q.copy()
                low,high=0,.045
                for _ in range(10):
                    shift=(low+high)/2
                    xx=x+lateral*shift
                    aa=max(.0001,angle-sagittal*shift/.16)
                    q,axis=sample(xx,aa)
                    if (q-origin).length<amount:
                        low=shift
                    else:
                        high=shift
                if front>0 and sagittal>0:
                    target=q.z-.010*fade*sagittal*min(1,v/onset)
                    low,high=.0001,aa
                    for _ in range(10):
                        mid=(low+high)/2
                        q,axis=sample(xx,mid)
                        if q.z<target:
                            low=mid
                        else:
                            high=mid
            blend=min(1,v/.14)
            loc=loc.lerp(q,blend)
            axis=radial.lerp(axis,blend).normalized()
        fold = .0018*(1+math.sin(11*angle + 21*h + .65*math.sin(28*h)))
        return loc + axis*(.0048+fold+extra)

    def grid(fn, us, hs, material, reverse=False):
        start = len(verts)
        for h in hs:
            for u in us:
                verts.append(fn(u,h))
                texcoords.append((u*14,h*55))
        for j in range(len(hs)-1):
            for i in range(len(us)-1):
                a = start+j*len(us)+i
                face = (a,a+1,a+1+len(us),a+len(us))
                faces.append(face[::-1] if reverse else face)
                slots.append(material(u=(us[i]+us[i+1])/2,h=(hs[j]+hs[j+1])/2))

    def levels(a,b,n):
        return [a+(b-a)*i/n for i in range(n+1)]

    heights=sorted(set(levels(1.008,1.265,9)+levels(1.265,1.48,12)
                       +[1.015,1.064,1.103,1.163,1.202]))
    widths=sorted(set(levels(0,1,14)+[.018,.30,.59]))
    for side in (-1,1):
        for front in (-1,1):
            rev = side*front>0
            def point(u,h,extra=0):
                # Back quarters share their centre seam below the neck.
                p = panel(side,front,u,h,extra)
                if front==1 and u==0 and h<=1.265:
                    p.x=0
                return p
            def cloth(u,h):
                if front<0 and u<.018:
                    return 3
                if h<1.015:
                    return 2
                if 1.064<h<1.103 or 1.163<h<1.202 or (h>1.202 and .30<u<.59):
                    return 1
                return 0
            pocket = side==1 and front==-1
            panel_us, panel_hs = widths, heights
            if pocket:
                panel_us=sorted(set(widths+[.13,.19,.205,.47]))
                panel_hs=sorted(set(heights+[1.227,1.232,1.283,1.289]))
            grid(point,panel_us,panel_hs,cloth,rev)
            # Turn the exposed binding edges back by 1.4 mm.
            grid(lambda u,d: point(u,1.008,d),widths,[-.0014,0],lambda **_:2,rev)
            grid(lambda d,h: point(0,h,d),[-.0014,0],heights,lambda **_:2,rev)
            grid(lambda d,h: point(1,h,d),[-.0014,0],[h for h in heights if h>=1.265],
                 lambda **_:2,not rev)
            # Low-profile side tabs span the seam. A darker tip marks the keeper.
            for h in (1.124,1.225):
                grid(lambda u,z: point(u,z,.0018),[.84,.88,.92,.96,1],
                     [h,h+.014],lambda u,h: 3 if .88<u<.92 else 2,rev)
            if pocket:
                # Reuse exactly the supporting grid cells; the lip and stitched
                # divider follow the panel even where it bends across the tape.
                pus=[u for u in panel_us if .13<=u<=.47]
                phs=[h for h in panel_hs if 1.227<=h<=1.289]
                grid(lambda u,h: point(u,h,.0026),pus,phs,
                     lambda u,h: 2 if .19<u<.205 or h>1.283 or h<1.232 else 0,rev)

    mesh=bpy.data.meshes.new("Tailored hi-vis mesh")
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    vest=bpy.data.objects.new("gear_vest",mesh)
    bpy.context.scene.collection.objects.link(vest)
    for mat in materials:
        mesh.materials.append(mat)
    uv=mesh.uv_layers.new()
    for f,slot in zip(mesh.polygons,slots):
        f.material_index=slot
        f.use_smooth=True
        for li in f.loop_indices:
            uv.data[li].uv=texcoords[mesh.loops[li].vertex_index]
    skin_from_suit(vest,rig,jacket,support,torso_triangles)

    # Preserve buckle depth while moving the inner face of webbing over the cloth.
    shell=BVHTree.FromPolygons(verts,faces)
    metal = {i for f in harness.data.polygons
             if harness.data.materials[f.material_index] in (gear.M["metal"],gear.M["plastic"])
             for i in f.vertices}
    for vert in harness.data.vertices:
        p=vert.co
        if p.z<1.015:
            continue
        rise=max(0,min(1,(p.z-1.28)/.12))
        axis=Vector((p.x*(1-rise),p.y,max(0,p.z-1.31)*rise)).normalized()
        hit=support.ray_cast(p+axis*.18,-axis,.30)[0]
        if hit:
            gap=(hit-p).dot(axis)
            stand=.022 if vert.index in metal else .014
            delta=min(.034,max(-.027,(gap+stand)*.78))
            vert.co+=axis*delta*min(1,(p.z-1.015)/.055)
    # Seat the webbing across the top of the newly cut shoulder panels.
    for vert in harness.data.vertices:
        p=vert.co
        blend=min(1,max(0,(p.z-1.395)/.045))
        if blend:
            hit=shell.ray_cast(p+Vector((0,0,.045)),Vector((0,0,-1)),.090)[0]
            if hit is not None:
                p.z-=blend*.80*max(0,p.z-hit.z-.003)

    # Seat bulky shirt details beneath the mesh. Where a hanging sleeve
    # touches the armscye it belongs on the outside, beside the vest.
    mesh.calc_loop_triangles()
    shell=BVHTree.FromPolygons(verts,[t.vertices[:] for t in mesh.loop_triangles],
                               all_triangles=True,epsilon=.00025)
    for obj in (jacket,harness):
        obj.data.calc_loop_triangles()
        triangles=[t.vertices[:] for t in obj.data.loop_triangles]
        groups={g.index for g in obj.vertex_groups if "Arm" in g.name}
        for step in range(36):
            coords=[v.co.copy() for v in obj.data.vertices]
            other=BVHTree.FromPolygons(coords,triangles,all_triangles=True,epsilon=.00025)
            cuts=shell.overlap(other)
            if not cuts:
                break
            touching={i for _,j in cuts for i in triangles[j]}
            for i in touching:
                v=obj.data.vertices[i]
                x,y,z=v.co
                top=max(0,min(1,(z-1.32)/.11))
                direction=Vector((x*(1-top),y,max(0,z-1.33)*top)).normalized()
                sleeve=sum(w.weight for w in v.groups if w.group in groups)
                if obj==jacket and sleeve>.55 and abs(x)>.145:
                    direction=Vector((math.copysign(1,x),0,0))
                elif obj==jacket:
                    direction.negate()
                v.co+=direction*.0016
        if cuts:
            raise ValueError(f"{obj.name} still intersects the fitted vest")
        print("LAYER FIT",obj.name,"iterations",step,"crossings",len(cuts),flush=True)
        obj.data.update()
    return vest


def refit_harness(rig, jacket, harness, skin):
    """Seat each webbing rail on the finished torso and transfer the underlying skin."""
    mesh = jacket.data
    mesh.calc_loop_triangles()
    # The finished upright shoulder is still part of the jacket even where
    # the sleeve bones carry most of its skin weight. Cut by body region,
    # leaving the hanging arms outside the radial support.
    trunk = {v.index for v in mesh.vertices if v.co.z>.89 and
             abs(v.co.x)<(.26 if v.co.z<1.28 else .265)}
    triangles = [tuple(t.vertices) for t in mesh.loop_triangles if all(i in trunk for i in t.vertices)
                 and (mesh.polygons[t.polygon_index].center.z>1.30 or
                      mesh.attributes["cloth_panel"].data[t.polygon_index].value==1)]
    tree = BVHTree.FromPolygons([v.co for v in mesh.vertices], triangles, all_triangles=True)
    source = harness.data
    parts = source.attributes["fit_part"].data
    depths = source.attributes["fit_depth"].data
    labels = dict(source["fit_labels"])
    band_slot=mesh.materials.find("Hem twill")
    if band_slot>=0:
        band=[mesh.vertices[i].co for f in mesh.polygons if f.material_index==band_slot for i in f.vertices]
        belt=[v for v in source.vertices if labels[str(parts[v.index].value)]=="belt"]
        def bearing(p):
            return math.atan2(p.x,-p.y)
        def band_top(p):
            return max(q.z for q in band if abs(math.remainder(bearing(q)-bearing(p),math.tau))<.16)
        lift=max(0,max(band_top(v.co)+.0104-v.co.z for v in belt))
        before=min(v.co.z for v in belt)
        for v in source.vertices:
            v.co.z+=lift*min(1.,max(0.,(1.20-v.co.z)/.14))
        for obj in (bpy.data.objects["gear_legloop_L"],bpy.data.objects["gear_legloop_R"]):
            marker=obj.data.attributes["rear_link"].data
            for v in obj.data.vertices:
                if marker[v.index].value:
                    v.co.z+=lift*min(1.,max(0.,(v.co.z-.80)/.16))
        print("BELT lowest edge mm old/new",round(before*1000,2),round(1000*min(v.co.z for v in belt),2),flush=True)
    points, faces, slots, part_ids, clearances = [], [], [], [], []
    centers = {}
    for v in source.vertices:
        centers.setdefault(parts[v.index].value, []).append(v.co.copy())
    hardware = {}
    for key, coords in centers.items():
        center = sum(coords, Vector()) / len(coords)
        axis = Vector((center.x, center.y, 0)).normalized()
        if labels[str(key)].startswith(("Cube", "Torus")):
            d = [(q-center).dot(axis) for q in coords]
            hardware[key] = (center, axis, min(d), max(d))

    def seat(p, depth):
        p=p.copy()
        p.x += math.copysign(.044*max(0.,min(1.,(p.z-1.36)/.10)),p.x)
        lift = max(0., min(1., (p.z-1.30)/.09))
        axis = Vector((p.x*(1-lift), p.y+.005, max(0.,p.z-1.30)*lift)).normalized()
        hit, normal, _, _ = tree.ray_cast(p+axis*.25, -axis, .55)
        if hit is None:
            hit = tree.find_nearest(p)[0]
        # Intersect an offset of the fabric. This bridges narrow creases and
        # keeps adjacent samples continuous at triangle boundaries.
        lo, hi = 0., .045
        for _ in range(14):
            mid = (lo+hi)*.5
            if tree.find_nearest(hit+axis*mid)[3] < depth:
                lo = mid
            else:
                hi = mid
        return hit+axis*hi

    cache = {}
    def vertex(p, depth, part):
        key = (part, *(round(x,7) for x in p), round(depth,7))
        if key not in cache:
            cache[key] = len(points)
            points.append(seat(p, depth))
            part_ids.append(part)
            clearances.append(depth)
        return cache[key]

    # A rigid D-ring keeps its outline in the back view. Sample the mounting
    # plate and ring in the same back projection to keep the metal visible.
    def dorsal_point(x,z,depth,part):
        hit=tree.ray_cast(Vector((x,.4,z)),Vector((0,-1,0)),.5)[0]
        if hit is None:
            raise ValueError("Dorsal mounting point outside the back panel")
        lo,hi=0.,.035
        for _ in range(14):
            mid=(lo+hi)/2
            if tree.find_nearest(hit+Vector((0,mid,0)))[3]<depth: lo=mid
            else: hi=mid
        points.append(hit+Vector((0,hi,0)))
        part_ids.append(part)
        clearances.append(depth)
        return len(points)-1

    plate_id=next(k for k in hardware if labels[str(k)]=="Cube.004")
    ring_id=next(k for k in hardware if labels[str(k)]=="Torus.002")
    cx,_,cz=hardware[plate_id][0]
    material={parts[f.vertices[0]].value:f.material_index for f in source.polygons}
    def panel(ids,part):
        faces.append(ids)
        slots.append(material[part])
    layers=[]
    for dep in (.0059,.0067):
        grid=[[dorsal_point(cx+(i/12-.5)*.062,cz+(j/14-.5)*.071,dep,plate_id)
               for i in range(13)] for j in range(15)]
        for j in range(14):
            for i in range(12):
                quad=(grid[j][i],grid[j+1][i],grid[j+1][i+1],grid[j][i+1])
                panel(quad if layers else quad[::-1],plate_id)
        layers.append(grid[0]+[r[-1] for r in grid[1:]]+grid[-1][-2::-1]+[r[0] for r in grid[-2:0:-1]])
    for i in range(len(layers[0])):
        j=(i+1)%len(layers[0])
        panel((layers[0][i],layers[0][j],layers[1][j],layers[1][i]),plate_id)
    # Semicircular crown with a gently rounded straight lower bar.
    from mathutils.geometry import interpolate_bezier
    outline=[]
    for a,b,c,d in (
        ((-.029,0),(-.029,.040),(.029,.040),(.029,0)),
        ((.029,0),(.029,-.006),(.026,-.008),(.020,-.008)),
        ((.020,-.008),(.006,-.008),(-.006,-.008),(-.020,-.008)),
        ((-.020,-.008),(-.026,-.008),(-.029,-.006),(-.029,0))):
        outline.extend(interpolate_bezier(*(Vector((x,0,z)) for x,z in (a,b,c,d)),25)[:-1])
    rings=[]
    for i,p in enumerate(outline):
        tangent=(outline[(i+1)%len(outline)]-outline[i-1]).normalized()
        row=[]
        for k in range(12):
            angle=math.tau*k/12
            radius=.0034*math.cos(angle)
            row.append(dorsal_point(cx+p.x+tangent.z*radius,cz+.015+p.z-tangent.x*radius,
                                    .0084+.001*math.sin(angle),ring_id))
        rings.append(row)
    for i,row in enumerate(rings):
        prev=rings[i-1]
        for k in range(12):
            panel((prev[k-1],row[k-1],row[k],prev[k]),ring_id)

    for face in source.polygons:
        ids = list(face.vertices)
        part = parts[ids[0]].value
        if part in (plate_id,ring_id): continue
        coords = [source.vertices[i].co.copy() for i in ids]
        ds = [depths[i].value for i in ids]
        if part in hardware:
            center, axis, low, high = hardware[part]
            base = {"Cube.004":.0066, "Torus.002":.0068}.get(labels[str(part)],.0071)
            ds = [base+.0010*((q-center).dot(axis)-low)/max(.00001,high-low) for q in coords]
            coords = [q-axis*(q-center).dot(axis) for q in coords]
        else:
            # Keep the chest buckle and waist hardware visible on top.
            base = .00455 if labels[str(part)] in ("chest_strap","back_pad") else .0046
            if labels[str(part)]=="belt":
                base=.0041
            if labels[str(part)]=="back_pad":
                base=.0050
            thickness=.0008 if labels[str(part)]=="belt" else .00135
            ds = [base+(thickness if d>.0061 else 0.) for d in ds]
        if len(ids)!=4:
            faces.append([vertex(p,d,part) for p,d in zip(coords,ds)])
            slots.append(face.material_index)
            continue
        a,b,c,d = coords
        da,db,dc,dd = ds
        # Equal subdivision on opposite rails maintains the ribbon section.
        nu = max(1,math.ceil(max((b-a).length,(c-d).length)/.008))
        nv = max(1,math.ceil(max((d-a).length,(c-b).length)/.008))
        rows=[]
        for j in range(nv+1):
            v=j/nv
            left,right=a.lerp(d,v),b.lerp(c,v)
            dl,dr=da+(dd-da)*v,db+(dc-db)*v
            row=[vertex(left.lerp(right,i/nu),dl+(dr-dl)*i/nu,part) for i in range(nu+1)]
            if rows:
                prev=rows[-1]
                for i in range(nu):
                    faces.append((prev[i],prev[i+1],row[i+1],row[i]))
                    slots.append(face.material_index)
            rows.append(row)
    # A broad quad can span a wrinkle even with all four corners correctly
    # seated. Refine just those spans, sharing split points on adjacent faces.
    jacket_tree = tree
    def projected(q, depth):
        hit, normal, _, dist = jacket_tree.find_nearest(q)
        direction = (q-hit).normalized()
        return hit + (direction if direction.dot(normal)>0 else normal)*depth

    faces, slots = zip(*[(tri, slot) for face,slot in zip(faces,slots)
                          for tri in ([face] if len(face)==3 else
                                      [(face[0],face[i],face[i+1]) for i in range(1,len(face)-1)])])
    for _ in range(2):
        splits = {}
        centers_to_fit = set()
        for fi,face in enumerate(faces):
            part = part_ids[face[0]]
            if part in hardware:
                continue
            coords = [points[i] for i in face]
            ds = [clearances[i] for i in face]
            for j,i in enumerate(face):
                k=face[(j+1)%3]
                edge=tuple(sorted((i,k)))
                if edge in splits: continue
                q=(points[i]+points[k])*.5
                depth=(clearances[i]+clearances[k])*.5
                if abs(jacket_tree.find_nearest(q)[3]-depth)>.0010:
                    splits[edge]=len(points)
                    points.append(projected(q,depth))
                    clearances.append(depth)
                    part_ids.append(part)
            if abs(jacket_tree.find_nearest(sum(coords,Vector())/3)[3]-sum(ds)/3)>.0010:
                centers_to_fit.add(fi)
        if not splits and not centers_to_fit: break
        refined, materials=[],[]
        for fi,(face,slot) in enumerate(zip(faces,slots)):
            ring=[]
            for j,i in enumerate(face):
                ring.append(i)
                k=splits.get(tuple(sorted((i,face[(j+1)%3]))))
                if k is not None: ring.append(k)
            if len(ring)==3 and fi not in centers_to_fit:
                refined.append(face)
                materials.append(slot)
                continue
            center=len(points)
            depth=sum(clearances[i] for i in face)/3
            points.append(projected(sum((points[i] for i in face),Vector())/3,depth))
            clearances.append(depth)
            part_ids.append(part_ids[face[0]])
            for j,i in enumerate(ring):
                refined.append((i,ring[(j+1)%len(ring)],center))
                materials.append(slot)
        faces, slots=refined, materials
    mesh = bpy.data.meshes.new("Fitted harness")
    mesh.from_pydata(points,[],faces)
    for mat in source.materials:
        mesh.materials.append(mat)
    for face,slot in zip(mesh.polygons,slots):
        face.material_index=slot
        face.use_smooth=True
    mesh.attributes.new("fit_part","INT","POINT").data.foreach_set("value",part_ids)
    mesh.attributes.new("fit_depth","FLOAT","POINT").data.foreach_set("value",clearances)
    mesh["fit_labels"]=labels
    mesh.update()
    harness.data=mesh
    harness.vertex_groups.clear()
    skin(harness,rig,jacket,tree,triangles)

def rear_connectors(jacket, loops):
    """Route the existing rear links across the extended hem to the back pad."""
    import bmesh
    jacket.data.calc_loop_triangles()
    tree=BVHTree.FromPolygons([v.co for v in jacket.data.vertices],
                              [t.vertices[:] for t in jacket.data.loop_triangles],all_triangles=True)
    for obj in loops:
        mesh=obj.data
        bm=bmesh.new()
        bm.from_mesh(mesh)
        marker=bm.verts.layers.int["rear_link"]
        old=[v for v in bm.verts if v[marker]]
        ztop=max(v.co.z for v in old)
        slot=old[0].link_faces[0].material_index
        bmesh.ops.delete(bm,geom=old,context="VERTS")
        depth=bm.verts.layers.float.new("link_depth")
        side=1 if obj.name.endswith("L") else -1
        prev=None
        for row in range(55):
            t=row/54
            z=.764+(ztop-.764)*t
            center=side*(.119-.027*t)
            ring=[]
            for outer in (False,True):
                for i in range(9):
                    x=center+(i-4)*.0055
                    p=Vector((x,.42,z))
                    hit=tree.ray_cast(p,Vector((0,-1,0)),.50)[0]
                    if hit is None:
                        raise ValueError("Rear link outside seat")
                    # Bridge the lip instead of following the underside of the hem.
                    for dz in (.008,.016,.024,.032,.040):
                        upper=tree.ray_cast(p+Vector((0,0,dz)),Vector((0,-1,0)),.50)[0]
                        if upper is not None: hit.y=max(hit.y,upper.y-.50*dz)
                    clearance=.00455+(.0014 if outer else 0)
                    lo,hi=0.,.045
                    for _ in range(14):
                        mid=(hi+lo)/2
                        if tree.find_nearest(hit+Vector((0,mid,0)))[3]<clearance:
                            lo=mid
                        else: hi=mid
                    v=bm.verts.new(hit+Vector((0,hi,0)))
                    v[marker]=1
                    v[depth]=clearance
                    ring.append(v)
            def panel(vertices):
                face=bm.faces.new(vertices)
                face.material_index=slot
                face.smooth=True
            for i in range(8):
                if row in (0,54):
                    panel((ring[i],ring[i+1],ring[i+10],ring[i+9]))
                if prev:
                    for start in (i,i+9):
                        panel((prev[start],prev[start+1],ring[start+1],ring[start]))
            if prev:
                for i in (0,8):
                    panel((prev[i],prev[i+9],ring[i+9],ring[i]))
            prev=ring
        bmesh.ops.recalc_face_normals(bm,faces=[f for f in bm.faces if f.verts[0][marker]])
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
