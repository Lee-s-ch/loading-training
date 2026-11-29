"""Full canopy, roadside furniture and the repeated equipment on neighbouring bays."""
import math
import os
import sys
sys.path.insert(0, os.path.dirname(__file__))
from preview_model import B, Part, material, output

roof = Part("canopy")
lite = Part("neighbour")
yard = Part("yard")
bay = 6.6
length = 13*bay + .6

# Continuous folded sheet. Ribs drain down the crossfall, towards the east gutter.
skin = Part("roof_skin") if "--preview2" in sys.argv else roof
rows = []
for i in range(289):
    for dz, rise in [(0, 0), (.055, .036), (.11, .036), (.165, 0)]:
        z = -length/2 + i*.3 + dz
        if z > length/2 + .0001:
            continue
        rows.append([skin.bm.verts.new(B((x, 6.7-.035*(x+.5)+rise, z))) for x in (-7.6, 6.6)])
skin.slots.append("zinc")
for l, r in zip(rows, rows[1:]):
    skin.bm.faces.new([l[0], r[0], r[1], l[1]])
for x in (-7.55, 6.55):
    y = 6.7-.035*(x+.5)
    roof.box((x,y-.15,0),(.18,.035,length),"steel")
    for dx in (-.085,.085):
        roof.box((x+dx,y-.06,0),(.015,.2,length),"zinc")
for x in (-6.6,-3.5,-.5,2.6,5.6):
    roof.box((x,6.54-.035*(x+.5),0),(.09,.16,length),"steel")
    roof.box((x,6.46-.035*(x+.5),0),(.18,.023,length),"zinc")
for x in (-3.5,2.6):
    roof.cyl((x,5.9,0),.07,length,"yellow",2)
for k in range(-7,7):
    z = 3.3+bay*k
    if k not in (-1,0):
        roof.box((-.5,6.38,z),(12.5,.22,.055),"steel")
        for y in (6.26,6.5):
            roof.box((-.5,y,z),(12.5,.024,.22),"zinc")
    for x in (-6.6,5.6):
        if k not in (-1,0):
            roof.box((x,3.25,z),(.04,6.5,.25),"steel")
            for dz in (-.13,.13):
                roof.box((x,3.25,z+dz),(.28,6.5,.023),"zinc")
            roof.box((x,.045,z),(.44,.09,.44),"steel")
            for dx in (-.16,.16):
                for dz in (-.16,.16):
                    roof.cyl((x+dx,.105,z+dz),.025,.035,"alloy",n=6)
        s = 1 if x<0 else -1
        roof.box((x+s*.45,5.9,z),(.105,1.4,.1),"zinc",tilt=-s*.65)
    for x in (-3.5,2.6):
        roof.cyl((x,5.9,z),.083,.075,"steel",2)
        roof.box((x,6.13,z),(.035,.36,.035),"zinc")
for x in (-4.5,-.5,3.5):
    for z in (-1.6,1.6):
        skin.box((x,6.33,z),(1.24,.085,.42),"steel")
        skin.box((x,6.278,z),(1.16,.03,.35),"lamp")

def board(part,x,y,z,w,h,east=False):
    size = (.04,h+.045,w+.045) if east else (w+.045,h+.045,.04)
    part.box((x-.026*east,y,z-.026*(not east)),size,"zinc")

def extinguisher(p,x,z):
    p.cyl((x,.392,z),.09,.39,"red")
    p.ball((x,.585,z),(.09,.07,.09),"red")
    p.cyl((x,.2,z),.094,.058,"black")
    p.cyl((x,.655,z),.028,.07,"brass",n=8)
    p.box((x+.038,.706,z),(.132,.019,.038),"black")
    p.box((x+.038,.731,z),(.117,.016,.032),"red",tilt=.12)
    p.cyl((x-.022,.672,z+.028),.022,.02,"alloy",2)
    p.box((x,.425,z+.087),(.072,.14,.008),"white")
    points = [(x-.02,.677,z),(x-.10,.695,z),(x-.13,.64,z),(x-.122,.47,z),(x-.102,.38,z)]
    for a,b in zip(points,points[1:]):
        p.tube(a,b,.011,"black",n=8)

lite.cyl((.2,2.6,-3.55),.12,5,"white")
for y in (.24,1.4,4.85):
    lite.cyl((.2,y,-3.55),.17,.065,"zinc")
