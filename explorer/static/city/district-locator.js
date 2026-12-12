import {el} from './ui.js';

const svgNS = 'http://www.w3.org/2000/svg';

function shape(tag, attrs) {
  const node = document.createElementNS(svgNS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

// The map and the marker share the sheet's original pixel coordinate system.
function outline(slot, size) {
  const [width, height] = size;
  const points = slot.polygon.map(([x, y]) => [x * width, y * height]);
  const border = 'M' + points.map(([x, y]) => x + ',' + y).join(' L') + 'Z';
  const svg = shape('svg', {class:'dl-marker', viewBox:'0 0 ' + width + ' ' + height, 'aria-hidden':'true'});
  const dim = shape('path', {
    class:'dl-dim', d:'M0 0H' + width + 'V' + height + 'H0Z ' + border, 'fill-rule':'evenodd'
  });
  const halo = shape('path', {class:'dl-outline-halo', d:border});
  const region = shape('path', {class:'dl-outline', d:border});
  const center = points.reduce(([x,y], [px,py]) => [x + px, y + py], [0,0]);
  const pinRadius = width * .023;
  const pin = shape('g', {
    transform:'translate(' + center[0]/points.length + ',' + center[1]/points.length + ') scale(' + pinRadius + ')'
  });
  pin.append(shape('path', {
    class:'dl-pin',d:'M0 0C-.2-.38-1-1.2-1-1.9a1 1 0 0 1 2 0C1-1.2.2-.38 0 0Z'
  }), shape('circle', {cx:0,cy:-1.9,r:.32,fill:'#fff3d3'}));
  svg.append(dim,halo,region,pin);
  return svg;
}

export function mountDistrictLocator(ctx, domain, stage, mini, sheetControl) {
  const {state, t, signal} = ctx;
  const locator = el('section','district-locator');
  locator.setAttribute('aria-label', t('地图定位','Map location'));
  const controls = el('div','dl-modes');
  controls.setAttribute('role','group');
  controls.setAttribute('aria-label',t('缩略图模式','Inset map mode'));
  const atlasTab = el('button','',t('总图位置','In the atlas'));
  const localTab = el('button','',t('街区地图','District map'));
  atlasTab.type='button';localTab.type='button';controls.append(atlasTab,localTab);

  const frame = el('div','dl-frame');
  const map = el('button','dl-atlas');
  map.type='button';map.disabled=true;
  map.setAttribute('aria-label',t('在研究总图中定位'+domain.label,'Show '+domain.label+' on the research atlas'));
  map.title=map.getAttribute('aria-label');
  const status = el('div','dl-status',t('正在读取图幅…','Loading atlas…'));
  status.setAttribute('role','status');
  const caption = el('span','dl-caption',domain.label);
  frame.append(map,status,mini);
  locator.append(controls,frame);
  if(sheetControl?.parentElement === stage) locator.append(sheetControl);
  locator.append(caption);
  stage.append(locator);

  const selectMode = mode => {
    const atlas = mode !== 'district';
    state.locatorMode = atlas ? 'atlas' : 'district';
    locator.dataset.mode = state.locatorMode;
    atlasTab.setAttribute('aria-pressed',String(atlas));
    localTab.setAttribute('aria-pressed',String(!atlas));
    // Keep measuring the local canvas while it is covered, so the first toggle is immediate.
    mini.setAttribute('aria-hidden',String(atlas));
    mini.tabIndex=atlas ? -1 : 0;
    if(sheetControl) sheetControl.hidden=atlas;
  };
  atlasTab.onclick=()=>selectMode('atlas');
  localTab.onclick=()=>selectMode('district');
  for(const name of ['pointerdown','wheel']) locator.addEventListener(name,e=>e.stopPropagation());
  selectMode(state.locatorMode);
  async function load() {
    try {
      const sheets = await ctx.api('/city/atlas-sheets.json');
      if(signal.aborted) return;
      const sheet = sheets.find(s => s.slots.some(slot => slot.domainId===domain.id));
      if(!sheet) {
        status.textContent=t('该领域尚未标注到总图。','This area has no atlas position yet.');
        return;
      }
      const slot = sheet.slots.find(s => s.domainId===domain.id);
      const image = new Image();
      image.alt='';image.src=sheet.image;image.draggable=false;
      await image.decode();
      if(signal.aborted) return;
      // The padded frame adopts the actual drawing ratio for additional atlas sheets.
      frame.style.aspectRatio=sheet.size.join('/');
      map.append(image,outline(slot,sheet.size));
      locator.dataset.atlasSheet=sheet.id;
      locator.dataset.domainId=domain.id;
      map.onclick=()=>ctx.go('map','',{
        atlasSheet:sheet.id, atlasMarkedArea:domain.id, atlasCamera:{x:.5,y:.5,zoom:1,wholeSheet:true}
      });
      status.hidden=true;map.disabled=false;
    } catch {
      if(!signal.aborted) status.textContent=t('总图插画暂不可用。','Atlas artwork unavailable.');
    }
  }
  load();
}
