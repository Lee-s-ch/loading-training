"""Preview2 additions in site metres. The tank template is instanced by the page."""
import math
import random
from preview_model import B, Part, material, materials

def wooded_horizon():
    horizon = Part("hills")
    # Opaque inward-facing strips. Low shoulders leave the tank farm visible.
    for layer, (radius, base, relief, colour, steps) in enumerate([
            (210, 22, 11, "85939a", 256), (176, 14, 8, "697c80", 320),
            (151, 8, 4, "4d6362", 2400)]):
        name = ("far_ridge", "near_ridge", "treeline")[layer]
        material(name, colour, .98)
        horizon.slots.append(name)
        sections = []
        crowns = [0.] * steps
        if layer == 2:
            rng = random.Random(181)
            i = 0
            while i < steps:
                width = rng.randrange(4,15)
                rise = rng.uniform(.7,2.1)*(.8+.36*math.sin(i/39))
                for j in range(width):
                    # Overlapping elliptical crowns soften the edge between stands.
                    idx = (i+j)%steps
                    crowns[idx] = max(crowns[idx],rise*math.sqrt(1-(2*(j+.5)/width-1)**2))
                i += max(2, width-rng.randrange(2,4))
        for i in range(steps):
            a = math.tau*i/steps
            h = base + relief*(.52*math.sin(3*a+layer) + .32*math.cos(5*a-layer)
                               + .18*math.sin(9*a+.8*layer))
            h += crowns[i]
            x, z = radius*math.cos(a), radius*math.sin(a)
            sections.append([horizon.bm.verts.new(B((x,y,z))) for y in (-2,h)])
        for i, (foot, crest) in enumerate(sections):
            next_foot, next_crest = sections[(i+1)%steps]
            face = horizon.bm.faces.new([foot, next_foot, next_crest, crest])
            face.material_index = layer
            face.smooth = True
    return horizon

def terminal(roof, yard, skin):
    material("enamel", "d2d7d5", .61, .21)
    material("oxide", "746455", .86, .16)
    material("cladding", "748791", .7, .25)
    material("roofliner", "6b7b81", .75, .25)
    materials["lamp"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 1.55
    tank = Part("storage_tank")
    r, h = 6.8, 9.4
    tank.cyl((0,h/2,0),r,h,"enamel",n=48)
    tank.tube((0,h,0),(0,h+.72,0),r,"zinc",.52,n=48)
    for y in (.23,2.35,4.7,7.05,h):
        tank.cyl((0,y,0),r+.035,.055,"zinc",n=48)
    # Spiral access stair, outer handrail and kick plate.
    for i in range(48):
        a = i*.063
        y = .18+i*.195
        def stair(angle,height,radius):
            return (radius*math.cos(angle),height,radius*math.sin(angle))
        tank.box(stair(a,y,r+.52),(1.05,.07,.5),"steel",0,yaw=-a)
        tank.tube(stair(a,y+1,r+1),stair(a+.063,y+1.195,r+1),.038,"yellow",n=6)
        if i%2 == 0:
            tank.tube(stair(a,y,r+1),stair(a,y+1,r+1),.035,"yellow",n=6)
    for x,z,w,d,h in [(42,-35,17,10,5.2),(46,22,21,13,6.4),(-32,-46,15,8,4)]:
        yard.box((x,h/2,z),(w,h,d),"cladding",0)
        yard.box((x,h,z),(w+.55,.24,d+.55),"zinc",0)
        for i in (-.28,0,.28):
            yard.box((x-w/2-.04,h*.36,z+d*i),(.09,h*.69,2.65),"roofliner",0)
    for z in range(-54,55,9):
        for x in (-25,-22):
            yard.box((x,2.1,z),(.2,4.2,.2),"steel",0)
        yard.box((-23.5,4.16,z),(4,.19,.23),"steel",0)
    for j in range(4):
        yard.cyl((-25+j*.83,4.52,0),.22,109,"zinc" if j<3 else "enamel",2,n=12)
    for z in range(-60,61,3):
        yard.cyl((31,1.45,z),.055,2.9,"steel",n=6)
    for y in (.42,1.35,2.35):
        yard.box((31,y,0),(.035,.052,120),"zinc",0)
    for z in (-44,-17,16,43):
        yard.cyl((24,4.8,z),.11,9.6,"zinc",n=8)
        yard.tube((24,9.55,z),(22.3,10.2,z),.085,"steel",n=8)
        yard.box((22.1,10.2,z),(.8,.16,.42),"zinc")
    # Folded zinc liner. Split at purlin shoulders so the baked contact graduates
    # back to daylight across each clear span.
    material("galvanised_deck", "bac2c3", .57, .38)
    skin.slots.append("galvanised_deck")
    xs = sorted([-7.6,6.6] + [x+d for x in (-6.6,-3.5,-.5,2.6,5.6) for d in (-.34,0,.34)])
    previous = None
    for i in range(289):
        for dz, depth in [(0,0),(.05,.069),(.12,.069),(.17,0)]:
            z = -43.2+i*.3+dz
            if z > 43.2001:
                continue
            row = [skin.bm.verts.new(B((x,6.682-.035*(x+.5)-depth,z))) for x in xs]
            if previous:
                for j in range(len(xs)-1):
                    f = skin.bm.faces.new([previous[j],previous[j+1],row[j+1],row[j]])
                    f.material_index = skin.slots.index("galvanised_deck")
            previous = row
    for x in (-5.11,-5.00,-4.92):
        roof.cyl((x,5.96,0),.024,86,"black",2,n=8)
    for x in (1.16,1.27):
        roof.cyl((x,6.24,0),.031,86,"zinc",2,n=8)
    for k in range(-6,7):
        roof.box((1.21,6.195,k*6.6),(.27,.028,.055),"steel",0)
        roof.box((1.21,6.40,k*6.6),(.029,.41,.035),"zinc",0)
    for z in (-43.18,43.18):
        roof.box((-.5,6.65,z),(14.2,.20,.09),"zinc",0,tilt=-.035)
    for x in (-5.2,-4.88):
        roof.box((x,5.96,0),(.032,.11,86),"zinc",0)
    for i in range(-85,86):
        roof.box((-5.04,5.91,i*.5),(.35,.025,.04),"steel",0)
    for k in range(-6,7):
        z=k*6.6
        if k:
            for x in (-4.5,-.5,3.5):
                for dz in (-1.6,1.6):
                    skin.box((x,6.18,z+dz),(1.20,.11,.30),"steel")
                    skin.box((x,6.115,z+dz),(1.13,.025,.24),"lamp")
        for x in (-6.6,5.6):
            for i in range(3):
                dy=.065+.08*(.5+.5*math.sin(k*14+x+i*21))
                roof.box((x-.09+i*.073,.19+dy/2,z-3.3+.145),(.018,dy,.005),"oxide",0)
        if k in (-5,-3,4):
            for j in range(2 if k<0 else 1):
                cx=7.4+j*.60
                yard.cyl((cx,.61,z-3.8),.25,.90,"cladding",n=16)
                for y in (.23,.48,.79,1.06):
                    yard.cyl((cx,y,z-3.8),.263,.035,"zinc",n=16)
    return tank
