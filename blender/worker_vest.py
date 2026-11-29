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
