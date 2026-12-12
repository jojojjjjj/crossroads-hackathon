// Shared by Blender's export and the live atlas. Coordinates are +X outward, +Y up, +Z forward.
export function fraction(key) {
  let hash = 2166136261;
  for (const character of key) hash = Math.imul(hash ^ character.codePointAt(0), 16777619);
  hash ^= hash >>> 16;
  hash = Math.imul(hash, 0x85ebca6b);
  hash ^= hash >>> 13;
  return (hash >>> 0) / 4294967296;
}

const add = (p, q) => p.map((v, i) => v + q[i]);
const tau = 2 * Math.PI;

export function paperRecord(paper) {
  return {
    id: paper.id, branchKey: paper.branchKey,
    topicPath: (paper.topicPath || []).map(t => typeof t === 'string' ? t : t.key),
    year: paper.year || paper.date?.match(/^\d{4}/)?.[0] || 'undated',
  };
}

// A bough carries several bundles. Each bundle leaves its parent at its own station
// and follows that tangent before curving toward its sector of the crown.
function sectionArc(origin, heading, length, bend, depth, kink, steps) {
  const points = [origin];
  for (let i=0;i<steps;i++) {
    const t=(i+.5)/steps;
    const angle=heading+bend*(t*t*(3-2*t)) + kink*Math.sin(tau*t);
    const dz=depth*(.65+.35*Math.cos(t*Math.PI));
    points.push(add(points.at(-1),[Math.cos(angle)*length/steps,Math.sin(angle)*length/steps,dz*length/steps]));
  }
  return points;
}

function twigJunction(path, proportion) {
  const i=Math.max(2,Math.min(path.length-1,Math.round((path.length-1)*proportion)));
  const p=path[i],q=path[i-2];
  return {i,p,heading:Math.atan2(p[1]-q[1],p[0]-q[0])};
}

