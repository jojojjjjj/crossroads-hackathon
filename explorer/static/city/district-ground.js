// Local coordinates follow the published lot axes (12, 1.5) and (-3, 7).
// The painted courts decorate those lots; the selectable buildings are drawn separately.
const PLOTS = {columns:4, rows:3};
const SURFACE = {width:78,height:54,left:-39,top:-34,resolution:11};

function seedFor(block) {
  let seed=block.block+17;
  for (const letter of block.domainId) seed=Math.imul(seed,31)+letter.charCodeAt(0);
  return () => ((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
}

export function blockCenter(block) {
  const col=block.lot%4-1.5, row=Math.floor(block.lot/4)-1;
  return {x:block.x-col*12+row*3,y:block.y-row*7-col*1.5};
}

function path(ctx,points,stroke,width) {
  ctx.beginPath();ctx.moveTo(points[0][0],points[0][1]);
  for (const [x,y] of points.slice(1)) ctx.lineTo(x,y);
  ctx.lineWidth=width;ctx.strokeStyle=stroke;ctx.stroke();
}

function polygon(c,points,fill) {
  c.beginPath();c.moveTo(...points[0]);
  for (const p of points.slice(1)) c.lineTo(...p);
  c.closePath();c.fillStyle=fill;c.fill();
}

function paving(c,x,y,w,h,random,palette) {
  c.save();c.globalAlpha*=.52;c.fillStyle=palette;c.fillRect(x,y,w,h);
  // Random ashlar joints are individual stones in an aligned oblique pavement.
  const pitch=.55;
  c.lineWidth=.038;c.strokeStyle='rgba(108,100,75,.43)';c.beginPath();
  for(let yy=y;yy<y+h;yy+=pitch) {
    c.moveTo(x,yy);c.lineTo(x+w,yy);
    for(let xx=x+random()*1.8;xx<x+w;xx+=1.2+random()*1.4){
      c.moveTo(xx,yy);c.lineTo(xx,Math.min(yy+pitch,y+h));
    }
  }
  c.stroke();
  c.fillStyle='#fcf2d81e';
  for(let i=0;i<w*h/9;i++) c.fillRect(x+random()*(w-1),y+random()*(h-.42),.9,.39);
  c.restore();
}

function stoneWall(c,x1,y1,x2,y2,height) {
  polygon(c,[[x1+.16,y1],[x2+.16,y2],[x2+.58,y2+.28],[x1+.58,y1+.28]],'#746f5338');
  polygon(c,[[x1,y1],[x2,y2],[x2,y2-height],[x1,y1-height]],'#b3a68a');
  path(c,[[x1,y1-height],[x2,y2-height]],'#807d66',.28);
  path(c,[[x1-.03,y1-height-.04],[x2-.03,y2-height-.04]],'#ded3b5',.13);
  const n=Math.round(Math.hypot(x2-x1,y2-y1)/1.6);
  c.strokeStyle='#8d866d70';c.lineWidth=.05;c.beginPath();
  for(let i=0;i<=n;i++) {
    const a=i/(n||1),x=x1+(x2-x1)*a,y=y1+(y2-y1)*a;
    c.moveTo(x,y-.03);c.lineTo(x,y-height+.07);
  }
  c.stroke();
}

function lane(c,points,width) {
  const [x,y]=points[0], [endX,endY]=points[points.length-1];
  const tint=c.createLinearGradient(x,y,endX,endY);
  tint.addColorStop(0,'#e0d4b827');tint.addColorStop(.22,'#e0d4b8a1');
  tint.addColorStop(.78,'#e2d6bb9c');tint.addColorStop(1,'#e2d6bb27');
  path(c,points,'#978a712e',width+.22);
  path(c,points,tint,width);
}

// Match the ends of each lane to the next reserved block in the address projection.
export function drawStreetConnections(c,blocks) {
  const centers=blocks.map(blockCenter);
  const key=(x,y)=>x.toFixed(2)+','+y.toFixed(2);
  const exists=new Set(centers.map(p=>key(p.x,p.y)));
  for(const {x,y} of centers) {
    if(exists.has(key(x+60,y+4)))
      lane(c,[[x+20,y+14.4],[x+25,y+14.8],[x+28,y+13],[x+32,y+13],[x+36,y+12.4]],2.55);
    if(exists.has(key(x+12,y+31)))
      lane(c,[[x+19.5,y+14],[x+20,y+18],[x+24,y+20],[x+28,y+20.8],[x+37,y+23.8]],1.65);
  }
}

function makeBlockSurface(block,occupied,images) {
  const canvas=document.createElement('canvas');
  canvas.width=SURFACE.width*SURFACE.resolution;canvas.height=SURFACE.height*SURFACE.resolution;
  const c=canvas.getContext('2d'),random=seedFor(block);
  c.scale(SURFACE.resolution,SURFACE.resolution);c.translate(-SURFACE.left,-SURFACE.top);
  c.lineJoin='round';c.lineCap='round';
  c.save();c.transform(1,.125,-3/7,1,0,0);
  // The common street print shows through a thin wash of compacted earth.
  const tone=['#d3cdab','#d9cfad','#d7c8a4','#d0c7a9'][Math.floor(random()*4)];
  const earth=c.createRadialGradient(0,0,1,0,0,28);
  earth.addColorStop(0,tone+'a8');earth.addColorStop(.68,tone+'5c');earth.addColorStop(1,tone+'00');
  c.save();c.scale(1,.52);c.fillStyle=earth;c.fillRect(-29,-29,58,58);c.restore();
  c.fillStyle='#77865b';
  for(let i=0;i<390;i++){
    c.globalAlpha=.08+random()*.09;
    c.fillRect(-24+random()*48,-10.5+random()*21,.08+random()*.8,.1+random()*.19);
  }
  c.globalAlpha=1;
  for(let row=0;row<PLOTS.rows;row++) {
    const ry=(row-1)*7;
    // Each front door meets an inhabited passage. The row alleys open to the same perimeter lane.
    const seam=ry+3.25;
    paving(c,-24.3,seam-.43,48.8,.89,random,'#e2d4b6');
    for(let col=0;col<PLOTS.columns;col++) {
      const lot=row*4+col,lx=(col-1.5)*12;
      if(!(occupied&(1<<lot))) continue;
      const width=8.5+random()*1.6;
      paving(c,lx-width/2,ry-.7,width,3.5,random,random()>.45?'#e4d9bf':'#d8c9ac');
      paving(c,lx-.68,ry+1.8,1.36,1.55,random,'#e8dcbe');
      stoneWall(c,lx-width/2,ry+2.72,lx-1.05,ry+2.72,.42);
      stoneWall(c,lx+1.05,ry+2.72,lx+width/2,ry+2.72,.42);
      if(col===0||random()>.58)stoneWall(c,lx-width/2,ry-1,lx-width/2,ry+2.68,.55);
      // A few stepped entrances interrupt the wall on every occupied plot.
      for(const dy of [2.46,2.72,2.98])
        path(c,[[lx-.78,ry+dy],[lx+.78,ry+dy]],'#a69c80',.085);
    }
  }
  paving(c,-25.8,-11.2,1.75,23.8,random,'#d9cbb0');
  paving(c,23.7,-11.1,2.1,23,random,'#ded1b1');
  paving(c,-25.8,10.98,51.9,1.85,random,'#dac8a7');
  c.restore();

  function drawGrove(x,y,width) {
    const im=images.grove;
    if (!im?.naturalWidth) return;
    const ht=width*im.naturalHeight/im.naturalWidth;
    c.save();c.translate(x,y);c.scale(random()>.45?1:-1,1);
    c.drawImage(im,-width/2,-ht*.92,width,ht);c.restore();
  }
  function garden(x,y,width,variant){
    const im=images.courts;
    if(!im?.naturalWidth){drawGrove(x,y,width*.69);return;}
    const tw=im.naturalWidth/2,th=im.naturalHeight/2;
    const h=width*th/tw;
    c.drawImage(im,(variant%2)*tw,Math.floor(variant/2)*th,tw,th,x-width/2,y-h*.81,width,h);
  }
  // Several free lots form one neighborhood garden. Limit focal ornaments and avoid adjacent twins.
  const available=[];
  for(let lot=0;lot<12;lot++)if(!(occupied&(1<<lot)))available.push(lot);
  const placed=new Set(), used=new Set();
  const variantOffset=Math.floor(random()*4);
  const cap=available.length>6?2:1;
  let features=0;
  for (const lot of available) {
    if(placed.has(lot))continue;
    const col=lot%4-1.5,row=Math.floor(lot/4)-1;
    const x=col*12-row*3,y=row*7+col*1.5;
    const paired=lot%4!==3 && available.includes(lot+1);
    const nearFeature=[...used].some(other=>Math.abs(lot%4-other%4)+Math.abs(Math.floor(lot/4)-Math.floor(other/4))<2);
    if(features<cap && !nearFeature && (paired || available.length===1 || random()>.5)) {
      garden(x+(paired?4.8:0),y+1.6,paired?15.5:10.9,(variantOffset+features)%4);
      used.add(lot);features++;
      if(paired)placed.add(lot+1);
    } else if(random()>.52) {
      drawGrove(x,y,5.3+random()*3.8);
    } else {
      c.save();c.transform(1,.125,-3/7,1,x,y);
      const verge=c.createRadialGradient(0,.2,.3,0,.2,4.25);
      verge.addColorStop(0,'#96a17bb0');verge.addColorStop(1,'#96a17b00');
      c.fillStyle=verge;c.fillRect(-4.5,-3,9,6);
      for(let j=0;j<80;j++){
        const tx=random()*8.3-4.1,ty=random()*3.15-1.35;
        path(c,[[tx,ty],[tx+.1,ty-.15]],j%2?'#929e7a':'#cbbf91',.11);
      }
      stoneWall(c,-4.3,2,4.4,2,.38);c.restore();
    }
  }
  if(occupied===4095 && block.block%3===0)garden(-27,-4,12.8,(variantOffset+2)%4);
  else drawGrove(-25.7,-3.5,6.5+random()*2.1);
  if(block.block%3!==1)drawGrove(26.3,5.5,6.2+random()*2.2);
  if(random()>.45)drawGrove(-11+random()*8,-12.8,6.4+random()*2);
  return canvas;
}

export function districtGround() {
  const cache=new Map();
  let readyAssets='';
  return function draw(c,block,occupied,images) {
    const current=[images.grove?.naturalWidth,images.courts?.naturalWidth].join(':');
    if(current!==readyAssets){cache.clear();readyAssets=current;}
    const key=block.domainId+'/'+block.block;
    let tile=cache.get(key);
    if(!tile){tile=makeBlockSurface(block,occupied,images);cache.set(key,tile);}
    const center=blockCenter(block);
    c.drawImage(tile,center.x+SURFACE.left,center.y+SURFACE.top,SURFACE.width,SURFACE.height);
  };
}

export function drawEntryWalk(c,p,width,entry) {
  if(!entry)return;
  const height=width*p.size[1]/p.size[0];
  const x=p.x+width*(entry[0]-p.anchor[0]), y=p.y+height*(entry[1]-p.anchor[1]);
  const mouth=[x+entry[2]*1.18,y+entry[3]*1.18];
  const toX=mouth[0]+entry[2]*.6;
  const toY=p.y+3.25+(toX-p.x)*.125;
  lane(c,[[x,y],mouth,[toX,toY]],.72);
}

// A continuous print beneath the lanes. Its coordinates follow the block lattice;
// the same paper is visible through the open joints, grassy verges and courtyards.
export function streetPaper(c, image, domain) {
  const canvas=document.createElement('canvas');
  const w=Math.min(image.naturalWidth,1200), h=Math.round(w*image.naturalHeight/image.naturalWidth);
  canvas.width=w*2;canvas.height=h*2;
  const g=canvas.getContext('2d');
  g.fillStyle='#e2d9c2';g.fillRect(0,0,canvas.width,canvas.height);
  g.globalAlpha=.64;
  g.filter='saturate(.63) brightness(1.07)';
  for (const x of [0,1]) for(const y of [0,1]){
    g.save();g.translate(x?2*w:0,y?2*h:0);g.scale(x?-1:1,y?-1:1);
    g.drawImage(image,0,0,w,h);g.restore();
  }
  const paint=c.createPattern(canvas,'repeat');
  paint.setTransform(new DOMMatrix([60/w,4/w,12/h,31/h,domain.x-18,domain.y-8.75]));
  return paint;
}

// Sprites are normalized source bounds followed by the contact point within those bounds.
const VERGE_FRAMES = [
  [0,0,.464,.443,.42,.92], [.469,.134,.531,.32,.49,.87],
  [0,.456,.439,.544,.46,.91], [.447,.617,.553,.383,.48,.87]
];

export function districtVerges(blocks,occupancy,domain) {
  const objects=[];
  for(const block of blocks) {
    const {x,y}=blockCenter(block);
    const random=seedFor(block), occupied=occupancy.get(domain.id+'/'+block.block)||0;
    const page=Math.floor(block.block/25);
    function plant(tx,ty,frame,width){
      const bank=domain.y+page*940+16.2+(tx-domain.x)/15+.24*Math.sin((tx-domain.x)/20);
      if(Math.abs(ty-bank)<2.65)return;
      objects.push({x:tx,y:ty,frame,width,mirror:random()>.5});
    }
    for(const side of [-1,1]) {
      const tx=x+side*(22+random()*2.6), ty=y+side*2+random()*12-6;
      plant(tx,ty,random()>.55?2:0,5.1+random()*3.6);
      plant(tx+side*2.5,ty+.9,random()>.5?1:3,2.3+random()*1.3);
    }
    for(let lot=0;lot<12;lot++) {
      if(!(occupied&(1<<lot)) || random()>.34)continue;
      const col=lot%4-1.5, row=Math.floor(lot/4)-1;
      const side=random()>.5?1:-1;
      plant(x+col*12-row*3+side*3.3,y+row*7+col*1.5+1.7,
        random()>.5?1:3,1.9+random()*1.9);
    }
  }
  return objects.sort((a,b)=>a.y-b.y);
}

export function drawVerge(c,img,item) {
  if(!img.naturalWidth)return;
  const [x,y,w,h,ax,ay]=VERGE_FRAMES[item.frame];
  const sourceW=w*img.naturalWidth,sourceH=h*img.naturalHeight;
  const height=item.width*sourceH/sourceW;
  c.save();c.translate(item.x,item.y);
  if(item.mirror)c.scale(-1,1);
  c.drawImage(img,x*img.naturalWidth,y*img.naturalHeight,sourceW,sourceH,
    -ax*item.width,-ay*height,item.width,height);
  c.restore();
}
