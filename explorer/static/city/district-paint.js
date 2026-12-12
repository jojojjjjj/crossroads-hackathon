// Print the same registered building frame at map scale. All color work is clipped
// to the source alpha; the original silhouette is also used for the ground shadows.
function surface(width,height) {
  const canvas=document.createElement('canvas');
  canvas.width=width;canvas.height=height;
  return canvas;
}

function paperTexture() {
  const size=128, grain=new Float32Array(size*size),wash=new Float32Array(size*size),hatch=new Float32Array(size*size);
  let seed=136511;
  const random=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296)-.5;
  for (let i=0;i<grain.length;i++)grain[i]=random();
  for (const [step,strength] of [[4,.17],[12,.32],[32,.51]]) {
    const n=Math.ceil(size/step), grid=Array.from({length:n*n},random);
    for(let y=0;y<size;y++)for(let x=0;x<size;x++) {
      const ix=Math.floor(x/step),iy=Math.floor(y/step),u=x/step-ix,v=y/step-iy;
      const sample=(dx,dy)=>grid[((iy+dy)%n)*n+(ix+dx)%n];
      wash[y*size+x]+=strength*((1-u)*(1-v)*sample(0,0)+u*(1-v)*sample(1,0)
        +(1-u)*v*sample(0,1)+u*v*sample(1,1));
    }
  }
  // Broken strokes collect on shaded masonry. Their spacing and strength are
  // registered to the frame, so the wash does not shimmer during camera moves.
  for(let i=0;i<390;i++){
    const sx=(random()+.5)*size,sy=(random()+.5)*size,len=2+(random()+.5)*14,k=.3+(random()+.5)*.7;
    for(let j=0;j<len;j++) {
      const x=(Math.floor(sx+j))%size, y=(Math.floor(sy-j*.51)+size)%size;
      hatch[y*size+x]=Math.max(hatch[y*size+x],k);
    }
  }
  return {grain,wash,hatch};
}

function inkFrame(img,texture) {
  const w=img.naturalWidth,h=img.naturalHeight,canvas=surface(w,h);
  const c=canvas.getContext('2d',{willReadFrequently:true});
  c.drawImage(img,0,0);
  const image=c.getImageData(0,0,w,h), data=image.data;
  const luma=new Uint8Array(w*h), top=new Int16Array(w).fill(h), foot=new Int16Array(w).fill(-1);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++) {
    const i=y*w+x,off=i*4;
    if(data[off+3]<32)continue;
    luma[i]=data[off]*.262+data[off+1]*.645+data[off+2]*.093;
    if(data[off+3]>130){if(y<top[x])top[x]=y;foot[x]=y;}
  }
  for(let y=0;y<h;y++)for(let x=0;x<w;x++) {
    const i=y*w+x,j=i*4;
    if(!data[j+3])continue;
    const light=luma[i], r=data[j],g=data[j+1],b=data[j+2];
    const tIndex=(y%128)*128+(x%128);
    const wash=texture.wash[tIndex], grain=texture.grain[tIndex];
    const right=luma[i+1]||light, below=luma[i+w]||light;
    const left=luma[i-1]||light, above=luma[i-w]||light;
    const edge=Math.max(0,Math.max(right,below,left,above)-light);
    // Gentle pigment accumulation along dark timbers, tile seams and shaded eaves.
    const ink=Math.min(19,edge*.24);
    const sky=(1-y/h)*.58+(1-x/w)*.42;
    const bounce=Math.max(0,1-(foot[x]-y)/(h*.32));
    // Compress very dark model shadows towards cool umber. The illuminated planes
    // retain material chroma and gain a warm, irregular paper highlight.
    const stroke=texture.hatch[tIndex]*Math.max(0,(178-light)/178)*14;
    const band=Math.round((light+wash*13)/15)*15-light;
    const value=light*.93+14+sky*14-bounce*8+wash*32+grain*10+band*.24-ink-stroke;
    const warm=Math.max(0,(light-73)/165)*10+sky*4;
    const shade=Math.max(0,1-light/164);
    const chroma=.89+Math.min(.12,Math.max(0,(r-b)/260));
    data[j]=value+(r-light)*chroma+warm*.96-shade*4;
    data[j+1]=value+(g-light)*chroma+warm*.29+shade*3;
    data[j+2]=value+(b-light)*chroma-warm*.85+shade*6;
  }
  c.putImageData(image,0,0);
  return {canvas,top,foot};
}