function outerBough(art,paper,fork,sample,phase) {
  const route=art.routes[fork];
  const topic=paper.topicPath.slice(1).join('/');
  const sub=topic ? Math.floor(fraction(topic+'|bough')*3) : Math.floor(sample('bough')*3);
  const small=Math.floor(sample('short branch')*3);
  const pair=Math.floor(sample('terminal fork')*2);
  const random=(key)=>fraction(art.form+':'+fork+':'+sub+':'+key);
  const parent=twigJunction(route,[.69,.84,.97][sub]);
  const tilt=[-.77,.66,-.09][sub] * (fork%2?-1:1);
  const sweep=(fork===0||fork===5 ? 1.00 : 1.25) * (.9+.4*random('reach'));
  const second=sectionArc(parent.p,parent.heading,sweep,tilt,(random('depth')-.5)*.46,(random('crook')-.5)*.34,9);
  const notch=twigJunction(second,[.44,.72,1][small]);
  const side=[-.92,.86,.12][small] * (sub%2?-1:1);
  const length=.70+.42*random('secondary length '+small);
  const sideBranch=sectionArc(notch.p,notch.heading,length,side,(random('second depth '+small)-.5)*.56,(random('long grain '+small)-.5)*.32,8);
  const saddle=twigJunction(sideBranch,pair?.86:.56);
  // A cluster opens around the local twig. Limit the terminal angle relative to the
  // radius from the common root; tips can open sideways without curling back into it.
  const radial=Math.atan2(saddle.p[1],saddle.p[0]);
  const delta=Math.atan2(Math.sin(saddle.heading-radial),Math.cos(saddle.heading-radial));
  const outward=radial+Math.max(-1.22,Math.min(1.22,delta+(pair?.44:-.54)));
  const terminal=sectionArc(saddle.p,saddle.heading,.44+.22*random('pair'+small+pair),
    Math.atan2(Math.sin(outward-saddle.heading),Math.cos(outward-saddle.heading)),
    (random('last depth'+small+pair)-.5)*.43,.09*(pair?1:-1),6);
  const tip=twigJunction(terminal,.55+.43*sample('bud'));
  const tipRadius=Math.atan2(tip.p[1],tip.p[0]);
  const bearing=tipRadius+Math.max(-1.27,Math.min(1.27,
    Math.atan2(Math.sin(tip.heading-tipRadius),Math.cos(tip.heading-tipRadius))+(sample('tip bearing')-.5)*1.16));
  const plume=sectionArc(tip.p,bearing,.19+.34*sample('tip length'),(sample('terminal flex')-.5)*.28,
    (sample('tip depth')-.5)*.58,.06,5);
  const control=[...route.slice(0,parent.i),...second.slice(0,notch.i),...sideBranch.slice(0,saddle.i),...terminal.slice(0,tip.i),...plume];
  // Several buried root fans enter the saddle from different depths and bearings.
  const roots=[
    [[-1.48,.43,-.26],[-.83,1.18,-.24],[-.40,.28,.22]],
    [[-1.57,-.83,.05],[-.91,-1.14,.48],[-.72,-.46,.34]],
    [[-1.51,.00,.39],[-1.08,.16,.56],[-.55,-.77,-.12]],
    [[-.89,.91,-.40],[-.52,.93,-.52],[-.46,-.52,-.34]]
  ];
  const rootLane=Math.floor(sample('root lobe')*roots.length);
  const [a,b,c]=roots[rootLane],d=control[8],rootCurve=[];
  for(let i=0;i<10;i++){
    const t=i/10,k=1-t;
    rootCurve.push(a.map((v,j)=>k**3*v+3*k*k*t*b[j]+3*k*t*t*c[j]+t**3*d[j]));
  }
  control.splice(0,8,...rootCurve);
  const rootSpread=Math.sqrt(sample('layer'));
  let distance=0;
  const points=control.map((p,i)=>{
    if(i)distance+=Math.hypot(...p.map((v,j)=>v-control[i-1][j]));
    const d=control[Math.min(i+1,control.length-1)].map((v,j)=>v-control[Math.max(0,i-1)][j]);
    const norm=Math.hypot(d[0],d[1])||1;
    const turn=phase+distance*1.71+.52*Math.sin(distance*1.23+fork*.8);
    const fromBranch=Math.max(0,i-parent.i-2);
    const radius=(.128+.020*Math.sin(distance*1.62))*(.42+.58*Math.exp(-fromBranch*.15))*rootSpread;
    const root=Math.exp(-distance*2.8);
    const across=radius*Math.sin(turn)+root*(sample('root tip')-.5)*.16;
    const along=root*(sample('root extent')-.5)*.72;
    const pocket=Math.max(0,(i-control.length+12)/12);
    const flutter=(sample('tip open')-.5)*.85*pocket*pocket;
    return add(p,[(d[0]*along-d[1]*(across+flutter))/norm,(d[1]*along+d[0]*(across+flutter))/norm,
      radius*Math.cos(turn)+root*.13*(rootLane-1.5)+pocket*(sample('third plane')-.5)*.44]);
  });
  for(let i=points.length-5;i<points.length;i++){
    const q=points[i],p=points[i-1],r=Math.hypot(p[0],p[1]);
    const radial=((q[0]-p[0])*p[0]+(q[1]-p[1])*p[1])/r;
    if(radial<.003){q[0]+=(.003-radial)*p[0]/r;q[1]+=(.003-radial)*p[1]/r;}
  }
  return points;
}

