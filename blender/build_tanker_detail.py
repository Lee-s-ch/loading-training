"""Preview2 detail geometry. Coordinates and materials come from build_tanker."""
from math import sin, cos, tau, pi
from mathutils import Vector

TM.update({
    "accent": pm("Mineral blue enamel", 0x37697b, .38, .22),
    "gasket": pm("EPDM seals", 0x25282a, .78),
    "graphite": pm("Graphite grille", 0x42494b, .42, .28),
    "seat": pm("Woven seat cloth", 0x526067, .94),
    "rub": pm("Tyre shoulder", 0x363633, .89),
    "lip": pm("Machined edges", 0xc2c4bd, .32, .78),
    "tape": pm("Amber reflector foil", 0xf2bb43, .28, .28),
    "stop": pm("Ruby lens", 0xab2520, .23, coat=.6),
    "lens": pm("Fluted headlight lens", 0xcbd6d4, .18, .38, coat=.5),
    "window": pm("Smoked laminated glass", 0x819b9f, .12, .16, coat=.6),
})
TM["window"].node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = .32
TM["window"].use_backface_culling = True

def surface(name, points, faces, mat, smooth=False, bevel=0):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([B(*p) for p in points], [], faces)
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    TCOL.objects.link(obj)
    mesh.materials.append(TM[mat])
    for face in mesh.polygons:
        face.use_smooth = smooth
    if bevel:
        mod = obj.modifiers.new("Pressed edges", "BEVEL")
        mod.width = bevel
        mod.segments = 3
        obj.modifiers.new("Panel normals", "WEIGHTED_NORMAL")
    return obj

def loft(name, rings, mat, caps=True, smooth=False, bevel=0, closed=True):
    n = len(rings[0])
    faces = [(j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i)
             for j in range(len(rings)-1) for i in range(n if closed else n-1)]
    if caps:
        faces += [tuple(reversed(range(n))), tuple(range((len(rings)-1)*n,len(rings)*n))]
    return surface(name,[p for ring in rings for p in ring],faces,mat,smooth,bevel)

def bar(a,b,r,mat,n=10):
    a,b = Vector(a),Vector(b)
    axis=(b-a).normalized()
    u=axis.cross(Vector((0,0,1)) if abs(axis.z)<.8 else Vector((1,0,0))).normalized()
    v=axis.cross(u)
    return loft(mat,[[p+r*(u*cos(t*tau/n)+v*sin(t*tau/n)) for t in range(n)] for p in (a,b)],mat,smooth=True)

def plate(name, outline, face, back, mat, bevel=.008):
    return loft(name,[[f(*p) for p in outline] for f in (back,face)],mat,bevel=bevel)

def part(w,h,d,mat,pos,bevel=.008):
    return tbox(w,h,d,TM[mat],pos,bevel=bevel)

def axle_surface(x,z,profile,mat,n=80):
    s=1 if z>0 else -1
    return loft(mat,[[(x+r*cos(t*tau/n),.52+r*sin(t*tau/n),z+s*depth)
                       for t in range(n)] for depth,r in profile],mat,False,True)

