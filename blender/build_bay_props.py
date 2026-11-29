"""Fixed loading-rack furniture, in site metres."""
import math


def furnish(p):
    def kit(x,z):
        p.box((x,.43,z),(.70,.51,.43),"yellow",.027)
        p.box((x,.706,z),(.74,.057,.47),"black",.018)
        for dx in (-.23,.23):
            p.box((x+dx,.65,z+.221),(.048,.078,.014),"steel")
        p.box((x,.47,z+.219),(.31,.14,.006),"white",0)
        for dx in (-.086,0,.086):
            p.box((x+dx,.47,z+.223),(.043,.072,.004),"black",0,tilt=.44)

    def cart(x,z):
        for dx in (-.19,.19):
            p.cyl((x+dx,.294,z),.134,.047,"black",0,n=24)
            p.cyl((x+1.15*dx,.294,z),.057,.012,"zinc",0)
            p.tube((x+dx,.31,z),(x+dx,1.12,z-.16),.017,"steel")
        p.cyl((x,1.12,z-.16),.019,.38,"black",0)
        p.box((x,.296,z+.018),(.39,.043,.34),"steel")
        p.cyl((x,.62,z+.032),.145,.60,"red",n=24)
        p.ball((x,.922,z+.032),(.145,.085,.145),"red")
        p.cyl((x,1.015,z+.032),.038,.078,"brass",n=8)
        p.box((x,1.062,z+.032),(.145,.024,.035),"red")
        p.box((x,.68,z+.18),(.10,.16,.008),"white")
        pts=[(x+.03,1.03,z+.04),(x+.16,.99,z+.1),(x+.20,.60,z+.08),(x+.15,.46,z+.06),(x+.13,.74,z+.03)]
        for a,b in zip(pts,pts[1:]):
            p.tube(a,b,.013,"black",n=8)

    kit(-5.1,-3.49)
    cart(7.36,-3.68)
    kit(3.85,9.67)
    cart(-3.8,3.06)
    # Lipped galvanised catch pans under the three island branch valves.
    for x in (-3.2,2.6,4.4):
        p.box((x,.174,-3.9),(.51,.022,.44),"steel")
        for s in (-1,1):
            p.box((x+s*.249,.20,-3.9),(.014,.056,.44),"zinc")
            p.box((x,.20,-3.9+s*.214),(.49,.056,.014),"zinc")
    # Hose saddle in the unoccupied bay. A slack coil hangs over the crossbar.
    x,z=-1.9,-10.02
    p.box((x,.183,z),(.62,.046,.49),"steel")
    for dx in (-.22,.22):
        p.cyl((x+dx,.65,z),.031,.91,"yellow")
    p.cyl((x,1.1,z),.047,.57,"yellow",0)
    for turn in range(2):
        pts=[(x+.32*math.cos(i*math.tau/24),.78+.34*math.sin(i*math.tau/24),
              z+.079*(turn+i/24)) for i in range(25)]
        for a,b in zip(pts,pts[1:]):
            p.tube(a,b,.038,"black",n=8)
    p.cyl((4.75,.48,2.65),.226,.63,"blue",n=20)
    for y in (.18,.37,.61,.79):
        p.cyl((4.75,y,2.65),.232,.019,"steel",n=20)
