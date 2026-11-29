"""Loading equipment. Static sections use bay coordinates; moving pieces use their JS pivot."""
import math
import os
import sys
sys.path.insert(0, os.path.dirname(__file__))
from preview_model import B, Part, material, output

preview2 = "--preview2" in sys.argv
if preview2:
    sys.argv.remove("--preview2")
    material("dusty_cabinet_top", "a8aaa0", .89, .08)

parts = []
def part(name):
    p = Part(name)
    parts.append(p)
    return p

floor = part("island_gear")
top = part("upper_gear")
bottom = part("bottom_gear")
truck = part("truck_box")
ports = part("truck_ports")
valves = part("truck_valves")

def foot(p,x,y,z,size):
    p.box((x,y+.015,z),(size,.03,size),"steel")
    for dx in (-.37*size,.37*size):
        for dz in (-.37*size,.37*size):
            p.cyl((x+dx,y+.035,z+dz),.014,.015,"alloy",n=6)

def cabinet(p,x,y,z,w,h,d,front):
    # Recess door into the case; the original display and telltales sit just outside.
    p.box((x,y,z-front*.012),(w,h,d-.024),"cabinet",.017)
    if preview2 and p is not truck:
        if "dusty_cabinet_top" not in p.slots:
            p.slots.append("dusty_cabinet_top")
        for f in p.bm.faces:
            if all(abs(v.co.z-y-h/2)<.0001 and abs(v.co.x-x)<=w/2+.001 for v in f.verts):
                f.material_index=p.slots.index("dusty_cabinet_top")
    face=z+front*d/2
    p.box((x,y,face-front*.014),(w-.018,h-.019,.02),"black")
    p.box((x,y,face-front*.006),(w-.028,h-.028,.012),"cabinet")
    if preview2:
        # Plate and screws occupy the jamb, clear of all active controls.
        p.box((x-w*.30,y-h*.33,face+front*.005),(w*.21,h*.073,.007),"alloy",0)
        p.box((x-w*.30,y-h*.33,face+front*.009),(w*.14,h*.020,.003),"blue",0)
        for dx in (-.27*w,.24*w):
            p.cyl((x+dx,y-h/2-.016,z),.023,.042,"black",n=6)
            p.cyl((x+dx,y-h/2-.041,z),.015,.027,"zinc",n=8)
    for dy in (-.28*h,.28*h):
        p.cyl((x-w*.49,y+dy,z),.014,.072,"alloy")
    for dx in (-w*.43,w*.43):
        for dy in (-h*.43,h*.43):
            p.cyl((x+dx,y+dy,face+front*.002),.008,.005,"steel",2,n=6)

def bezel(p,x,y,z,w,h):
    for dx in (-1,1):
        p.box((x+dx*(w+.013)/2,y,z),(.013,h+.026,.012),"black")
    for dy in (-1,1):
        p.box((x,y+dy*(h+.013)/2,z),(w,.013,.012),"black")

def bearing(p,pos,r,axis):
    p.cyl(pos,r,.05,"steel",axis)
    for sign in (-1,1):
        offset=list(pos)
        offset[axis]+=.03*sign
        p.cyl(offset,r*.83,.018,"alloy",axis)

rod=part("touch_rod")
foot(rod,-4.2,.16,-3.1,.27)
rod.cyl((-4.2,.68,-3.1),.03,1,"zinc")
rod.cyl((-4.2,.28,-3.1),.053,.13,"steel")
rod.ball((-4.2,1.22,-3.1),(.075,.075,.075),"alloy")
for vertex in rod.bm.verts:
    vertex.co -= B((-4.2,.68,-3.1))
for x,h in [(1.3,1.2),(-.7,1.0),(6.2,1.7)]:
    foot(floor,x,.16,-3.15,.21)
    floor.box((x,.16+h/2,-3.15),(.08,h,.08),"zinc")
lc=part("lower_lc")
cabinet(lc,1.3,1.5,-3.1,.62,.56,.24,1)
bezel(lc,1.2,1.56,-2.976,.27,.2)
lc.box((1.47,1.56,-2.975),(.17,.2,.012),"steel")
for i in range(3):
    for j in range(4):
        lc.box((1.42+i*.048,1.494+j*.043,-2.964),(.035,.03,.012),"black")
for vertex in lc.bm.verts:
    vertex.co -= B((1.3,1.5,-3.1))
for x in (1.23,1.37):
    floor.cyl((x,1.208,-3.1),.025,.045,"brass",n=8)
    floor.cyl((x,.73,-3.1),.014,.92,"steel")
if preview2:
    for a,b in [((-.8,1.06,-3.14),(-.8,.39,-3.14)),((-.8,.39,-3.14),(-.73,.32,-3.14)),
                ((-.73,.32,-3.14),(1.24,.32,-3.14)),((1.24,.32,-3.14),(1.24,1.18,-3.14))]:
        floor.tube(a,b,.019,"steel",n=8)
