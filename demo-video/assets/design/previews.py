"""Run from demo-video with Pillow on macOS. Design tests only, no reference footage."""
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
out = Path("assets/design")
colors = json.load(open("style.json"))["colors"]
paper, ink, night, green, line = [colors[x] for x in ("paper","ink","night","focus","line")]
def font(size, face):
    name = {"regular":"Arial.ttf","bold":"Arial Bold.ttf","serif":"Baskerville.ttc"}[face]
    return ImageFont.truetype("/System/Library/Fonts/Supplemental/"+name,size)
def txt(x,y,msg,size,face="regular",color=night,anchor="lt"):
    f=font(size,face)
    box=draw.textbbox((x,y),msg,font=f,anchor=anchor)
    assert box[0]>=0 and box[2]<=1920,(msg,box)
    draw.text((x,y),msg,font=f,fill=color,anchor=anchor)
def rule(x,y,x2,color=line,w=2):
    draw.line((x,y,x2,y),fill=color,width=w)
frames=[]
def save(name):
    im.save(out/(name+".png"),compress_level=3)
    frames.append(im.resize((840,472),Image.Resampling.LANCZOS))
atlas=Image.open("assets/atlas/intro.png").convert("RGB")
im=atlas.crop((300,72,1920,984)).resize((1920,1080),Image.Resampling.LANCZOS)
mask=Image.new("L",(1920,1))
mask.putdata([round(241*(1-max(0,min(1,(x-840)/1000))**1.65)**2) for x in range(1920)])
im=Image.composite(Image.new("RGB",im.size,night),im,mask.resize(im.size))
draw=ImageDraw.Draw(im)
txt(100,100,"C R O S S R O A D S",34,"serif",paper)
txt(96,394,"What if the answer",102,"bold",paper)
txt(96,520,"is in another field?",117,"serif",paper)
save("01-atlas")
im=Image.new('RGB',(1920,1080),paper)
draw=ImageDraw.Draw(im)
txt(96,98,"CROSSROADS    /    ILLUSTRATIVE CASE",28,"bold",green)
rule(96,164,1824)
txt(90,285,"Could flashcards teach us",104,"bold")
txt(90,408,"when to stand up?",104,"bold",green)
for idx,(subject,src) in enumerate([("Spaced repetition","SOCIAL-0001"),("Workplace reminders","BIOMED-0011")]):
    x=96+idx*864
    rule(x,756,x+805,green,4)
    txt(x,798,src,28,"bold",green)
    txt(x,855,subject,56,"serif")
txt(96,958,"Proposed transfer    /    Cross-disciplinary library 0.3.2",27,"regular",ink)
save("02-question")
e=json.load(open("evaluation.json"))
im=Image.new('RGB',(1920,1080),paper)
draw=ImageDraw.Draw(im)
txt(96,98,"FORMAL BENCHMARK    /    STOPPED BEFORE SCORING",28,"bold",green)
rule(96,164,1824)
txt(92,226,f'{e["sealed"]} of {e["planned"]} conversations sealed',88,"bold")
txt(96,352,"12 questions   ×   3 workflows   ×   2 runs",42,"regular",ink)
for i in range(0,25,6):
    x=685+i*40
    txt(x,489,str(i),28,"regular",ink,"mt")
    draw.line((x,540,x,828),fill=line,width=2)
for i,a in enumerate(e["arms"]):
    y=582+102*i
    txt(96,y,a["id"],34,"bold",green,"lm")
    txt(164,y,a["label"],36,"regular",night,"lm")
    draw.rectangle((685,y-14,685+40*a["sealed"],y+14),fill=green)
    txt(1820,y,f'{a["sealed"]} / {a["planned"]}',35,'bold',ink,'rm')
txt(685,850,"Sealed conversations per workflow",29,"regular",ink)
rule(96,928,1824)
txt(96,955,e["source"],27,"regular",ink)
save("03-progress")
im=Image.new('RGB',(1920,1080),night)
draw=ImageDraw.Draw(im)
txt(960,346,"Crossroads",176,"serif",paper,"mt")
txt(960,575,"Trace the evidence. Design the next test.",49,"regular",paper,"mt")
txt(960,905,"github.com/jojojjjjj/research-crossroads",33,"regular",paper,"mt")
save("04-end")
im=Image.new('RGB',(1920,1080),line)
draw=ImageDraw.Draw(im)
for i,f in enumerate(frames): im.paste(f,(96+(i%2)*864,44+(i//2)*496))
im.save(out/"board.png")
im.resize((960,540)).save(out/"board-small.jpg",quality=90)