lite.box((1.3,1.25,-3.05),(.62,.95,.3),"cabinet")
lite.box((1.3,1.25,-2.898),(.57,.9,.022),"steel")
lite.box((1.25,1.42,-2.88),(.29,.21,.025),"black")
lite.box((1.25,1.42,-2.864),(.24,.16,.008),"green")
lite.box((1.3,.48,-3.1),(.10,.65,.10),"zinc")
extinguisher(lite,4.6,-3.4)
ext = Part("fire_bottle")
extinguisher(ext,0,0)
for p in (yard,lite):
    board(p,5.76,3.7,-3.3,.42,.52,True)
for i in range(4):
    z=bay*(i-4)+1.2
    board(yard,5.8,5.55,z,.85,.85,True)
    yard.box((5.74,6.10,z),(.05,.42,.06),"steel")
board(yard,5.8,5.6,bay*2,4.2,.52,True)
for dz in (-1.85,1.85):
    yard.box((5.74,6.05,bay*2+dz),(.05,.55,.06),"steel")
for x in (-6.6,5.6):
    board(yard,x,2.3,-3.15,.62,.36)
yard.cyl((12.45,1.2,-2.5),.048,2.4,"zinc")
yard.cyl((12.476,2.55,-2.5),.353,.035,"alloy",0,n=48)
for x in (-7.4,8.3):
    yard.cyl((x,.27,-2.7),.08,.49,"yellow")
    yard.ball((x,.505,-2.7),(.08,.04,.08),"yellow")
    yard.cyl((x,.35,-2.7),.081,.12,"black")
    yard.box((x,.021,-2.7),(.23,.042,.23),"steel")
for z in (-2*bay,3*bay):
    for i in range(5):
        x=8.2+i*1.1
        yard.box((x,.027,z),(.40,.054,.40),"black",.02)
        for lo,hi,mat in [(.05,.35,"orange"),(.35,.48,"white"),(.48,.72,"orange")]:
            radius=lambda y: .17-(y-.05)*.215
            yard.tube((x,lo,z),(x,hi,z),radius(lo),mat,radius(hi),n=24)

if "--preview2" in sys.argv:
    from build_terminal import wooded_horizon
    hills = wooded_horizon()
else:
    # Distant ridges retain the original silhouettes and muted vegetation palette.
    hills = Part("hills")
    for i, color in enumerate(("504e39","595741","605d43","50523b","645d46")):
        material("ridge"+str(i),color,.98)
        hills.slots.append("ridge"+str(i))
    for x,z,sx,sy,sz,seed in [(-95,-30,50,20,60,1),(-105,45,55,24,65,2),(-85,115,60,18,50,3),
            (-80,-110,60,16,50,4),(-40,170,100,20,40,5),(-40,-170,100,18,40,6),(170,0,40,14,130,7)]:
        rings=[]
        for j in range(16):
            lat=j*math.pi/32
            ring=[]
            for i in range(64):
                a=i*math.tau/64
                u,v=math.cos(lat)*math.cos(a),math.cos(lat)*math.sin(a)
                n=.5*math.sin(6.3*u+3.9*v+seed)+.25*math.sin(14*u-12*v+seed)
                ring.append(hills.bm.verts.new(B((x+sx*u*(1+.02*n),-1.5+sy*math.sin(lat)*(1+.08*n),z+sz*v*(1+.02*n)))))
            rings.append(ring)
        pole=hills.bm.verts.new(B((x,sy-1.5,z)))
        for j,ring in enumerate(rings):
            for i in range(64):
                ni=(i+1)%64
                verts=[ring[ni],ring[i],pole] if j==15 else [ring[ni],ring[i],rings[j+1][i],rings[j+1][ni]]
                f=hills.bm.faces.new(verts)
                f.material_index=int((math.sin(i*.23+seed+j*.18)+1)*2)
                f.smooth=True

parts = [roof,lite,yard,hills,ext]
if "--preview2" in sys.argv:
    sys.argv.remove("--preview2")
    from build_terminal import terminal
    parts.extend([skin,terminal(roof,yard,skin)])
    def overview(objects):
        objects["storage_tank"].location = B((-121,0,-48))
    output(parts,(33,18,29),(-7,3,0),65,overview,weather=True)
else:
    output(parts, (24,13,24), (0,4,0), 50)