floor.box((1.3,2.33,-3.106),(.76,.97,.04),"steel")
floor.box((1.3,1.99,-3.15),(.06,.48,.04),"zinc")
cabinet(floor,-.7,1.3,-3.1,.42,.42,.2,1)
floor.cyl((-.84,1.12,-3.0),.032,.046,"brass",2,n=8)
for z in (-3.25,-3.12):
    floor.cyl((-.72,.91,z),.134,.026,"steel",2)
floor.cyl((-.72,.91,-3.185),.11,.13,"black",2)
floor.box((6.2,1.62,-3.08),(.5,.04,.04),"steel")
floor.box((6.2,1.86,-3.1),(.2,.26,.1),"yellow")
for dx in (-.19,.19):
    floor.tube((6.2+dx,1.62,-3.07),(6.2+dx,1.66,-3.0),.014,"alloy")
floor.box((-3.2,4.7,-1.2),(.9,.5,.1),"black",yaw=math.pi/2+.6)
floor.box((-3.2,5.65,-1.2),(.04,1.5,.04),"zinc")

# Flanged Coriolis meter and its separate live display.
x,y,z=2.1,.78,-3.55
floor.cyl((x,y,z),.07,.9,"alloy",0)
for dx in (-.45,-.28,.28,.45):
    bearing(floor,(x+dx,y,z),.12,0)
for dx in (-.36,.36):
    foot(floor,x+dx,.16,z,.19)
    floor.box((x+dx,.47,z),(.05,.62,.05),"zinc")
for dz in (-.048,.048):
    pts=[(x-.22*math.cos(i*math.pi/12),y-.23*math.sin(i*math.pi/12),z+dz) for i in range(13)]
    for a,b in zip(pts,pts[1:]):
        floor.tube(a,b,.035,"blue")
floor.cyl((x,y+.15,z),.035,.23,"alloy")
cabinet(floor,x,y+.36,z,.3,.24,.16,1)
floor.cyl((-.3,.985,-2.89),.012,.09,"alloy",2)
top.cyl((.58,4.245,.47),.012,.09,"alloy",2)
top.box((2.6,5.4,-.3),(9.6,.055,.044),"steel")
top.box((2.6,5.375,-.3),(9.6,.016,.09),"alloy")
for x in (7.2,2.6,-2):
    top.box((x,5.85,-.3),(.046,.9,.046),"zinc")
    top.box((x,6.29,-.3),(.16,.03,.14),"steel")
top.box((.8,5.25,.62),(.044,1.1,.044),"zinc")
ulc=part("upper_lc")
cabinet(ulc,.8,4.55,.6,.36,.42,.16,-1)
bezel(ulc,.85,4.62,.52,.2,.15)
for vertex in ulc.bm.verts:
    vertex.co -= B((.8,4.55,.6))
top.cyl((.2,2.6,-3.55),.12,5,"white")
top.box((.2,.28,-3.55),(.5,.25,.5),"steel")
for y in (.43,2.4,4.98):
    bearing(top,(.2,y,-3.55),.165,1)
bottom.cyl((1.2,4.45,-2.95),.14,4.6,"white",0)
for x in (-1.08,.5,2.0,3.48):
    bearing(bottom,(x,4.45,-2.95),.165,0)
bottom.box((3.6,1.1,-3.15),(.08,1.9,.08),"yellow")
bottom.box((3.6,1.95,-3.05),(.3,.06,.2),"yellow")
for x in (3.49,3.71):
    bottom.cyl((x,2.02,-3.0),.02,.14,"yellow")
# Backing plates sit just behind the mode-dependent placards on the tanker.
truck.box((5.984,2.0,0),(.024,.66,.52),"zinc")
truck.box((5.984,3.0,0),(.024,.22,.64),"black")
truck.box((4.7,2.35,-1.148),(.44,.56,.021),"zinc")
cabinet(truck,-1.4,1.05,-1.2,.5,.32,.14,-1)
truck.cyl((-1.4,1.05,-1.28),.062,.025,"black",2)
for x in (-.75,-.4):
    valves.cyl((x,1,-1.25),.08,.22,"steel",2)
    bearing(valves,(x,1,-1.32),.092,2)
    valves.cyl((x,1.095,-1.31),.035,.08,"brass")
if preview2:
    # World 0.6 - local_x maps the underrun rail to x=.2..2.8.
    # A dedicated manifold carries all six API adaptors in bottom mode.
    ports.cyl((1.05,.95,-1.055),.105,2.84,"steel",0,n=16)
    for x in (-.22,1.05,2.32):
        ports.box((x,.91,-.83),(.085,.12,.49),"steel")
    for x in (-.2,.3,.8,1.3,1.8,2.3):
        ports.cyl((x,.95,-1.15),.072,.13,"steel",2)
