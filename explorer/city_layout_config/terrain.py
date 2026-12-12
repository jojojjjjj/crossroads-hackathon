"""Paint a reproducible terrain underlay in atlas coordinates. Contains no buildings or text."""
from pathlib import Path
import math
import random
import numpy as np
from scipy.ndimage import map_coordinates
from PIL import Image, ImageDraw, ImageFilter

S = 2
LEFT, TOP, W, H = -180, -120, 1680, 960
rng = random.Random(1367)
noise_rng = np.random.default_rng(9471)
y, x = np.mgrid[:H*S, :W*S].astype("float32")
x = x / S + LEFT
y = y / S + TOP
centers = [(248,219),(677,188),(1080,236),(278,526),(668,525),(1090,548)]


def noise(step):
    lattice = noise_rng.normal(0, 1, (math.ceil(H / step)+5, math.ceil(W / step)+5)).astype("float32")
    return map_coordinates(lattice, [(y - TOP)/step+1, (x - LEFT)/step+1], order=3, mode="nearest")


def river_y(at):
    return 369 + 24*np.cos(at/135) + 17*np.sin(at/72) + 9*np.sin(at/238)


def river_width(at):
    return 10 + 3*np.sin(at/102) + 2*np.sin(at/35)


def creeks(at):
    return (444 + 34*np.sin(at/96) + 9*np.sin(at/32), 875 + 28*np.sin(at/81) + 10*np.sin(at/31))


def build_ground():
    low, med, fine = noise(70), noise(25), noise(8)
    grove = np.clip((low + .4*med + .12*fine)*.32+.48, 0, 1)
    heights = np.zeros_like(x)
    for cx,cy,rx,ry in [(15,34,265,96),(502,4,190,70),(918,31,220,74),
                         (1305,31,187,128),(-46,588,111,145),(1253,706,234,92),
                         (571,699,160,94),(871,714,159,98),(-117,300,98,100)]:
        px = (x-cx+med*2.4)/rx
        py = (y-cy+17*np.sin(x/56)+2.8*fine)/ry
        elevation = np.exp(-(px**2 + py**2)*1.6)
        height = elevation*(61 + 11*low + 7*med + 2.2*fine)
        heights = np.maximum(heights, height)
    water = np.abs(y-river_y(x)) - river_width(x)
    upper, lower = creeks(y)
    water = np.minimum(water, np.where(y<river_y(x), np.abs(x-upper)-4.1, 999))
    water = np.minimum(water, np.where(y>river_y(x), np.abs(x-lower)-4.6, 999))
    wet = water + .85*fine + .26*noise(3)
    height = heights * np.clip((water-4)/25, 0, 1)
    relief = np.clip(np.gradient(height,axis=0)*S*6 + np.gradient(height,axis=1)*S*5,-23,27)
    contour = np.clip(1-np.minimum(height%5.6,5.6-height%5.6)*2.8,0,1) * np.clip(height/16,0,1)
    base = np.array([238,230,203],dtype="float32") - grove[:,:,None]*np.array([25,18,19])
    base += (relief - contour*14 - np.minimum(height*.05,5) + med*.9 + fine*1.45)[:,:,None]
    shore = np.exp(-np.maximum(wet,0)/3.9)
    base -= (shore*17)[:,:,None]
    water_color = np.array([162,190,173]) + (np.clip((wet+15)/15,0,1)*10 + low*2.5 + fine*1.4)[:,:,None]
    base = np.where((wet < 0)[:,:,None],water_color,base)
    grain = noise_rng.normal(0,1.6,x.shape).astype("float32")
    return Image.fromarray(np.clip(base+grain[:,:,None],0,255).astype("uint8")),wet,grove


def px(point):
    return ((point[0]-LEFT)*S,(point[1]-TOP)*S)


def line(points,color,width=1):
    draw.line([px(p) for p in points],fill=color,width=max(1,round(width*S)),joint="curve")


def poly(points,color,edge=None):
    draw.polygon([px(p) for p in points],fill=color)
    if edge:
        line([*points,points[0]],edge,.6)


def ellipse(cx,cy,rx,ry,color):
    draw.ellipse([px((cx-rx,cy-ry)),px((cx+rx,cy+ry))],fill=color)


def distance_to_town(tx,ty):
    return min(((tx-cx)/160)**2+((ty-cy)/94)**2 for cx,cy in centers)


def sample(field,tx,ty):
    return field[round((ty-TOP)*S),round((tx-LEFT)*S)]