// Microfilaments share the owning paper's vertex group. Each spray grows from a
// point on that fibre and adds surface detail without adding a catalog endpoint.
function filigree(points,sample,phase,color) {
  const threads=[];
  const n=points.length;
  const amount=2+Math.floor(4*sample('cambium'));
  function spray(root,angle,reach,width,order,key){
    const radial=Math.atan2(root[1],root[0]);
    const departure=Math.atan2(Math.sin(angle-radial),Math.cos(angle-radial));
    const head=radial+Math.max(-1.33,Math.min(1.33,departure));
    const wind=(sample(key+' curl')-.5)*.84, depth=(sample(key+' relief')-.5)*.8;
    const path=sectionArc(root,head,reach,wind,depth,(sample(key+' wrinkle')-.5)*.64,order?6:4);
    // Every terminal step continues away from the common root in the screen plane.
    for(let i=1;i<path.length;i++){
      const p=path[i-1],q=path[i],rad=Math.hypot(p[0],p[1]);
      const along=((q[0]-p[0])*p[0]+(q[1]-p[1])*p[1])/rad;
      if(along<.001){q[0]+=(.001-along)*p[0]/rad;q[1]+=(.001-along)*p[1]/rad;}
    }
    const pigment=color.map(c=>c*(.7+.8*sample(key+' light')));
    threads.push({points:path,radii:path.map((_,i)=>width*(1-.78*i/(path.length-1))),color:pigment,phase});
    if(order){
      const junction=twigJunction(path,.53+.18*sample(key+' station'));
      const fork=(sample(key+' side')>.5?1:-1)*(.56+.5*sample(key+' spread'));
      spray(junction.p,junction.heading+fork,reach*.71,width*.61,order-1,key+'L');
      const joint=twigJunction(path,.94);
      spray(joint.p,joint.heading-fork*.38,reach*(.48+.21*sample(key+' reach')),width*.64,order-1,key+'R');
    }
  }
  for(let i=0;i<amount;i++){
    const at=Math.min(n-2,Math.max(2,n-15+Math.floor((i+sample('att'+i))*13/amount)));
    const p=points[at],q=points[at-2],a=Math.atan2(p[1]-q[1],p[0]-q[0]);
    const sign=i%2?1:-1,reach=.27+.39*sample('spray extent'+i);
    spray(p,a+sign*(.29+.69*sample('fray'+i)),reach,.011+.008*sample('fineness'+i),i%3===0?2:1,'spray'+i);
  }
  return threads;
}

// Folded fans carry a branching alpha texture. The supporting surfaces follow
// the filaments in three dimensions and belong to their source paper.
function crownFans(points,sample,phase,art) {
  const fans=[];
  const origin=points.length-18;
  const count=Math.max(2,Math.round((art.crownDensity||3.4)*(.62+.68*sample('flush count'))));
  for(let i=0;i<count;i++){
    const at=Math.min(points.length-2,origin+Math.floor((i+sample('station'+i))*16/count));
    const p=points[at],prev=points[at-2];
    const radial=Math.atan2(p[1],p[0]);
    const head=Math.atan2(p[1]-prev[1],p[0]-prev[0]);
    const delta=Math.atan2(Math.sin(head-radial),Math.cos(head-radial));
    const side=i%2?1:-1;
    const angle=radial+Math.max(-1.16,Math.min(1.16,delta*.73+side*(.12+.71*sample('forklet'+i))));
    const depth=(sample('depth of flush'+i)-.48)*.99;
    const size=(.66+.68*sample('flush span'+i))*(.86+.25*Math.sin(Math.PI*i/count));
    const width=size*(.86+.35*sample('flush breadth'+i));
    const roll=(sample('flush roll'+i)-.5)*1.94;
    const bend=side*(.13+.40*sample('flush bend'+i));
    const tile=Math.floor(8*sample('venation'+i));
    const front=sample('flush light'+i);
    const tier=Math.max(.04,Math.min(1,.34+.38*p[2]+.40*front));
    const pigment=art.cool?[.009+.068*tier,.090+.23*tier,.165+.39*tier]:
      [.005+.067*tier,.095+.30*tier,.039+.16*tier];
    const positions=[],colors=[],uv=[],veins=[],triangles=[];
    const rows=5,cols=4;
    for(let r=0;r<=rows;r++){
      const t=r/rows,heading=angle+bend*t*t;
      const ca=Math.cos(heading),sa=Math.sin(heading);
      for(let j=0;j<=cols;j++){
        const u=j/cols,k=(u-.5)*width;
        const flare=k*(.72+.28*t);
        const ridge=(1-4*(u-.5)**2)*Math.sin(Math.PI*t);
        const skew=size*t+.15*size*ridge;
        const z=size*(depth*t+.27*ridge)+flare*Math.sin(roll+.31*t);
        positions.push([p[0]+ca*skew-sa*flare*Math.cos(roll),p[1]+sa*skew+ca*flare*Math.cos(roll),p[2]+z]);
        // Light passes through the shoulder of the fan, then catches the new growth.
        const exposure=.58+.45*t+.48*ridge+.11*Math.cos(phase+u*4);
        colors.push(pigment.map((c,k)=>Math.min(1,c*exposure*(art.tint?.[k]??1))));
        uv.push([u,t*.48]);
        veins.push([(tile%3+u*.968+.016)/3,(2-Math.floor(tile/3)+t*.968+.016)/3]);
        if(r && j){const n=r*(cols+1)+j;triangles.push([n-cols-2,n,n-cols-1],[n-cols-2,n-1,n]);}
      }
    }
    fans.push({positions,colors,uv,veins,triangles});
  }
  return fans;
}

