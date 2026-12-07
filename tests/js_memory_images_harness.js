// ابزار توسعه: اجرای منطق جاوااسکریپت بازی memory_images در DOM شبیه‌سازی‌شده (بدون مرورگر).
// ابتدا اسکریپت‌ها را بسازید:  python - <<'X'  (SDK_SCRIPT از runtime.py و SCRIPT از engines/memory_images.py را
// در /tmp/memory_images_sdk.js و /tmp/memory_images_game.js بنویسید)  سپس:  node tests/js_memory_images_harness.js
const fs=require('fs');
const sdk=fs.readFileSync('/tmp/memory_images_sdk.js','utf8'), game=fs.readFileSync('/tmp/memory_images_game.js','utf8');
// deck: 8 pairs, shuffled deterministically
const deck=[0,1,2,3,4,5,6,7,0,1,2,3,4,5,6,7].sort((a,b)=>((a*7+3)%11)-((b*7+3)%11));
const images=[...Array(8)].map((_,i)=>'/img/'+i);
const posted=[], listeners={}, timers=[];
class El{constructor(t){this.tag=t;this.children=[];this.attrs={};this.cls=new Set();this.listeners={};this.textContent='';this.dataset={};
  this.classList={add:c=>this.cls.add(c),remove:c=>this.cls.delete(c),contains:c=>this.cls.has(c)};}
  set className(v){this.cls=new Set(v.split(' ').filter(Boolean))} get className(){return [...this.cls].join(' ')}
  setAttribute(k,v){this.attrs[k]=v} append(...c){this.children.push(...c)} addEventListener(e,f){this.listeners[e]=f}
  querySelector(){return this._front||(this._front=new El('span'))} set innerHTML(v){}
  click(){this.listeners.click&&this.listeners.click()}}
const byId={}; for(const id of['grid','msg','moves','found','left'])byId[id]=new El('div');
const document={body:{dataset:{config:JSON.stringify({deck,images,pairs:8})}},documentElement:{dataset:{}},
  getElementById:id=>byId[id],createElement:t=>new El(t)};
global.document=document; global.window=global; global.GameSDK=undefined;
global.Image=class{constructor(){setTimeout(()=>this.onload&&this.onload(),0)} set src(v){this._s=v}};
global.parent={postMessage:(m)=>posted.push(m)};
global.setTimeout=(f,ms)=>{const t={f,ms,live:true};timers.push(t);return t};
global.clearTimeout=t=>{if(t)t.live=false};
const real=global.setTimeout;
global.addEventListener=(e,f)=>{listeners[e]=f};
global.Number=Number;
(0,eval)(sdk); (0,eval)(game);
const send=(type,extra={})=>listeners.message({source:global.parent,data:{channel:'games-v1',nonce:'n'.repeat(20),type,...extra}});
const flush=async()=>{for(let i=0;i<5;i++){for(const t of timers.filter(t=>t.live&&t.ms<=0)){t.live=false;t.f()};await new Promise(r=>setImmediate(r))}};
const fire=ms=>{for(const t of timers.filter(t=>t.live&&t.ms===ms)){t.live=false;t.f()}};
const assert=(c,m)=>{if(!c){console.error('FAIL:',m);process.exit(1)}else console.log('ok -',m)};
(async()=>{
  const cards=byId.grid.children; assert(cards.length===16,'16 cards rendered');
  send('game:init'); await flush();
  assert(posted.some(m=>m.type==='game:ready'),'ready sent after images preloaded');
  const pos={}; deck.forEach((v,i)=>(pos[v]=pos[v]||[]).push(i));
  // mismatch + rapid clicks while locked
  const a=pos[0][0], b=pos[1][0], c=pos[2][0];
  cards[a].click(); cards[b].click(); cards[c].click(); // third click ignored (locked)
  assert(cards[c].cls.has('up')===false,'third rapid click ignored while pair resolving');
  assert(byId.moves.textContent===Number(1).toLocaleString('fa-IR'),'move counted once');
  cards[a].click(); assert(true,'');
  fire(800); assert(!cards[a].cls.has('up')&&!cards[b].cls.has('up'),'mismatched cards flip back');
  // same card twice
  cards[a].click(); cards[a].click(); assert(byId.moves.textContent===Number(1).toLocaleString('fa-IR'),'same card twice is not a move');
  cards[pos[0][1]].click(); assert(cards[a].cls.has('done')&&cards[pos[0][1]].cls.has('done'),'match stays visible (done)');
  cards[a].click(); assert(true,'');
  // pause blocks
  send('game:pause'); cards[pos[1][0]].click(); assert(!cards[pos[1][0]].cls.has('up'),'clicks ignored while paused'); send('game:resume');
  // finish all
  for(const v of [1,2,3,4,5,6,7]){cards[pos[v][0]].click();cards[pos[v][1]].click()}
  assert(byId.msg.textContent.includes('تبریک'),'completion message');
  fire(1100);
  const fin=posted.find(m=>m.type==='game:finish');
  assert(fin&&Array.isArray(fin.report.flips)&&fin.report.flips.length===18,'finish report sent once with flips ('+(fin&&fin.report.flips.length)+')');
  assert(posted.filter(m=>m.type==='game:finish').length===1,'exactly one finish message');
  assert(byId.left.textContent===Number(0).toLocaleString('fa-IR'),'remaining pairs 0');
})();