def detailed_wheel(x,z):
    s=1 if z>0 else -1
    axle_surface(x,z,[(-.155,.306),(-.152,.38),(-.138,.455),(-.111,.495),
                      (-.084,.507),(.084,.507),(.111,.495),(.138,.455),(.149,.405),(.145,.34),(.131,.298)],"tire")
    for r in (.341,.408,.433):
        axle_surface(x,z,[(.144 if r>.41 else .148,r-.003),(.15,r),(.145,r+.003)],"rub")
    # Four staggered tread rows. Each lug follows the crown and alternates its lead angle.
    points,faces=[],[]
    for k in range(64):
        for row in range(4):
            d=(row-1.5)*.052
            a=tau*(k+(row%2)*.5)/64
            start=len(points)
            for radial in (.499,.5175):
                for offset,angle in [(-.023,-.036),(-.023,.032),(.023,.046),(.023,-.022)]:
                    angle=a+angle*(1 if row<2 else -1)
                    r=radial-(.007 if abs(d+offset)>.095 else 0)
                    points.append((x+r*cos(angle),.52+r*sin(angle),z+s*(d+offset)))
            for f in [(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]:
                faces.append(tuple(start+i for i in f))
    surface("Siped tread",points,faces,"rub")
    axle_surface(x,z,[(-.155,.297),(-.155,.315),(.13,.315),(.158,.324),(.17,.315),(.156,.294),(.092,.272)],"rim")
    tcyl(.277,.022,TM["graphite"],(x,.52,z+s*.046),axis="z",seg=64)
    # A dished wheel disc pressed around ten real ventilation openings.
    for k in range(10):
        angle=k*tau/10
        outer=[]; hole=[]; inner=[]
        for i in range(24):
            t=i*tau/24
            u,v=cos(t),sin(t)
            edge=max(abs(u),abs(v))
            for loop,r,phi,depth in [
                (outer,.217+.062*u/edge, angle+.05*tau*v/edge, .138-.036*u/edge),
                (hole,.224+.027*u,angle+.134*v,.131-.014*u),
                (inner,.224+.023*u,angle+.119*v,.112-.014*u)]:
                loop.append((x+r*cos(phi),.52+r*sin(phi),z+s*depth))
        loft("Pressed vent", [outer,hole,inner],"rim",False,True)
    axle_surface(x,z,[(.174,.156),(.179,.15),(.179,.099),(.20,.094),(.212,.077),(.214,.001)],"rim")
    for k in range(10):
        a=(k+.5)*tau/10
        xx,yy=x+.124*cos(a),.52+.124*sin(a)
        tcyl(.021,.01,TM["graphite"],(xx,yy,z+s*.182),axis="z",seg=14)
        tcyl(.017,.031,TM["lip"],(xx,yy,z+s*.199),axis="z",seg=6)
    tcyl(.066,.016,TM["lip"],(x,.52,z+s*.217),axis="z",seg=32)

def detailed_cab():
    # Lower shell follows the front wheel opening; the upper cab is hollow.
    lower=[(2.85,1.01),(3.27,1.01),(3.38,1.12),(3.59,1.20),(4.16,1.20),
           (4.41,1.08),(4.54,.95),(4.98,.95),(4.94,1.83),(4.83,2.08),
           (3.76,2.18),(2.85,2.18)]
    side=lambda depth:lambda x,y:(x,y,depth)
    plate("Cab tub",lower,side(1.197),side(-1.197),"cab",.055)
    block(.34,1.12,2.34,TM["cab"],(2.99,2.63,0),bevel=.08)
    block(1.93,.18,2.39,TM["cab"],(3.79,3.13,0),bevel=.075)
    block(1.87,.41,2.28,TM["cab"],(3.77,3.375,0),rake=.34,taper=.09,bevel=.13)
    # Panoramic glass wraps back at the corners, with a narrow bonded surround.
    def windshield(y,z,offset):
        return (4.91-.30*(y-2.04)-.11*(abs(z)/1.17)**4+offset,y,z)
    for half,low,high,mat,offset in [(1.167,2.045,3.112,"gasket",0),(1.134,2.078,3.08,"window",.004)]:
        rows=[]
        for i in range(33):
            z=half*(i-16)/16
            rows.append([windshield(low+.035*(z/half)**4,z,offset),windshield(high-.036*(z/half)**4,z,offset)])
        if mat=="window":
            pts=[p for row in rows for p in row]
            surface("Curved laminated windshield",pts,[(2*i,2*i+1,2*i+3,2*i+2) for i in range(32)],mat,True)
        else:
            for i in range(32):
                for j in (0,1): bar(rows[i][j],rows[i+1][j],.022,mat)
    part(.52,.18,2.20,"graphite",(4.51,2.06,0),.055)
    for sign in (-1,1):
        depth=lambda y:sign*(1.20-.038*(y-2.10))
        outside=lambda x,y:(x,y,depth(y))
        inside=lambda x,y:(x,y,depth(y)-sign*.045)
        for shape in [[(2.99,2.12),(3.29,2.14),(3.29,3.12),(2.99,3.12)],
                      [(4.77,2.04),(4.91,2.04),(4.60,3.11),(4.49,3.11)]]:
            plate("Cab pillar",shape,outside,inside,"cab",.018)
        window=[(3.32,2.23),(3.39,2.18),(3.88,2.17),(4.43,1.98),(4.73,2.06),(4.48,3.035),(3.32,3.035)]
        plate("Door glazing",window,outside,inside,"window",.012)
        for a,b in zip(window,window[1:]+window[:1]):
            bar(outside(*a),outside(*b),.018,"gasket")
        bar(outside(4.46,2.015),outside(4.33,3.035),.018,"graphite")
        # Stamped door with a continuous shut line and raised exterior skin.
        door=[(3.27,2.15),(3.27,1.17),(3.48,1.255),(4.15,1.255),(4.48,1.10),
              (4.72,1.10),(4.77,2.02),(4.43,1.96),(3.85,2.145)]
        for scale,thick,mat in [(1,1.205,"gasket"),(.983,1.216,"cab")]:
            profile=[(4+(x-4)*scale,1.63+(y-1.63)*scale) for x,y in door]
            plate("Door pressing",profile,side(sign*thick),side(sign*(thick-.011)),mat,.014)
        part(.24,.087,.022,"graphite",(3.49,1.986,sign*1.228),.018)
        part(.178,.027,.022,"lip",(3.49,2.002,sign*1.245))
        for yy,xx in [(.55,4.58),(.80,4.61)]:
            part(.48,.095,.36,"lip",(xx,yy,sign*1.08),.023)
            part(.42,.017,.24,"graphite",(xx,yy+.048,sign*1.085),.004)
            for k in range(7): part(.026,.012,.229,"lip",(xx+(k-3)*.060,yy+.062,sign*1.085),.003)
        part(1.39,.036,.008,"accent",(4,1.86,sign*1.227),.003)
        # Seats, head restraints, seat piping and dashboard visible through the glass.
        part(.52,.15,.57,"seat",(3.79,1.99,sign*.63),.065)
        back=part(.16,.61,.56,"seat",(3.57,2.30,sign*.63),.066)
        back.rotation_euler.y=-.10
        part(.18,.20,.35,"graphite",(3.55,2.69,sign*.63),.055)
        for arm_y in (2.22,2.77):
            bar((4.67,arm_y,sign*1.18),(4.63,arm_y-.04,sign*1.53),.023,"graphite")
        bar((4.63,2.18,sign*1.53),(4.63,2.74,sign*1.53),.022,"graphite")
        for yy,hh in [(2.51,.35),(2.236,.17)]:
            part(.138,hh,.28,"graphite",(4.64,yy,sign*1.54),.055)
            part(.014,hh-.039,.235,"lens",(4.566,yy,sign*1.54),.006)
        for yy in (1.54,1.61,1.68):
            part(.32,.019,.016,"graphite",(3.055,yy,sign*1.196))
    wheel_ring=[(4.20+.1*cos(t*tau/24),2.29+.14*cos(t*tau/24),-.61+.16*sin(t*tau/24)) for t in range(24)]
    for a,b in zip(wheel_ring,wheel_ring[1:]+wheel_ring[:1]): bar(a,b,.017,"gasket",8)
    bar((4.34,2.12,-.61),(4.20,2.29,-.61),.038,"graphite")
    for z in (-.58,.45):
        for y0,z0,y1,z1,r in [(2.08,z+.34,2.18,z-.02,.014),(2.135,z+.39,2.24,z-.43,.018)]:
            bar(windshield(y0,z0,.035),windshield(y1,z1,.035),r,"gasket")
    # Sculpted front fascia, nested grille and split lamps.
    forward=lambda x:lambda z,y:(x,y,z)
    outline=[(-.87,1.82),(.87,1.82),(.84,1.63),(.58,1.20),(.44,1.16),(-.44,1.16),(-.58,1.20),(-.84,1.63)]
    plate("Intake bezel",[(z*1.09,1.49+(y-1.49)*1.14) for z,y in outline],forward(5.015),forward(4.89),"graphite",.028)
    part(.022,.038,2.26,"accent",(4.946,1.864,0),.004)
    part(.024,.017,2.22,"gasket",(4.972,1.76,0),.004)
    plate("Radiator shadow",[(z*.95,1.49+(y-1.49)*.90) for z,y in outline],forward(5.019),forward(5.011),"gasket")
    for i in range(6):
        yy=1.245+i*.098
        width=1.09+i*.104
        part(.041,.039,width,"graphite",(5.03,yy,0))
        part(.018,.009,width-.027,"lip",(5.048,yy+.012,0),.003)
    part(.32,.37,2.40,"graphite",(4.94,.79,0),.066)
    part(.23,.13,2.31,"graphite",(4.975,.643,0),.038)
    part(.025,.125,1.17,"gasket",(5.10,.776,0),.012)
    for sign in (-1,1):
        lamp=[(.63,1.20),(.76,1.46),(1.16,1.51),(1.18,1.23),(1.10,1.18)]
        def lampface(x): return lambda z,y:(x-.10*(z-.63),y,sign*z)
        plate("Headlight pod",lamp,lampface(5.10),lampface(4.92),"graphite",.025)
        plate("Faceted lens",[(.91+(z-.91)*.89,1.34+(y-1.34)*.76) for z,y in lamp],lampface(5.105),lampface(5.092),"lens")
        for zz in (.79,.975):
            xx=5.102-.10*(zz-.63)
            tcyl(.066,.016,TM["graphite"],(xx,1.34,sign*zz),axis="x",seg=24)
            tcyl(.044,.023,TM["lens"],(xx+.008,1.34,sign*zz),axis="x",seg=24)
        part(.026,.14,.055,"tape",(5.061,1.35,sign*1.104))
        part(.04,.085,.25,"lens",(5.10,.80,sign*.94))
    visor=[(4.52,3.10),(4.94,3.035),(4.96,3.145),(4.61,3.218)]
    plate("Visor",visor,side(1.17),side(-1.17),"gasket",.028)
    for z in (-.9,-.42,0,.42,.9):
        part(.074,.055,.113,"tape",(4.42,3.55,z),.018)

def running_gear_and_fittings():
    for x in (-4.7,-3.55,-2.4,3.9):
        bar((x,.52,-1),(x,.52,1),.091,"chassis",16)
        for s in (-1,1):
            # Rolled wheel guard with a turned outer lip and shallow stamped ribs.
            def arch(depth,r):
                return [(x+r*cos(a*pi/180),.52+r*sin(a*pi/180),s*depth) for a in range(13,168,5)]
            loft("Wheel arch", [arch(.84,.563),arch(1.19,.563),arch(1.217,.552),
                               arch(1.22,.529),arch(1.19,.526)],"graphite",False,True,closed=False)
            for depth in (.92,1.085):
                loft("Guard swage",[arch(depth-.012,.564),arch(depth,.571),arch(depth+.012,.564)],"chassis",False,True,closed=False)
            bar((x-.16,.60,s*.58),(x+.12,.60,s*.58),.092,"graphite",18)
            bar((x-.23,.58,s*.59),(x-.23,.69,s*.61),.012,"gasket")
            bar((x-.23,.69,s*.61),(x+.09,.82,s*.47),.012,"gasket")
            for off in (-.20,.20):
                part(.065,.22,.105,"graphite",(x+off,.67,s*.47))
            if x==3.9:
                part(.044,.38,.39,"gasket",(3.35,.50,s*1.02))
    for x in (X0,X1):
        flange=ring_mesh("Rolled head joint",[(x-.039,R),(x-.028,R+.018),(x+.027,R+.018),(x+.039,R)],lambda c:0)
        flange.data.materials.append(TM["rim"])
    for s in (-1,1):
        # Segmented reflective tape carried on a straight aluminium channel.
        part(7.48,.075,.045,"graphite",(-1.42,1.91,s*1.012))
        for k in range(20):
            part(.351,.051,.01,"tape",(-4.98+.373*k,1.91,s*1.039),.003)
        for yy in (.51,.77):
            part(2.22,.09,.067,"rim",(-.74,yy,s*1.093))
        for xx in (-5,-3.6,-2.2,-.8,.6,1.9):
            part(.18,.088,.045,"graphite",(xx,1.72,s*1.049))
            part(.041,.049,.34,"steel",(xx,1.72,s*.885))
        for xx in (-1.66,.18):
            bar((xx,.53,s*1.05),(xx+.12,.89,s*.49),.036,"chassis")
        for xx in (-1.48,-.16,1.12):
            bar((xx,3.46,s*.40),(xx,3.63,s*.40),.022,"steel")
        bar((-4.85,3.49,s*.4),(-4.64,3.63,s*.4),.026,"steel")
        bar((-4.64,3.63,s*.4),(1.91,3.63,s*.4),.026,"steel")
        bar((1.91,3.63,s*.4),(2.08,3.49,s*.4),.026,"steel")
        for xx in (-4.32,-3.03):
            bar((xx,3.47,s*.4),(xx,3.63,s*.4),.022,"steel")
    # Grating sits below the manhole collars and just meets the trainee's deck height.
    for i in range(13):
        part(7.12,.018,.012,"graphite",(-1.40,3.414,(i-6)*.055),0)
    for i in range(88):
        part(.013,.012,.70,"rim",(-4.90+i*.0805,3.424,0),0)
    for x in (.81,1.26):
        tcyl(.186,1.16,TM["graphite"],(x,.70,0),axis="z",seg=32)
        for z in (-.45,.45): tcyl(.192,.041,TM["steel"],(x,.70,z),axis="z",seg=28)
    # Horizontal spare inside the frame, cradle below and retaining straps.
    tcyl(.45,.20,TM["tire"],(-.53,.52,0),seg=48)
    tcyl(.243,.028,TM["graphite"],(-.53,.413,0),seg=40)
    for x in (-.82,-.24):
        part(.055,.047,1.01,"steel",(x,.397,0))
        for z in (-.43,.43): bar((x,.4,z),(x,.77,z),.018,"steel")
    for s in (-1,1):
        for xx in (2.17,2.83):
            bar((xx,.64,s*.62),(xx,.78,s*.46),.039,"chassis")
    part(1.65,.48,.39,"graphite",(-.57,1.23,.94),.035)
    for xx in (-.98,-.16):
        part(.792,.405,.026,"steel",(xx,1.23,1.142),.012)
        part(.114,.068,.019,"gasket",(xx+.25,1.30,1.16))
        part(.073,.019,.013,"lip",(xx+.25,1.31,1.174))
    for y in (1.54,1.72):
        tcyl(.083,4.72,TM["graphite"],(-2.52,y,1.02),axis="x",seg=32)
        for xx in (-4.88,-3.63,-2.22,-.17):
            tcyl(.09,.061,TM["rim"],(xx,y,1.02),axis="x",seg=24)
    for s in (-1,1):
        part(.55,.32,.028,"rim",(-4.53,2.45,s*1.152))
        part(.506,.273,.012,"tape",(-4.53,2.45,s*1.174))
    # Rear lamps inset into dark cast frames; keep the original bumper envelope.
    part(.055,.22,.56,"graphite",(-5.893,1.13,.035),.018)
    part(.014,.145,.457,"lens",(-5.925,1.13,.035),.006)
    for s in (-1,1):
        part(.106,.235,.56,"graphite",(-5.865,1.025,s*.866),.032)
        for i,mat in enumerate(("lens","stop","stop","tape")):
            zz=s*(.67+i*.128)
            part(.027,.147,.111,mat,(-5.922,1.034,zz),.012)
            for j in (-1,0,1):
                part(.008,.11,.006,mat,(-5.931,1.034,zz+j*.025),.002)
    for i in range(9):
        y=1.0+i*.3
        for zz in (-.552,-.50,-.45,-.40,-.348):
            tcyl(.019,.019,TM["graphite"],(LADDER_X,y,zz),axis="z",seg=12)