function printShadows(w,h,top,foot,anchor) {
  // Project each column's occupied silhouette onto the street from the lowest
  // connected base at that x. All roofs cast down and to the right (NW light).
  const pad=Math.ceil(Math.max(w,h)*.45)+5;
  const mask=surface(w+2*pad,h+2*pad);
  const m=mask.getContext('2d');
  m.translate(pad,pad);
  // The roof silhouette can overhang its walls. An eave high above the datum
  // casts onto pavement at the building base, not onto a second copy of the roof.
  const ground=x=>Math.max(foot[x],anchor[1]*h-.13*Math.min(w,h));
  const reach=x=>Math.max(0,ground(x)-top[x]);
  m.fillStyle='#3f4b40';
  m.beginPath();
  for(let x=1;x<w;x++){
    if(foot[x-1]<0||foot[x]<0)continue;
    const prev=x-1,a=reach(prev),b=reach(x);
    m.moveTo(prev,ground(prev));
    m.lineTo(x+.5,ground(x));
    m.lineTo(x+.5+b*.32,ground(x)+b*.115);
    m.lineTo(prev+a*.32,ground(prev)+a*.115);
    m.closePath();
  }
  m.fill();
  const shade=surface(mask.width,mask.height),sc=shade.getContext('2d');
  sc.globalAlpha=.27;sc.filter='blur('+Math.max(1,w*.017)+'px)';sc.drawImage(mask,0,0);
  sc.globalAlpha=.17;sc.filter='blur('+Math.max(.5,w*.004)+'px)';sc.drawImage(mask,0,0);

  // Tighter, denser pigment under the bottom silhouette grounds piers, thresholds,
  // and different sized wings without putting an ellipse across their frontage.
  const seam=surface(mask.width,mask.height),cc=seam.getContext('2d');
  cc.translate(pad,pad);cc.lineCap='round';cc.lineJoin='round';cc.strokeStyle='#473e2d';cc.lineWidth=Math.max(1,w*.022);
  cc.beginPath();
  for(let x=1;x<w;x++) {
    if(foot[x]<0||foot[x-1]<0)continue;
    const depth=reach(x);
    if(depth<h*.10||foot[x]<ground(x)-1||Math.abs(foot[x]-foot[x-1])>h*.12)continue;
    cc.moveTo(x-1,foot[x-1]+h*.002);cc.lineTo(x,foot[x]+h*.002);
  }
  cc.stroke();
  sc.globalAlpha=.50;sc.filter='blur('+Math.max(.7,w*.0075)+'px)';sc.drawImage(seam,0,0);
  return {shade,pad};
}

export function createDistrictPainter() {
  const frames=new WeakMap(),texture=paperTexture();
  function prepared(img,pl) {
    let frame=frames.get(img);
    if(!frame){
      const {canvas,top,foot}=inkFrame(img,texture);
      frame={canvas,...printShadows(canvas.width,canvas.height,top,foot,pl.anchor)};
      frames.set(img,frame);
    }
    return frame;
  }
  function ground(c,img,pl,px,py,ww,hh) {
    const {shade,pad,canvas}=prepared(img,pl);
    const sx=ww/canvas.width, sy=hh/canvas.height;
    c.save();
    c.globalCompositeOperation='multiply';
    c.drawImage(shade,px-pad*sx,py-pad*sy,shade.width*sx,shade.height*sy);
    c.restore();
  }
  function body(c,img,pl,px,py,ww,hh) {
    c.drawImage(prepared(img,pl).canvas,px,py,ww,hh);
  }
  return {ground,body};
}