for x,y,z,r in [(x,.95,-1.25,.09) for x in (-.2,.3,.8,1.3,1.8,2.3)]:
    ports.cyl((x,y,z),r,.16,"zinc",2)
    bearing(ports,(x,y,z-.065),r*1.15,2)
    ports.cyl((x,y,z-.099),r*.74,.01,"black",2)
    if preview2:
        ports.cyl((x,y,-1.377),.081,.056,"alloy",2,n=28)
        ports.cyl((x,y,-1.405),.092,.018,"alloy",2,n=28)
        ports.cyl((x,y,-1.416),.068,.009,"black",2,n=28)
        if x not in (.3,1.8):
            ports.cyl((x,y,-1.423),.091,.022,"steel",2,n=24)
            for dx in (-.045,.045):
                ports.tube((x+dx,y,-1.436),(x+dx,y,-1.464),.009,"zinc")
            ports.cyl((x,y,-1.464),.009,.09,"zinc",0)
            for a,b in [((x-.074,y,-1.42),(x-.09,y-.12,-1.39)),
                        ((x-.09,y-.12,-1.39),(x-.055,y-.07,-1.29))]:
                ports.tube(a,b,.0035,"black",n=6)

# The original sockets rotate a local Y cylinder onto the truck's Z axis.
for name,r,h,mat in [("vapour_port",.10,.12,"alloy"),("earth_socket",.045,.06,"green")]:
    p=part(name)
    if preview2 and name=="vapour_port":
        p.cyl((0,-.084,0),.083,.064,"alloy")
        p.cyl((0,-.113,0),.095,.014,"steel")
    p.cyl((0,0,0),r,h,mat)
    p.cyl((0,-h*.38,0),r*1.12,h*.2,"steel")
    p.cyl((0,-h*.51,0),r*.68,.008,"black")
p=part("bypass_clamp")
p.box((0,0,0),(.028,.15,.08),"zinc")
for y in (-.055,.055):
    p.cyl((.016,y,0),.018,.012,"alloy",0,n=6)
handle=part("valve_handle")
handle.box((0,0,0),(.49,.043,.043),"red")
if preview2:
    handle.box((-.18,.022,.012),(.079,.004,.009),"alloy",0)
    handle.box((.20,.016,-.020),(.051,.008,.005),"alloy",0)
handle.cyl((0,0,0),.04,.065,"alloy",2)
rack=part("rack_belt")
for s in (-1,1):
    rack.box((s*.078,1.32,.03),(.037,.6,.016),"red",tilt=s*.09)
    rack.box((s*.078,1.24,.03),(.05,.049,.023),"alloy")
    rack.tube((s*.1,1.04,.03),(0,.98,.07),.019,"red")
chock=part("wheel_chock")
# Extruded sloping face with recessed grip and grip ribs.
profile=[(-.17,-.1),(.17,-.1),(-.11,.1),(-.17,.1)]
rings=[[chock.bm.verts.new(B((x,y,z))) for x,y in profile] for z in (-.12,.12)]
chock.slots.append("yellow")
for ring in [rings[0][::-1],rings[1]]:
    chock.bm.faces.new(ring)
for i in range(4):
    j=(i+1)%4
    chock.bm.faces.new([rings[0][i],rings[0][j],rings[1][j],rings[1][i]])
for i in range(5):
    chock.cyl((-.09+.05*i,.084-.0357*i,0),.009,.21,"black",2)
trolley=part("trolley")
trolley.box((0,-.016,0),(.15,.058,.1),"steel")
for x in (-.05,.05):
    trolley.cyl((x,.025,0),.031,.118,"alloy",2)
hook=part("life_hook")
pts=[(.04*math.cos(i*math.tau/16),.058*math.sin(i*math.tau/16),0) for i in range(17)]
for i,(a,b) in enumerate(zip(pts,pts[1:])):
    hook.tube(a,b,.011,"brass" if i<3 else "alloy",n=10)
for name,r in [("arm_inner",.085),("arm_outer",.075)]:
    p=part(name)
    p.cyl((0,0,0),r,1,"alloy")
    for y in (-.42,.42):
        p.cyl((0,y,0),r*1.16,.038,"steel")
    p.box((r*.86,0,0),(.032,.67,.054),"zinc")
for name,r in [("riser_swivel",.12),("elbow_swivel",.11),("end_swivel",.1)]:
    p=part(name)
    p.ball((0,0,0),(r,r,r),"steel")
    for s in (-1,1):
        bearing(p,(s*r*.7,0,0),r*.93,0)
        p.cyl((s*(r*.7+.043),0,0),r*.38,.024,"brass",0,n=6)