export function paperFiber(art, paper, includeSurface=true) {
  const {id, topicPath, year} = paper;
  const familyKey = topicPath[0] || year;
  const known = art.topics.indexOf(topicPath[0]);
  const fork = known >= 0 ? known : Math.floor(fraction((topicPath.length ? familyKey : id) + '|fork') * art.routes.length);
  const sample = key => fraction(id + '|' + key);
  const phase = tau * sample('lay');
  const points=outerBough(art,paper,fork,sample,phase);
  const radius=.019+.009*sample('section');
  const radii=points.map((_,i) => {
    const t=i/(points.length-1);
    return radius*(1+.055*Math.sin(11*t+phase))*(1-.38*t*t*t)*Math.min(1,.18+i*.25)*(i===points.length-1?.32:1);
  });
  const colors=[[.006,.052,.063],[.011,.17,.153],[.024,.30,.145],[.062,.44,.213],[.031,.25,.28],[.166,.55,.34]];
  const color=colors[Math.floor(sample('pigment')*colors.length)].slice();
  if (art.cool) {color[0]*=.68;color[1]*=.79;color[2]*=1.55;}
  for(let i=0;i<3;i++)color[i]*=art.tint?.[i]??1;
  if(!includeSurface)return {points,radii,color,phase,fork};
  const threads=filigree(points,sample,phase,color),fans=crownFans(points,sample,phase,art);
  const strand={points,radii,color,phase,fork,threads,fans};
  const grain=(.61+.39*sample('transmission'))*(art.transmission||1);
  function wellLevel(p,through) {
    let level=.055;
    for(const well of art.lightWells || []){
      const dx=p[0]-well.position[0],dy=p[1]-well.position[1];
      const [hx,hy]=well.heading||[1,0],norm=Math.hypot(hx,hy)||1;
      const x=(dx*hx+dy*hy)/(norm*well.spread[0]),y=(dy*hx-dx*hy)/(norm*well.spread[1]),z=(p[2]-well.position[2])/well.spread[2];
      level=Math.max(level,well.power*Math.exp(-x*x-y*y-z*z));
    }
    return (art.cool?.52:.02)+.46*Math.min(1,grain*level*through);
  }
  for(const f of [strand,...threads])f.light=f.points.map(p=>wellLevel(p,1));
  for(const fan of fans)fan.light=fan.positions.map(p=>wellLevel(p,.64+.24*Math.max(0,Math.min(1,p[2]+.4))));
  return strand;
}