def tree(tx,ty,h,kind):
    w=h*.53
    ellipse(tx+.13*h,ty-.03*h,h*.32,h*.09,(133,141,107))
    trunk=(113,114,84)
    line([(tx,ty),(tx-.01*h,ty-.63*h)],trunk,.64)
    if kind=="pine":
        for lvl in range(3):
            foot=ty-h*(.18+lvl*.18)
            top=ty-h*(.66+lvl*.17)
            tw=w*(.63-lvl*.11)
            poly([(tx,top),(tx+tw,foot),(tx+tw*.08,foot-.05*h),(tx-tw,foot+.01*h)],(107+lvl*5,126+lvl*6,100+lvl*4))
            line([(tx,top),(tx-tw,foot+.01*h)],(146,153,111),.62)
    else:
        for dx,dy,scale in [(.06,.53,.94),(-.16,.61,.75),(.16,.62,.72),(0,.84,.67)]:
            r=w*scale*.68
            cx=tx+dx*h; cy=ty-dy*h
            points=[]
            for a in range(15):
                t=a*math.tau/15
                rr=r*rng.uniform(.79,1.14)
                points.append((cx+rr*math.cos(t),cy+rr*math.sin(t)*.75))
            g=rng.randrange(-7,8)
            poly(points,(148+g,156+g,111+g), (123+g,137+g,103+g))
            line(points[7:13],(167+g,170+g,124+g),.58)
        line([(tx,ty-.2*h),(tx,ty-.42*h),(tx-.13*h,ty-.54*h)],trunk,.49)


def fields(tx,ty):
    for row in range(rng.randint(2,5)):
        a,b=tx+row*5,ty+row*2.6
        length=rng.uniform(12,32); depth=rng.uniform(3.8,7.5)
        shade=rng.choice([(195,189,143),(202,193,150),(184,188,140),(206,197,154)])
        p=[(a,b),(a+length,b-length*.13),(a+length+depth,b+depth*.7-length*.13),(a+depth,b+depth*.7)]
        poly(p,shade,(175,175,131))
        for i in range(2,int(length),2):
            line([(a+i,b-i*.13+.4),(a+i+depth*.8,b+depth*.6-i*.13)],(220,210,166),.45)


if __name__=="__main__":
    im,wet,grove=build_ground()
    draw=ImageDraw.Draw(im)
    for _ in range(42000):
        tx,ty=rng.uniform(LEFT+1,LEFT+W-2),rng.uniform(TOP+1,TOP+H-2)
        water=sample(wet,tx,ty)
        if water < -.8:
            if rng.random()<.4:
                length=rng.uniform(1,9)
                line([(tx,ty),(tx+length*.55,ty-.3),(tx+length,ty)],rng.choice([(197,208,178),(153,181,166),(181,202,182)]),.5)
        elif rng.random()<.42:
            line([(tx,ty),(tx+rng.uniform(.7,2.1),ty-rng.uniform(.1,.7))],rng.choice([(208,201,165),(205,201,170),(191,194,158)]),.5)
    for cx,cy in centers:
        for _ in range(9):
            a=rng.uniform(0,math.tau)
            tx=cx+math.cos(a)*rng.uniform(145,183);ty=cy+math.sin(a)*rng.uniform(81,108)
            if sample(wet,tx,ty)>14: fields(tx,ty)
    trees=[]
    for _ in range(740):
        cx,cy=rng.uniform(LEFT+20,LEFT+W-20),rng.uniform(TOP+20,TOP+H-20)
        if distance_to_town(cx,cy)<.68 or sample(grove,cx,cy)<.28:continue
        kind="pine" if rng.random()<.42 else "round"
        # Micro-groves follow vegetation washes and water edges.
        for j in range(rng.randint(4,15)):
            tx=cx+rng.gauss(0,8);ty=cy+rng.gauss(0,4)
            if not (LEFT+2<tx<LEFT+W-2 and TOP+2<ty<TOP+H-2):continue
            if sample(wet,tx,ty)<2.5 or distance_to_town(tx,ty)<.66:continue
            trees.append((ty,tx,rng.uniform(3.5,9.6),kind))
    for ty,tx,h,kind in sorted(trees):
        tree(tx,ty,h,kind)
    target=Path(__file__).resolve().parents[1]/"static/city/assets/terrain.webp"
    im.save(target,quality=87,method=5)
    print(target, target.stat().st_size)