p=part("drop_pipe")
p.cyl((0,0,0),.075,.95,"alloy")
for y in (-.44,.38):
    p.cyl((0,y,0),.088,.054,"steel")
p=part("counterweight")
for y in (-.092,0,.092):
    p.box((0,y,0),(.32,.086,.32),"steel",.015)
for x in (-.10,.10):
    p.cyl((x,.14,0),.023,.028,"alloy",n=6)
p=part("arm_lever")
p.box((0,0,0),(.034,.31,.036),"alloy")
p.box((0,.105,0),(.047,.13,.05),"red")
if preview2:
    p.box((.017,.166,0),(.008,.009,.029),"alloy",.002)
    p.box((-.009,.13,-.025),(.018,.025,.002),"alloy",.001)
for name,r,h,mat in [("earth_plug",.045,.14,"green"),("hose_coupling",.095,.2,"alloy"),
        ("vapour_coupling",.1,.16,"brass"),("breakaway_a",.04,.1,"black"),("breakaway_b",.04,.1,"green")]:
    p=part(name)
    if preview2 and "coupling" in name:
        vapour=name=="vapour_coupling"
        hose=.056 if vapour else .062
        barrel=.088 if vapour else .105
        p.cyl((0,.007,0),barrel+.008,.022,"steel",n=32)
        # Recessed seat and central poppet are visible from below while parked.
        p.cyl((0,-.005,0),barrel*.85,.003,"black",n=32)
        p.cyl((0,-.007,0),barrel*.56,.003,"zinc",n=28)
        p.cyl((0,-.009,0),.017,.004,"alloy",n=6)
        p.cyl((0,.060,0),barrel,.094,"alloy",n=32)
        p.tube((0,.104,0),(0,.161,0),barrel,"alloy",hose+.006,n=32)
        p.cyl((0,.207,0),hose+.004,.098,"zinc",n=32)
        for y in (.174,.232):
            p.cyl((0,y,0),hose+.008,.014,"alloy",n=32)
            p.box((hose+.008,y,0),(.014,.019,.025),"steel",.003)
        for side in (-1,1):
            x=side*(barrel+.006)
            p.cyl((x,.067,0),.023,.026,"steel",0)
            p.cyl((x+side*.016,.067,0),.012,.009,"brass",0,n=6)
            end=(side*(barrel+.045),.166 if vapour else .19,.031)
            p.tube((x,.067,0),end,.010 if vapour else .014,"brass" if vapour else "alloy")
            if not vapour:
                p.tube(end,(side*.097,.218,.057),.014,"alloy")
        if not vapour:
            p.cyl((0,.218,.057),.017,.20,"black",0)
        continue
    p.cyl((0,0,0),r,h,mat)
    for y in (-h*.38,h*.38):
        p.cyl((0,y,0),r*1.12,h*.16,"steel",n=12)
    if "coupling" in name:
        for s in (-1,1):
            p.box((s*r,.012,0),(.025,h*.75,.035),"alloy",tilt=s*.2)

if preview2:
    from build_bay_props import furnish
    furnish(floor)

def stage(objs):
    # Assemble the moving pieces for a single inspection shot.
    placements={"touch_rod":(-4.2,.68,-3.1),"lower_lc":(1.3,1.5,-3.1),"upper_lc":(.8,4.55,.6),
        "vapour_port":(2.75,1.5,-1.24),"earth_socket":(-1.4,1.05,-1.29),"bypass_clamp":(-.32,1,-2.92),"rack_belt":(6.2,0,-3.05),"wheel_chock":(2.3,.12,-2.8),"valve_handle":(-.57,1.14,-1.36),
        "trolley":(6.8,5.34,-.3),"life_hook":(7.1,1.85,-1.25),"riser_swivel":(.2,5.1,-3.55),
        "elbow_swivel":(.2,5.1,-1.65),"end_swivel":(.2,5.1,.15),"drop_pipe":(.2,4.63,.15),
        "counterweight":(.2,5.1,-4),"arm_lever":(.34,5.2,.15),"earth_plug":(-1.02,.98,-2.95),
        "hose_coupling":(1.3,.95,-1.45),"vapour_coupling":(2.75,1.5,-1.4),
        "breakaway_a":(-.4,1,-2.92),"breakaway_b":(-.32,1,-2.92)}
    for name,pos in placements.items():
        objs[name].location=B(pos)
    for name,z,length in [("arm_inner",-2.60,1.9),("arm_outer",-.75,1.8)]:
        o=objs[name]
        o.location=B((.2,5.1,z))
        o.rotation_euler.x=math.pi/2
        o.scale.z=length

output(parts,(5.5,4.5,12),(1.2,2.8,-2),13,stage,weather=preview2)
