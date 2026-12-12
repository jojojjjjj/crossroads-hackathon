const {chromium}=require('playwright'),{spawn}=require('node:child_process'),{once}=require('node:events'),fs=require('node:fs');
(async()=>{
const browser=await chromium.launch({channel:'chrome',headless:true});
const p=await browser.newPage({viewport:{width:1920,height:1080}}),cdp=await p.context().newCDPSession(p);
await p.goto('http://127.0.0.1:18944/city/');
const wait=ms=>p.waitForTimeout(ms);
const labels=p.locator('.atlas-label');
await labels.nth(3).waitFor(); await wait(1200);
const clip=process.argv[2]||'atlas';
const enc=spawn(process.env.FFMPEG||'ffmpeg',['-y','-loglevel','error','-f','image2pipe','-framerate','30','-c:v','mjpeg','-i','-','-c:v','libx264','-threads','3','-preset','veryfast','-crf','14','-pix_fmt','yuv420p',clip+'.mp4'],{stdio:['pipe','inherit','inherit']});
const events=[];let f=0;
const mark=event=>{events.push({frame:f,time:f/30,event});console.log(f,event)};
const snap=async(n=1,still)=>{
if(still&&clip==='opening'&&['focus','zoomed'].includes(still))still=clip+'-'+still;
if(still)await p.screenshot({path:still+'.png'});
const buf=Buffer.from((await cdp.send('Page.captureScreenshot',{format:'jpeg',quality:98})).data,'base64');
for(let i=0;i<n;i++){if(!enc.stdin.write(buf))await once(enc.stdin,'drain');f++}
};
const wheel=async(x,y,delta,n)=>{mark('wheel '+delta);await p.mouse.move(x,y);for(let i=0;i<n;i++){
let ease=t=>(1-Math.cos(Math.PI*t))/2;
await p.mouse.wheel(0,delta*(ease((i+1)/n)-ease(i/n)));await snap()}};
if(['atlas','opening'].includes(clip)){
mark('Atlas');await snap(24,'intro');
await wheel(1730,clip==="atlas"?240:112,-247,192);await snap(24,'zoomed');
mark('Hover Cognition');await labels.nth(3).hover();await wait(350);await snap(45,'focus');
mark('Enter social sciences');await labels.nth(3).click();await p.mouse.move(100,680);await p.locator('.town-row').first().waitFor();await wait(1400);await snap(71,'district');
mark('Choose Cognition, Learning and Language');await p.locator('.town-district').nth(3).click();await wait(650);await snap(54,'learning');
if(clip==='opening'){
 const item=p.locator('[data-paper-id="archive:SOCIAL-0001"]');
 console.log(await item.boundingBox());mark('Hover SOCIAL-0001');await item.hover({timeout:3500});await wait(650);await snap(70,'hover');
 mark('Click building');await item.click();await p.mouse.move(20,920);await p.locator('[data-tab=methods]').waitFor();await wait(1400);await snap(120,'paper');
}
}
if(['social','biomed'].includes(clip)) {
const social=clip==='social',id=social?'SOCIAL-0001':'BIOMED-0011',query=social?'spaced repetition':'Stand More AT';
const search=p.locator('input[name=q]');
mark('Search '+query);await search.click();
for(const ch of query){await p.keyboard.type(ch);await snap(3)}
await snap(60-3*query.length);
await p.keyboard.press('Enter');const locate=p.locator('[data-paper-id="archive:'+id+'"] .lib-pin');await locate.waitFor();await wait(850);mark('Results');await snap(60,clip+'-search');await locate.hover();await wait(220);await snap(15);
mark('Locate');await locate.click();await p.mouse.move(20,900);await p.locator('.town-selection').waitFor();await wait(1300);await snap(69,clip+'-building');
await p.locator('.town-selection').hover();await wait(200);await snap(21);
mark('Open paper');await p.locator('.town-selection').click();await p.locator('[data-tab=methods]').waitFor();await wait(1350);await snap(105,clip+'-paper');
mark('Methods');await p.locator('[data-tab=methods]').click();await wait(380);await snap(90,clip+'-methods');
mark('Evidence');await p.locator('[data-tab=evidence]').click();await wait(380);await snap(60,clip+'-evidence');
const passage=p.locator('.paper-evidence').nth(social?6:15);await passage.hover();await wait(400);await snap(45,clip+'-passage');
mark('Open source passage');await passage.click();await p.mouse.move(20,900);await wait(1850);await snap(135,clip+'-reader');
}
mark('end');enc.stdin.end();const [status]=await once(enc,'exit');if(status)throw Error('ffmpeg '+status);fs.writeFileSync(clip+'.json',JSON.stringify({utc:new Date().toISOString(),version:browser.version(),events},null,2));await browser.close()
})().catch(e=>{console.error(e);process.exit(1)})
