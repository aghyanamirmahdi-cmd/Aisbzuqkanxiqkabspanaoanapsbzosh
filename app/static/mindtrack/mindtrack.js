import { api, toast as ptoast } from '/static/common.js';

const STATE_URL = '/api/m/mindtrack/state';
const CSS_URL = '/static/mindtrack/mindtrack.css';
let tail = Promise.resolve();   /* صف ذخیره‌سازی: قبل از بارگذاری مجدد، ذخیرهٔ معلق تمام می‌شود */

/* ctx: { userName, isOwner, onLeave(fn) } */
export async function mount(box, ctx = {}) {
  await tail;
  const first = await api('GET', STATE_URL);
  const host = document.createElement('div');
  host.className = 'mt-host';
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = `<link rel="stylesheet" href="${CSS_URL}"><div class="app"><div id="sv"></div><nav id="nav" aria-label="بخش‌های مایندتَرک"></nav><main id="main"></main></div><dialog id="dlg"></dialog>`;
  const $ = s => root.querySelector(s);
  box.replaceChildren(host);
  await new Promise(res => { const l = $('link'); l.addEventListener('load', res); l.addEventListener('error', res); });

  /* تم از پلتفرم گرفته می‌شود (دکمهٔ روشن/تاریک پوستهٔ اصلی) */
  const syncTheme = () => { host.dataset.theme = document.documentElement.dataset.theme || 'light'; };
  syncTheme();
  let booted = false, redraw = () => {};
  const mo = new MutationObserver(() => { syncTheme(); if (booted) redraw(); });
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  /* CSP پلتفرم style="" درون‌خطی را مسدود می‌کند؛ مقدارها با CSSOM اعمال می‌شوند */
  const applySt = n => {
    if (n.nodeType !== 1) return;
    const els = n.matches('[data-st]') ? [n] : []; els.push(...n.querySelectorAll('[data-st]'));
    for (const e of els) { e.style.cssText = e.getAttribute('data-st'); e.removeAttribute('data-st'); }
  };
  new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(applySt))).observe(root, { childList: true, subtree: true });

/* MINDTRACK AI — ماژول پلتفرم. منطق برنامه‌ریزی/مرور/تحلیل از نسخهٔ مستقل برنامه گرفته شده؛
   اینترو، انیمیشن‌ها، داده‌های نمونه و سامانهٔ حساب/همگام‌سازی جداگانه حذف شده‌اند. ورود و حساب را پلتفرم انجام می‌دهد. */
const fa=n=>Number(n).toLocaleString('fa-IR',{maximumFractionDigits:1});
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const uid=()=>Math.random().toString(36).slice(2,9)+Date.now().toString(36);
const ymd=d=>d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');
const addDays=(d,n)=>{const x=new Date(d);x.setDate(x.getDate()+n);return x};
const pdate=(d,o={weekday:'long',day:'numeric',month:'long'})=>new Intl.DateTimeFormat('fa-IR-u-ca-persian',o).format(new Date(d));
const avg=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null;
const toast=(m,e)=>ptoast(m,e);
/* ---------- Engines (source: frontend/engines/learning.js) ---------- */
/* MINDTRACK engines – pure functions, no DOM. Inlined into index.html and unit-tested in Node. */
const SRS_DEFAULTS={firstInterval:1,graduating:[3,7],easyBonus:1.3,hardFactor:1.2,minEase:1.3,maxEase:3,maxInterval:180};
const srsClamp=(x,a,b)=>Math.min(b,Math.max(a,x));
const dateAdd=(s,n)=>{const d=new Date(s+'T12:00:00');d.setDate(d.getDate()+n);return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')};
function makeTopic(name,estMinutes,difficulty){return{id:'t'+Math.random().toString(36).slice(2,9)+Date.now().toString(36),name,estMinutes,difficulty,mastery:3,done:false,learnedAt:null,rev:null,history:[]}}
/* First-time learning is recorded separately from revisions: marking learned only creates the first due date. */
function markLearned(t,today,cfg=SRS_DEFAULTS){t.learnedAt=today;t.done=true;
  const ease=srsClamp(2.0+t.mastery/10*.6-(t.difficulty-5)*.03,cfg.minEase,cfg.maxEase);
  t.rev={ease,interval:cfg.firstInterval,reps:0,lapses:0,due:dateAdd(today,cfg.firstInterval)};return t}
/* rating: 0 forgot, 1 hard, 2 remembered with effort, 3 easy (SM-2 inspired, configurable) */
function reviewTopic(t,rating,today,cfg=SRS_DEFAULTS){const r=t.rev;if(!r)throw new Error('topic not learned yet');
  if(rating===0){r.lapses++;r.reps=0;r.interval=cfg.firstInterval;r.ease-=.2;t.mastery=Math.max(1,t.mastery-1)}
  else if(rating===1){r.interval=Math.max(1,Math.round(r.interval*cfg.hardFactor));r.ease-=.15}
  else{r.reps++;const g=cfg.graduating,b=rating===3?cfg.easyBonus:1;
    r.interval=Math.round((r.reps<=g.length?g[r.reps-1]:r.interval*r.ease)*b);
    if(rating===3){r.ease+=.1;t.mastery=Math.min(10,t.mastery+.5)}}
  r.ease=srsClamp(r.ease,cfg.minEase,cfg.maxEase);r.interval=srsClamp(r.interval,1,cfg.maxInterval);r.due=dateAdd(today,r.interval);
  t.history.push({date:today,rating,interval:r.interval});return t}
const dueTopics=(courses,today)=>courses.filter(c=>!c.archived).flatMap(c=>(c.topics||[]).filter(t=>t.rev&&t.rev.due<=today).map(t=>({c,t})));
const upcomingTopics=(courses,today,days)=>courses.filter(c=>!c.archived).flatMap(c=>(c.topics||[]).filter(t=>t.rev&&t.rev.due>today&&t.rev.due<=dateAdd(today,days)).map(t=>({c,t}))).sort((a,b)=>a.t.rev.due<b.t.rev.due?-1:1);
/* Data migration v1 -> v2. Never mutates its input; the caller must back up the raw v1 data first. */
/* Schema history: 1 = original prototype, 2 = topics/SRS/availability, 3 = sessions carry topicId, 4 = plan items carry topicId + why.
   migrateState never mutates its input, only adds fields, and is idempotent. Sessions recorded before
   schema 3 get topicId:null (their free-text `topic` is kept as is) - links are never guessed. */
function migrateState(state){
  const cur=state&&state.schema;
  if(cur>=4)return{state,changed:false,report:{from:cur,to:cur}};
  const s=JSON.parse(JSON.stringify(state)),from=cur>=2?cur:1;
  const before={courses:s.courses.length,sessions:(s.sessions||[]).length,plan:(s.plan||[]).length};
  if(from<2){
    s.courses.forEach(c=>{c.topics=c.topics||[];c.category=c.category||''});
    const P=s.profile;P.availability=P.availability||Object.fromEntries([0,1,2,3,4,5,6].map(d=>[d,(P.days||[]).includes(d)?[{from:P.studyFrom||'08:00',to:P.studyTo||'20:00'}]:[]]));
    P.prefs=P.prefs||{reading:false,videos:false,problems:false,flashcards:false,activeRecall:false,group:false,teaching:false};
    s.settings=Object.assign({srs:{...SRS_DEFAULTS}},s.settings);s.revisions=s.revisions||[];s.schema=2}
  /* 2 -> 3 */
  if(from<3){s.sessions=(s.sessions||[]).map(x=>({...x,topicId:x.topicId===undefined?null:x.topicId}));s.schema=3}
  /* 3 -> 4: plan items may point to a topic and keep a snapshot of why they were scheduled; old items stay unlinked (never guessed) */
  s.plan=(s.plan||[]).map(x=>({...x,topicId:x.topicId===undefined?null:x.topicId,why:x.why===undefined?null:x.why}));
  s.schema=4;
  const after={courses:s.courses.length,sessions:s.sessions.length,plan:(s.plan||[]).length};
  return{state:s,changed:true,report:{from,to:4,before,after,unlinkedSessions:s.sessions.filter(x=>!x.topicId).length,unlinkedPlanItems:s.plan.length}}}
/* ---- session <-> topic relationship (schema 3) ---- */
const findTopic=(courses,topicId)=>{for(const c of courses||[]){const t=(c.topics||[]).find(x=>x.id===topicId);if(t)return{course:c,topic:t}}return null};
/* Validates that topicId belongs to courseId; returns {topicId,topic(name snapshot)} or null (=> store as unlinked). */
function resolveSessionTopic(courses,courseId,topicId){if(!topicId)return null;
  const c=(courses||[]).find(x=>x.id===courseId),t=c&&(c.topics||[]).find(x=>x.id===topicId);
  return t?{topicId:t.id,topic:t.name}:null}
/* When a topic is deleted its sessions keep their time records and the name snapshot, but lose the link. */
const unlinkTopic=(sessions,topicId)=>(sessions||[]).map(x=>x.topicId===topicId?{...x,topicId:null}:x);
const unlinkPlanTopic=(plan,topicId)=>(plan||[]).map(x=>x.topicId===topicId?{...x,topicId:null}:x);
const sessionsForTopic=(sessions,topicId)=>(sessions||[]).filter(x=>x.topicId===topicId);
if(typeof module!=='undefined')module.exports={SRS_DEFAULTS,makeTopic,markLearned,reviewTopic,dueTopics,upcomingTopics,migrateState,dateAdd,findTopic,resolveSessionTopic,unlinkTopic,unlinkPlanTopic,sessionsForTopic};

/* ---------- Calendar engine (source: frontend/engines/calendar.js) ---------- */
/* MINDTRACK calendar engine – exact start/end times, no overlaps, adaptive redistribution. Pure functions (minutes since midnight). */
const toMin=s=>{const [h,m]=s.split(':').map(Number);return h*60+m};
const toHM=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
/* "07:00-12:00" or "09:00-11:00 class" per line -> [{from,to,label}] with validation */
function parseIntervals(text){const list=[];
  for(const line of String(text||'').split('\n').map(x=>x.trim()).filter(Boolean)){
    const m=line.match(/^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*(.*)$/);
    if(!m)return{list:[],err:`قالب نادرست: «${line}»`};
    const a=+m[1]*60+ +m[2],b=+m[3]*60+ +m[4];
    if(+m[2]>59||+m[4]>59||a>=b||b>1440)return{list:[],err:`بازه نامعتبر: «${line}»`};
    list.push({from:toHM(a),to:toHM(b),label:m[5]})}
  return{list:list.sort((x,y)=>toMin(x.from)-toMin(y.from)),err:null}}
function subtractIntervals(a,b){let out=a.map(x=>[...x]);
  for(const [s,e] of b)out=out.flatMap(([x,y])=>{if(e<=x||s>=y)return[[x,y]];const r=[];if(s>x)r.push([x,s]);if(e<y)r.push([e,y]);return r});
  return out.filter(([x,y])=>y>x).sort((p,q)=>p[0]-q[0])}
const largestWindow=d=>d.windows.reduce((m,[a,b])=>Math.max(m,b-a),0);
/* Per-day state: free windows = availability − fixed busy blocks − already scheduled items (− past time today). */
function buildDays({today,days,nowMin=0,profile,existing,cap}){
  return Array.from({length:days},(_,i)=>{const date=dateAdd(today,i),dow=new Date(date+'T12:00:00').getDay(),
    iv=x=>[toMin(x.from),toMin(x.to)],free=((profile.availability||{})[dow]||[]).map(iv),busy=((profile.busy||{})[dow]||[]).map(iv),
    here=existing.filter(p=>p.date===date),ex=here.filter(p=>p.start).map(p=>[toMin(p.start),toMin(p.end)]);
    let w=subtractIntervals(free,[...busy,...ex]);if(i===0)w=subtractIntervals(w,[[0,nowMin]]);
    return{date,windows:w,n:0,capLeft:cap-here.filter(p=>p.status!=='missed').reduce((s,p)=>s+p.minutes,0)}})}
/* Time-of-day buckets (same boundaries as the twin engine) in minutes. */
const BUCKET_RANGE={night:[0,300],morning:[300,720],afternoon:[720,1020],evening:[1020,1440]};
/* Place one chunk. `prefer` (a bucket id) is a SOFT preference: a window part that fits the whole chunk inside that bucket is used first;
   otherwise the earliest window is used exactly as before. Returns the item plus slotReason: 'best_focus' | 'fallback' (wanted a bucket, none fit) | 'earliest'. */
function placeChunk(d,m,breakMin,prefer){
  let k=-1,start=null,reason='earliest';
  const r=prefer&&BUCKET_RANGE[prefer];
  if(r){for(let i=0;i<d.windows.length;i++){const [a,b]=d.windows[i],s0=Math.max(a,r[0]);if(s0+m<=Math.min(b,r[1])){k=i;start=s0;reason='best_focus';break}}if(k<0)reason='fallback'}
  if(k<0){k=d.windows.findIndex(([a,b])=>b-a>=m);if(k<0)return null;start=d.windows[k][0]}
  const [a,b]=d.windows[k],rest=[];
  if(start-breakMin>a)rest.push([a,start-breakMin]);   /* keep the part before a shifted chunk, with a break */
  rest.push([start+m+breakMin,b]);
  d.windows.splice(k,1,...rest);d.windows=d.windows.filter(([x,y])=>y>x);d.capLeft-=m;d.n++;
  return{date:d.date,start:toHM(start),end:toHM(start+m),minutes:m,slotReason:reason}}
/* Fill the next days sequentially; capacity (realistic study minutes/day) is never exceeded. pick() returns a courseId. */
/* pick() returns a courseId (legacy) or {courseId,topicId,len,prefer,why,slotBasis}. All hard constraints are unchanged; hints only choose among legal options. */
function planWeek(o){const items=[];
  for(const d of buildDays(o))while(d.n<(o.maxN||5)&&d.capLeft>=25){const p=o.pick(),q=typeof p==='object'?p:{courseId:p};
    const want=q.len?Math.max(25,Math.min(q.len,o.len)):o.len,m=Math.min(want,d.capLeft,largestWindow(d));if(m<25)break;
    const it=placeChunk(d,m,o.breakMin,q.prefer);if(!it)break;const {slotReason,...rest}=it;
    items.push({courseId:q.courseId,topicId:q.topicId||null,why:q.why?{...q.why,slot:{reason:slotReason,bucket:q.prefer||null,basis:q.slotBasis||null}}:null,...rest})}
  return items}
/* After a miss: spread the lost minutes over the days with most free room (not simply "tomorrow"). Reports what could not fit. */
function redistribute(o){const days=buildDays(o),items=[];let left=o.minutes;
  const room=d=>d.n>=(o.maxN||5)?0:Math.min(d.capLeft,largestWindow(d));
  while(left>0){const d=days.reduce((b,x)=>room(x)>room(b)?x:b,days[0]),r=room(d);if(r<Math.min(25,left))break;
    let m=Math.min(left,o.len,r);if(left-m>0&&left-m<25&&r>=left)m=left;const it=placeChunk(d,m,o.breakMin);if(!it)break;const {slotReason,...rest}=it;items.push(rest);left-=m}
  return{items,unplaced:left}}
/* Validate a manual edit: 'overlap' | 'busy' | null */
function conflict(profile,items,c,ignoreId){const s=toMin(c.start),e=toMin(c.end),dow=new Date(c.date+'T12:00:00').getDay();
  if(e>1440)return'busy';
  if(((profile.busy||{})[dow]||[]).some(x=>s<toMin(x.to)&&e>toMin(x.from)))return'busy';
  return items.some(p=>p.id!==ignoreId&&p.date===c.date&&p.start&&s<toMin(p.end)&&e>toMin(p.start))?'overlap':null}
if(typeof module!=='undefined')module.exports={toMin,toHM,parseIntervals,subtractIntervals,planWeek,redistribute,conflict};

/* ---------- Analytics engine (source: frontend/engines/analytics.js) ---------- */
/* Data classes, never mixed up:
     observed        – measured by the app (timer minutes, start time, course/topic link)
     self_reported   – typed by the student (focus, fatigue, learning, completed, "harder", notes, distraction tally, estimated minutes)
     estimate        – statistics computed from the above; always carries n, 95% CI, source, period and a reliability level
     interpretation  – cautious reading of estimates; produced only when an estimate supports it (returned as ids + params, text is a UI concern)
   Fewer than MIN_N observations => value is null ("insufficient data"). Nothing is extrapolated, smoothed over gaps or invented. */
const MTAnalytics=(()=>{
const CLASS={OBS:'observed',SELF:'self_reported',EST:'estimate',INT:'interpretation'};
/* Distractions are a tally the student presses during the timer, so they are treated as self-reported, not verified. */
const FIELD_CLASS={start:CLASS.OBS,minutes:CLASS.OBS,courseId:CLASS.OBS,topicId:CLASS.OBS,
  focus:CLASS.SELF,fatigue:CLASS.SELF,learning:CLASS.SELF,harder:CLASS.SELF,completed:CLASS.SELF,distractions:CLASS.SELF,notes:CLASS.SELF};
const classOf=f=>FIELD_CLASS[f]||null;
const MIN_N=5,LEVELS=['insufficient','low','medium','high'];
const sum=a=>a.reduce((s,x)=>s+x,0),mean=a=>a.length?sum(a)/a.length:null;
const sd=a=>{if(a.length<2)return null;const m=mean(a);return Math.sqrt(sum(a.map(x=>(x-m)**2))/(a.length-1))};
/* two-sided 95% Student-t critical values, df = 1..30 (then rounded values for larger df) */
const T95=[0,12.706,4.303,3.182,2.776,2.571,2.447,2.365,2.306,2.262,2.228,2.201,2.179,2.160,2.145,2.131,2.120,2.110,2.101,2.093,2.086,2.080,2.074,2.069,2.064,2.060,2.056,2.052,2.048,2.045,2.042];
const tCrit=df=>df<1?null:df<=30?T95[df]:df<=60?2.02:1.98;
/* ---- local-date helpers (sessions store ISO timestamps; days are the student's local days) ---- */
const pad=n=>String(n).padStart(2,'0');
const ymd=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate());
const addDays=(s,n)=>{const d=new Date(s+'T12:00:00');d.setDate(d.getDate()+n);return ymd(d)};
const dowOf=s=>new Date(s+'T12:00:00').getDay();
const eachDay=(from,to)=>{const out=[];for(let d=from;d<=to&&out.length<3700;d=addDays(d,1))out.push(d);return out};
/* ---- input hygiene: returns usable sessions with a local day (_day); counts what was skipped, never mutates input ---- */
function usable(sessions,{includeDemo=false}={}){
  const out=[];let invalid=0,demoExcluded=0;
  for(const s of Array.isArray(sessions)?sessions:[]){
    const d=s&&new Date(s.start),day=d&&!isNaN(d)?ymd(d):null;
    if(!day||!Number.isFinite(s.minutes)||s.minutes<=0){invalid++;continue}
    if(s.demo&&!includeDemo){demoExcluded++;continue}
    out.push({...s,_day:day})}
  return{sessions:out,invalid,demoExcluded}}
function periodOf(list){if(!list.length)return null;const d=list.map(s=>s._day).sort();return{from:d[0],to:d[d.length-1],days:eachDay(d[0],d[d.length-1]).length}}
const isSim=list=>list.some(s=>s.demo);
/* ---- estimates ---- */
function reliability(n,ci,range){if(n<MIN_N)return LEVELS[0];let k=n<10?1:n<25?2:3;
  if(ci&&range&&(ci.high-ci.low)/2/range>.25)k=Math.max(1,k-1);   /* wide interval relative to the scale => one level lower */
  return LEVELS[k]}
function makeEstimate(o,value,n,ci){
  const rel=value==null?LEVELS[0]:reliability(n,ci,o.range);
  return{kind:'estimate',dataClass:CLASS.EST,metric:o.metric,unit:o.unit||'',value,n,ci,reliability:rel,basedOn:o.basedOn||[],
    source:{fields:o.fields||[],origin:o.simulated?'demo (simulated) session records':'recorded study sessions'},
    period:o.period||null,simulated:!!o.simulated,note:value==null?`insufficient data (n=${n}, at least ${MIN_N} needed)`:'',...(o.extra||{})}}
/* mean with a Student-t 95% interval; o.range = width of the scale (e.g. 9 for 1-10 ratings) used only for the reliability downgrade */
function meanEstimate(values,o){
  const v=(values||[]).filter(Number.isFinite),n=v.length;
  if(n<MIN_N)return makeEstimate(o,null,n,null);
  const m=mean(v),h=tCrit(n-1)*sd(v)/Math.sqrt(n);
  return makeEstimate(o,m,n,{low:m-h,high:m+h,level:.95,method:'t-interval'})}
/* proportion with a Wilson 95% interval */
function proportionEstimate(flags,o){
  const v=(flags||[]).filter(x=>x===true||x===false),n=v.length;
  if(n<MIN_N)return makeEstimate(o,null,n,null);
  const p=v.filter(Boolean).length/n,z=1.96,den=1+z*z/n,c=(p+z*z/(2*n))/den,h=z*Math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den;
  return makeEstimate({...o,range:1},p,n,{low:Math.max(0,c-h),high:Math.min(1,c+h),level:.95,method:'wilson'})}
const nums=(list,f,lo=-Infinity,hi=Infinity)=>list.map(s=>s[f]).filter(x=>Number.isFinite(x)&&x>=lo&&x<=hi);
const rating=(list,f,ctx)=>meanEstimate(nums(list,f,0,10),{metric:f,unit:'/10',basedOn:[CLASS.SELF],fields:[f],range:9,...ctx});
/* ---- moving average of recorded minutes per day ---- */
function movingAverage(sessions,{window=7,today=null,includeDemo=false}={}){
  const list=usable(sessions,{includeDemo}).sessions,period=periodOf(list);
  const base={kind:'series',dataClass:CLASS.EST,metric:'dailyMinutesMovingAverage',unit:'min/day',window,basedOn:[CLASS.OBS],
    source:{fields:['start','minutes'],origin:isSim(list)?'demo (simulated) session records':'recorded study sessions'},simulated:isSim(list),
    note:'Days without a recorded session count as 0 recorded minutes; that is not proof that no studying happened.'};
  if(!list.length)return{...base,points:[],activeDays:0,totalDays:0,period:null,reliability:LEVELS[0]};
  const tot={};list.forEach(s=>{tot[s._day]=(tot[s._day]||0)+s.minutes});
  const to=today&&today>period.to?today:period.to,days=eachDay(period.from,to),vals=days.map(d=>tot[d]||0),points=[];
  let run=0;vals.forEach((v,i)=>{run+=v;if(i>=window)run-=vals[i-window];
    if(i>=window-1)points.push({date:days[i],value:run/window,activeDays:vals.slice(i-window+1,i+1).filter(x=>x>0).length})});
  const activeDays=Object.keys(tot).length;
  return{...base,points,activeDays,totalDays:days.length,period:{from:period.from,to,days:days.length},reliability:points.length?reliability(activeDays,null,null):LEVELS[0]}}
/* ---- weekday comparison (JS getDay: 0 = Sunday). Daily totals include zero days, so n = how many such weekdays the period contains ---- */
function weekdayComparison(sessions,{today=null,includeDemo=false}={}){
  const list=usable(sessions,{includeDemo}).sessions,period=periodOf(list),sim=isSim(list);
  const empty={kind:'comparison',dataClass:CLASS.EST,metric:'weekday',days:[],distinguishable:false,best:null,worst:null,period:null,simulated:sim};
  if(!list.length)return empty;
  const to=today&&today>period.to?today:period.to,per={from:period.from,to,days:eachDay(period.from,to).length},tot={};
  list.forEach(s=>{tot[s._day]=(tot[s._day]||0)+s.minutes});
  const days=[0,1,2,3,4,5,6].map(dow=>{
    const dd=eachDay(per.from,per.to).filter(d=>dowOf(d)===dow),ss=list.filter(s=>dowOf(s._day)===dow);
    return{dow,sessions:ss.length,
      minutes:meanEstimate(dd.map(d=>tot[d]||0),{metric:'minutesPerDay',unit:'min',basedOn:[CLASS.OBS],fields:['start','minutes'],period:per,simulated:sim}),
      focus:rating(ss,'focus',{period:per,simulated:sim})}});
  const ok=days.filter(d=>d.minutes.value!=null).sort((a,b)=>b.minutes.value-a.minutes.value),hi=ok[0],lo=ok[ok.length-1];
  /* "different" only when the 95% intervals do not overlap; otherwise the data cannot tell the weekdays apart */
  const distinguishable=ok.length>=2&&hi.minutes.ci.low>lo.minutes.ci.high;
  return{...empty,days,distinguishable,best:distinguishable?hi.dow:null,worst:distinguishable?lo.dow:null,period:per}}
/* ---- monthly summary: observed totals per month (+ self-reported focus estimate). Partial months are flagged and never compared. ---- */
function monthlySummary(sessions,{today=null,includeDemo=false}={}){
  const list=usable(sessions,{includeDemo}).sessions,sim=isSim(list),by={};
  list.forEach(s=>{(by[s._day.slice(0,7)]??=[]).push(s)});
  const keys=Object.keys(by).sort(),first=keys[0],cur=today?today.slice(0,7):null;
  const rows=keys.map(k=>{const ss=by[k],per=periodOf(ss);
    return{month:k,dataClass:CLASS.OBS,partial:k===first||k===cur,sessions:ss.length,activeDays:new Set(ss.map(s=>s._day)).size,totalMinutes:sum(ss.map(s=>s.minutes)),
      avgFocus:rating(ss,'focus',{period:per,simulated:sim})}});
  const full=rows.filter(r=>!r.partial),mi=k=>+k.slice(0,4)*12+ +k.slice(5,7);
  let comparison=null,reason='need two consecutive complete months (the first data month and the current month are treated as possibly partial)';
  if(full.length>=2){const a=full[full.length-2],b=full[full.length-1];
    if(mi(b.month)-mi(a.month)===1)comparison={from:a.month,to:b.month,deltaMinutes:b.totalMinutes-a.totalMinutes,deltaPct:a.totalMinutes>0?(b.totalMinutes-a.totalMinutes)/a.totalMinutes:null,
      dataClass:CLASS.OBS,note:'observed totals, not a statistical estimate; the cause of any difference is unknown'}}
  return{kind:'monthly',months:rows,comparison,comparisonUnavailableReason:comparison?null:reason,simulated:sim}}
/* ---- per-course learning speed from topic-linked sessions (needs schema 3 links) ----
   timeRatio = recorded minutes on a topic / the student's own minute estimate, for topics marked learned that have linked time.
   Only linked sessions count, so ratios can be too low where earlier time is unlinked; `linkedShare` shows how complete the links are. */
function courseSpeed(courses,sessions,{includeDemo=false,includeArchived=false}={}){
  const all=usable(sessions,{includeDemo}).sessions;
  return(Array.isArray(courses)?courses:[]).filter(c=>includeArchived||!c.archived).map(c=>{
    const cs=all.filter(s=>s.courseId===c.id),sim=isSim(cs),per=periodOf(cs),total=sum(cs.map(s=>s.minutes)),linkedMin=sum(cs.filter(s=>s.topicId).map(s=>s.minutes));
    const topics=(c.topics||[]).map(t=>{const ts=cs.filter(s=>s.topicId===t.id),min=sum(ts.map(s=>s.minutes)),learned=!!t.learnedAt;
      return{topicId:t.id,name:t.name,estMinutes:t.estMinutes||null,learned,sessions:ts.length,linkedMinutes:min,
        timeRatio:learned&&min>0&&t.estMinutes>0?min/t.estMinutes:null,learning:rating(ts,'learning',{period:periodOf(ts),simulated:isSim(ts)})}});
    const ctx={period:per,simulated:sim};
    return{courseId:c.id,name:c.name,period:per,simulated:sim,totalMinutes:total,linkedMinutes:linkedMin,unlinkedMinutes:total-linkedMin,linkedShare:total>0?linkedMin/total:null,topics,
      timeRatio:meanEstimate(topics.map(t=>t.timeRatio).filter(x=>x!=null),{metric:'timeRatio',unit:'x of own estimate',basedOn:[CLASS.OBS,CLASS.SELF],fields:['minutes','topicId','estMinutes'],...ctx}),
      minutesPerLearnedTopic:meanEstimate(topics.filter(t=>t.learned&&t.linkedMinutes>0).map(t=>t.linkedMinutes),{metric:'minutesPerLearnedTopic',unit:'min',basedOn:[CLASS.OBS],fields:['minutes','topicId'],...ctx})}})}
function dataQuality(state,{includeDemo=false}={}){
  const raw=(state&&state.sessions)||[],u=usable(raw,{includeDemo}),list=u.sessions;
  return{sessionsTotal:raw.length,usable:list.length,invalid:u.invalid,demoExcluded:u.demoExcluded,demoIncluded:list.filter(s=>s.demo).length,
    linkedShare:list.length?list.filter(s=>s.topicId).length/list.length:null,period:periodOf(list)}}
/* ---- interpretations: only when the estimate supports them (CI-separated, reliability above "insufficient"/"low" for trends) ---- */
function interpret(r){
  const out=[],add=(id,params,basedOn,rel)=>out.push({kind:'interpretation',dataClass:CLASS.INT,id,params,basedOn,reliability:rel});
  const w=r.estimates.weekday;
  if(w&&w.distinguishable){const hi=w.days.find(d=>d.dow===w.best),lo=w.days.find(d=>d.dow===w.worst);add('weekday_gap',{best:w.best,worst:w.worst},['weekday'],reliability(Math.min(hi.minutes.n,lo.minutes.n),null,null))}
  const m=r.estimates.movingAverage;
  if(m&&m.reliability!=='insufficient'&&m.reliability!=='low'&&m.points.length>m.window){
    const last=m.points[m.points.length-1],prev=m.points[m.points.length-1-m.window];
    if(prev.value>0&&Math.abs(last.value-prev.value)/prev.value>.25)add(last.value>prev.value?'trend_up':'trend_down',{from:prev.value,to:last.value,window:m.window},['dailyMinutesMovingAverage'],m.reliability)}
  r.estimates.courseSpeed.forEach(c=>{const t=c.timeRatio;
    if(t.value!=null&&t.ci&&(t.ci.low>1.2||t.ci.high<.8))add(t.ci.low>1.2?'ratio_over':'ratio_under',{courseId:c.courseId,ratio:t.value},['timeRatio'],t.reliability)});
  return out}
/* ---- everything the UI / digital twin needs, in one structure ---- */
function buildReport(state,{today=null,includeDemo=false}={}){
  const st=state||{},u=usable(st.sessions,{includeDemo}),list=u.sessions,period=periodOf(list),sim=isSim(list),ctx={period,simulated:sim};
  const report={
    meta:{today,includeDemo,simulated:sim,quality:dataQuality(st,{includeDemo})},
    observed:{dataClass:CLASS.OBS,sessions:list.length,totalMinutes:sum(list.map(s=>s.minutes)),activeDays:new Set(list.map(s=>s._day)).size,period,fields:['start','minutes','courseId','topicId']},
    selfReported:{dataClass:CLASS.SELF,note:'Averages of what the student typed; not verified behaviour.',
      focus:rating(list,'focus',ctx),fatigue:rating(list,'fatigue',ctx),learning:rating(list,'learning',ctx),
      completion:proportionEstimate(list.map(s=>s.completed),{metric:'completed',unit:'share',basedOn:[CLASS.SELF],fields:['completed'],...ctx}),
      distractions:meanEstimate(nums(list,'distractions',0),{metric:'distractions',unit:'per session',basedOn:[CLASS.SELF],fields:['distractions'],...ctx})},
    estimates:{avgSessionMinutes:meanEstimate(list.map(s=>s.minutes),{metric:'sessionMinutes',unit:'min',basedOn:[CLASS.OBS],fields:['minutes'],...ctx}),
      movingAverage:movingAverage(st.sessions,{today,includeDemo}),weekday:weekdayComparison(st.sessions,{today,includeDemo}),
      monthly:monthlySummary(st.sessions,{today,includeDemo}),courseSpeed:courseSpeed(st.courses,st.sessions,{includeDemo})}};
  report.interpretations=interpret(report);return report}
return{CLASS,FIELD_CLASS,classOf,MIN_N,tCrit,usable,periodOf,reliability,meanEstimate,proportionEstimate,movingAverage,weekdayComparison,monthlySummary,courseSpeed,dataQuality,interpret,buildReport}})();
if(typeof module!=='undefined')module.exports=MTAnalytics;

/* ---------- Digital-twin engine (source: frontend/engines/twin.js) ---------- */
/* A data-driven summary of how the student has actually studied. It answers a fixed set of questions from recorded data only:
     observations  – what the records show (each with n, 95% interval, source, period, reliability)
     predictions   – clearly separated forecasts with their method, assumptions and prediction interval; produced only with enough history
     interpretations – cautious readings, produced only when the interval evidence supports them
   Nothing is invented: too little data => null values and an explicit "missing" list. Self-reported values (declared hours, plan statuses, ratings) are never
   presented as verified behaviour. This is a statistical model, not a psychologist, and makes no medical or psychological claims. */
const MTTwin=(()=>{
const A=typeof module!=='undefined'?require('./analytics.js'):MTAnalytics,C=A.CLASS,MIN_N=A.MIN_N;
const sum=a=>a.reduce((s,x)=>s+x,0);
const pad=n=>String(n).padStart(2,'0');
const ymd=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate());
const addDays=(s,n)=>{const d=new Date(s+'T12:00:00');d.setDate(d.getDate()+n);return ymd(d)};
const dowOf=s=>new Date(s+'T12:00:00').getDay();
const eachDay=(from,to)=>{const o=[];for(let d=from;d<=to&&o.length<3700;d=addDays(d,1))o.push(d);return o};
const hm=s=>{const m=/^(\d{1,2}):(\d{2})$/.exec(String(s));return m?+m[1]*60+ +m[2]:null};
/* time-of-day buckets by the local start hour */
const BUCKETS=[{id:'night',from:0,to:5},{id:'morning',from:5,to:12},{id:'afternoon',from:12,to:17},{id:'evening',from:17,to:24}];
const bucketOf=h=>BUCKETS.find(b=>h>=b.from&&h<b.to).id;
const LONG_MIN=90;   /* sessions longer than this are "long" */
/* a is credibly higher than b only if both have intervals and they do not overlap */
const higher=(a,b)=>a.value!=null&&b.value!=null&&a.ci.low>b.ci.high;
const obs=(question,o)=>({kind:'observation',question,...o});
const ratingOf=(list,f,ctx)=>A.meanEstimate(list.map(s=>s[f]).filter(x=>Number.isFinite(x)&&x>=0&&x<=10),{metric:f,unit:'/10',basedOn:[C.SELF],fields:[f],range:9,...ctx});
const completionOf=(list,ctx)=>A.proportionEstimate(list.map(s=>s.completed),{metric:'completed',unit:'share',basedOn:[C.SELF],fields:['completed'],...ctx});

function timeOfDay(list,ctx){
  const total=sum(list.map(s=>s.minutes)),rows=BUCKETS.map(b=>{const ss=list.filter(s=>bucketOf(new Date(s.start).getHours())===b.id);
    return{bucket:b.id,sessions:ss.length,minutes:sum(ss.map(s=>s.minutes)),minutesShare:total>0?sum(ss.map(s=>s.minutes))/total:null,focus:ratingOf(ss,'focus',ctx),completion:completionOf(ss,ctx)}});
  const ok=rows.filter(r=>r.focus.value!=null).sort((a,b)=>b.focus.value-a.focus.value);
  const best=ok.length>=2&&ok.slice(1).every(r=>higher(ok[0].focus,r.focus))?ok[0].bucket:null;
  return obs('timeOfDay',{buckets:rows,bestFocusBucket:best,period:ctx.period,simulated:ctx.simulated})}
function sessionLength(list,ctx){
  const g=ss=>({sessions:ss.length,avgMinutes:ss.length?sum(ss.map(s=>s.minutes))/ss.length:null,completion:completionOf(ss,ctx)});
  const short=g(list.filter(s=>s.minutes<=LONG_MIN)),long=g(list.filter(s=>s.minutes>LONG_MIN));
  const better=higher(short.completion,long.completion)?'short':higher(long.completion,short.completion)?'long':null;
  return obs('sessionLength',{thresholdMinutes:LONG_MIN,short,long,higherCompletion:better,period:ctx.period,simulated:ctx.simulated})}
/* declared (self-reported) hours and study weekdays versus what the timer recorded */
function declaredVsObserved(list,profile,today,ctx){
  const tot={};list.forEach(s=>{tot[s._day]=(tot[s._day]||0)+s.minutes});
  const observed=A.meanEstimate(Object.values(tot),{metric:'activeDayMinutes',unit:'min',basedOn:[C.OBS],fields:['start','minutes'],...ctx});
  const P=profile||{},declared=P.dailyHours>0?P.dailyHours*60:null,ci=observed.ci;
  const decl=Array.isArray(P.days)?P.days:[],end=today?addDays(today,-1):(ctx.period?ctx.period.to:null);
  const days=ctx.period&&end?eachDay(ctx.period.from,end).filter(d=>decl.includes(dowOf(d))):[];
  const coverage=A.proportionEstimate(days.map(d=>!!tot[d]),{metric:'declaredStudyDayCoverage',unit:'share',basedOn:[C.SELF,C.OBS],fields:['profile.days','start'],...ctx});
  return obs('declaredVsObserved',{declaredDailyMinutes:{value:declared,dataClass:C.SELF,source:'profile.dailyHours'},observedActiveDayMinutes:observed,
    declaredInsideInterval:declared!=null&&ci?declared>=ci.low&&declared<=ci.high:null,declaredAboveObserved:declared!=null&&ci?declared>ci.high:null,
    studyDayCoverage:coverage,period:ctx.period,simulated:ctx.simulated})}
/* plan items that lie in the past: done/partial count as followed; statuses are marked by the student, so this is self-reported */
function planAdherence(plan,today,ctx){
  const past=(Array.isArray(plan)?plan:[]).filter(p=>p&&p.date&&today&&p.date<today);
  return obs('planAdherence',{adherence:A.proportionEstimate(past.map(p=>p.status==='done'||p.status==='partial'),{metric:'planAdherence',unit:'share',basedOn:[C.SELF],fields:['plan.status'],...ctx}),pastItems:past.length,simulated:ctx.simulated})}
/* naive forecast: next 7 days = mean of the last complete 7-day blocks, with a 95% prediction interval from their spread. Needs >= 4 complete blocks. */
function nextWeek(list,today,ctx){
  const base={kind:'prediction',question:'next7DaysMinutes',method:'mean of previous complete 7-day blocks (naive forecast)',level:.95,
    assumptions:['study behaviour in the coming week resembles recent weeks','no holidays, exams or schedule changes are accounted for'],simulated:ctx.simulated};
  const empty=(k,why)=>({...base,value:null,interval:null,basedOnWeeks:k,reliability:'insufficient',note:why});
  if(!list.length||!today)return empty(0,'no recorded sessions');
  const first=ctx.period.from,tot={};list.forEach(s=>{tot[s._day]=(tot[s._day]||0)+s.minutes});
  const weeks=[];for(let i=0;i<8;i++){const end=addDays(today,-1-7*i),start=addDays(end,-6);if(start<first)break;weeks.push(sum(eachDay(start,end).map(d=>tot[d]||0)))}
  const k=weeks.length;if(k<4)return empty(k,`needs at least 4 complete weeks of history (have ${k})`);
  const m=sum(weeks)/k,sd=Math.sqrt(sum(weeks.map(w=>(w-m)**2))/(k-1)),h=A.tCrit(k-1)*sd*Math.sqrt(1+1/k);
  return{...base,value:m,interval:{low:Math.max(0,m-h),high:m+h},basedOnWeeks:k,reliability:k<8?'low':'medium',note:'',weekTotals:weeks}}   /* never "high": it is a forecast */
function loadCheck(plan,today,forecast){
  const items=(Array.isArray(plan)?plan:[]).filter(p=>p&&p.status==='planned'&&today&&p.date>=today&&p.date<=addDays(today,6)&&hm(p.start)!=null&&hm(p.end)!=null);
  const planned=sum(items.map(p=>hm(p.end)-hm(p.start)));
  const status=forecast.value==null?'unknown':planned>forecast.interval.high?'above':'within';
  return{kind:'prediction',question:'loadCheck',plannedMinutes:planned,plannedItems:items.length,forecast:forecast.value==null?null:{value:forecast.value,interval:forecast.interval},status,
    note:'compares planned minutes of the next 7 days with the forecast range',simulated:forecast.simulated}}
function interpretations(O,P){
  const out=[],add=(id,params,basedOn,reliability)=>out.push({kind:'interpretation',id,params,basedOn,reliability});
  const t=O.timeOfDay;if(t.bestFocusBucket){const b=t.buckets.find(x=>x.bucket===t.bestFocusBucket);add('best_focus_bucket',{bucket:b.bucket},['timeOfDay (self-reported focus)'],b.focus.reliability)}
  const l=O.sessionLength;if(l.higherCompletion)add('length_completion',{higher:l.higherCompletion},['sessionLength (self-reported completion)'],A.reliability(Math.min(l.short.sessions,l.long.sessions)))
  const d=O.declaredVsObserved;if(d.declaredAboveObserved)add('declared_above_observed',{declared:d.declaredDailyMinutes.value,observed:d.observedActiveDayMinutes.value},['declaredVsObserved'],d.observedActiveDayMinutes.reliability);
  const cv=d.studyDayCoverage;if(cv.value!=null&&cv.ci.high<.6)add('low_study_day_coverage',{share:cv.value},['declaredVsObserved'],cv.reliability);
  const a=O.planAdherence.adherence;if(a.value!=null&&a.ci.high<.6)add('low_adherence',{share:a.value},['planAdherence (self-reported statuses)'],a.reliability);
  if(P.loadCheck.status==='above')add('load_above_forecast',{planned:P.loadCheck.plannedMinutes,high:P.next7Days.interval.high},['next7Days forecast'],P.next7Days.reliability);
  return out}
function build(state,{today=null,includeDemo=false}={}){
  const st=state||{},u=A.usable(st.sessions,{includeDemo}),list=u.sessions,period=A.periodOf(list),simulated=list.some(s=>s.demo),ctx={period,simulated};
  const rep=A.buildReport(st,{today,includeDemo});
  const O={timeOfDay:timeOfDay(list,ctx),sessionLength:sessionLength(list,ctx),declaredVsObserved:declaredVsObserved(list,st.profile,today,ctx),planAdherence:planAdherence(st.plan,today,ctx),
    weekday:obs('weekday',{comparison:rep.estimates.weekday,simulated}),courseSpeed:obs('courseSpeed',{courses:rep.estimates.courseSpeed,simulated})};
  const next7Days=nextWeek(list,today,ctx),P={next7Days,loadCheck:loadCheck(st.plan,today,next7Days)};
  /* which questions could not be answered yet, and how much data they have */
  const missing=[];
  if(O.timeOfDay.buckets.every(b=>b.focus.value==null))missing.push({question:'timeOfDay',need:`at least ${MIN_N} rated sessions in a time-of-day bucket`});
  if(O.sessionLength.short.completion.value==null&&O.sessionLength.long.completion.value==null)missing.push({question:'sessionLength',need:`at least ${MIN_N} sessions with a completion answer in a length group`});
  if(O.declaredVsObserved.observedActiveDayMinutes.value==null)missing.push({question:'declaredVsObserved',need:`at least ${MIN_N} days with recorded study`});
  if(O.planAdherence.adherence.value==null)missing.push({question:'planAdherence',need:`at least ${MIN_N} past plan items`});
  if(next7Days.value==null)missing.push({question:'next7DaysMinutes',need:next7Days.note});
  const activeDays=new Set(list.map(s=>s._day)).size;
  return{kind:'digitalTwin',schema:1,today,simulated,
    readiness:{sessions:list.length,activeDays,period,level:A.reliability(list.length),missing,quality:rep.meta.quality},
    observations:O,predictions:P,interpretations:interpretations(O,P),
    limitations:['self_report_unverified','association_not_causation','stable_behaviour_assumed','not_a_psychologist','offline_rules_no_ai'].concat(simulated?['simulated_data']:[])}}
return{BUCKETS,LONG_MIN,bucketOf,build}})();
if(typeof module!=='undefined')module.exports=MTTwin;

/* ---------- Scheduler engine (source: frontend/engines/scheduler.js) ---------- */
/*    Decides WHAT to study (course by weighted priority, then topic) and WHICH time-of-day to prefer. It never decides whether a slot is legal:
   availability, busy times, overlaps, daily capacity and locked items stay enforced by calendar.js. Every decision carries a `why` snapshot.
   Time-of-day preference comes only from MTTwin's self-reported focus ratings and only when the twin found a reliable best bucket. */
const MTScheduler=(()=>{
const DEFAULT_WEIGHTS={importance:.25,urgency:.25,gap:.2,difficulty:.1,workload:.1,performance:.1};
const LABELS={importance:'اهمیت',urgency:'نزدیکی امتحان',gap:'شکاف دانش',difficulty:'سختی',workload:'حجم باقی‌مانده',performance:'عملکرد قبلی'};
const avg=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null;
const doneHours=(c,sessions)=>(c.baseDoneHours||0)+sessions.filter(x=>x.courseId==c.id).reduce((s,x)=>s+x.minutes,0)/60;
/* Same formula as the original priorities(): min-max normalised factors, weighted mean. `now` is injectable for tests. */
function rank({courses,sessions=[],weights=DEFAULT_WEIGHTS,now=new Date()}){
  const cs=(courses||[]).filter(c=>!c.archived);if(!cs.length)return[];
  const raw=cs.map(c=>{const d=c.examDate?Math.ceil((new Date(c.examDate)-now)/864e5):null,
    pl=avg(sessions.filter(x=>x.courseId==c.id&&x.learning).map(x=>x.learning));
    return{c,f:{importance:c.importance,urgency:d==null?0:1/(1+Math.max(0,d)/7),gap:10-c.mastery,difficulty:c.difficulty,
      workload:Math.max(0,c.totalHours-doneHours(c,sessions)),performance:pl==null?5:10-pl}}});
  const keys=Object.keys(DEFAULT_WEIGHTS),norm=k=>{const v=raw.map(r=>r.f[k]),mn=Math.min(...v),mx=Math.max(...v);return r=>mx==mn?.5:(r.f[k]-mn)/(mx-mn)};
  const ns=keys.map(k=>[k,norm(k)]),tw=keys.reduce((s,k)=>s+(weights[k]||0),0)||1;
  return raw.map(r=>{const factors=ns.map(([k,n])=>{const nv=n(r);return{key:k,label:LABELS[k],norm:nv,weight:weights[k]||0,contribution:(weights[k]||0)*nv/tw}});
    return{courseId:r.c.id,c:r.c,score:factors.reduce((s,f)=>s+f.contribution,0),parts:Object.fromEntries(factors.map(f=>[f.key,f.norm])),factors}})
    .sort((a,b)=>b.score-a.score)}
/* Topic inside a course: due spaced-repetition review first (earliest due), else the hardest not-yet-learned topic. `taken` = topic ids already used. */
function pickTopic(course,today,taken=new Set()){
  const ts=(course.topics||[]).filter(t=>!taken.has(t.id));
  const due=ts.filter(t=>t.rev&&t.rev.due<=today).sort((a,b)=>a.rev.due<b.rev.due?-1:1);
  if(due.length)return{topic:due[0],reason:'srs_due'};
  const un=ts.filter(t=>!t.learnedAt&&!t.done).sort((a,b)=>(b.difficulty||0)-(a.difficulty||0));
  return un.length?{topic:un[0],reason:'unlearned_hardest'}:null}
/* Best-focus preference from the twin (or null). Only a reliable, non-null bucket counts; `basis` is kept so the UI can say how sure we are. */
function focusPreference(twin){
  const t=twin&&twin.observations&&twin.observations.timeOfDay;if(!t||!t.bestFocusBucket)return null;
  const row=t.buckets.find(b=>b.bucket===t.bestFocusBucket);
  return{bucket:t.bestFocusBucket,basis:{n:row.focus.n,reliability:row.focus.reliability,source:'self_reported_focus',simulated:!!(twin.simulated)}}}
/* Returns pick() for calendar.planWeek. Same fairness rule as before (score / (1 + minutes already given / 120)); a chunk prefers the best-focus bucket
   when its course is in the upper half of the ranking or is hard (difficulty >= hardFrom). */
function buildPicker({ranked,today,len,twin=null,hardFrom=7,deep=false,baseLen=0,interleave=false}){
  const given={},taken=new Set(),pref=focusPreference(twin),half=Math.ceil(ranked.length/2);let last=null;
  const pen=x=>interleave&&x.courseId===last?.55:1;
  ranked.forEach(r=>given[r.courseId]=0);
  return function pick(){
    const b=ranked.slice().sort((x,y)=>pen(y)*y.score/(1+given[y.courseId]/120)-pen(x)*x.score/(1+given[x.courseId]/120))[0];last=b.courseId;
    const rankNo=ranked.indexOf(b)+1,tp=pickTopic(b.c,today,taken);if(tp)taken.add(tp.topic.id);
    const est=tp&&tp.topic.estMinutes;let L=null,lenWhy=null;
    if(tp&&tp.reason==='srs_due'){L=Math.min(30,est||30);lenWhy='review'}
    else if(est){L=est;lenWhy='topic'}
    else if(deep&&baseLen){L=Math.min(len,Math.max(30,Math.round(baseLen*(.55+.09*(b.c.difficulty||5))/5)*5));lenWhy='difficulty'}
    given[b.courseId]+=L||len;
    const prefer=pref&&(rankNo<=half||b.c.difficulty>=hardFrom)?pref.bucket:null;
    return{courseId:b.courseId,topicId:tp?tp.topic.id:null,len:L,prefer,slotBasis:prefer?pref.basis:null,
      why:{kind:'priority',course:b.c.name,rank:rankNo,score:b.score,factors:b.factors,len:L,lenWhy,
        topic:tp?{id:tp.topic.id,name:tp.topic.name,reason:tp.reason}:null}}}}
return{DEFAULT_WEIGHTS,LABELS,rank,pickTopic,focusPreference,buildPicker}})();
if(typeof module!=='undefined')module.exports=MTScheduler;

/* ---------- Insights engine (source: frontend/engines/insights.js) ---------- */
/* Turns the twin's supported interpretations into language-neutral suggestion cards {id,params,basedOn,reliability,n,evidence,simulated}.
   No new statistics are computed here: n, intervals and reliability come from MTAnalytics/MTTwin. The UI owns all wording.
   A card exists only when the twin's interval evidence supports it; an empty result means "nothing is supported by the data", never "no problem". */
const MTInsights=(()=>{
const DAY=864e5;
function build({twin,courses=[],today}){
  const O=twin.observations,P=twin.predictions,cards=[],sim=!!twin.simulated;
  const add=(id,params,basedOn,reliability,n,evidence)=>cards.push({id,params,basedOn,reliability,n,evidence:evidence||[],simulated:sim});
  for(const i of twin.interpretations){
    if(i.id==='best_focus_bucket'){const b=O.timeOfDay.buckets.find(x=>x.bucket===i.params.bucket);add(i.id,i.params,i.basedOn,i.reliability,b.focus.n,[{key:'focus',estimate:b.focus}])}
    else if(i.id==='length_completion'){const l=O.sessionLength;add(i.id,i.params,i.basedOn,i.reliability,Math.min(l.short.sessions,l.long.sessions),[{key:'completionShort',estimate:l.short.completion},{key:'completionLong',estimate:l.long.completion}])}
    else if(i.id==='declared_above_observed'){const e=O.declaredVsObserved.observedActiveDayMinutes;add(i.id,i.params,i.basedOn,i.reliability,e.n,[{key:'activeDay',estimate:e}])}
    else if(i.id==='low_study_day_coverage'){const e=O.declaredVsObserved.studyDayCoverage;add(i.id,i.params,i.basedOn,i.reliability,e.n,[{key:'coverage',estimate:e}])}
    else if(i.id==='low_adherence'){const e=O.planAdherence.adherence;add(i.id,i.params,i.basedOn,i.reliability,e.n,[{key:'adherence',estimate:e}])}
    else if(i.id==='load_above_forecast')add(i.id,i.params,i.basedOn,i.reliability,P.next7Days.basedOnWeeks,[])}
  /* exams: a direct count of dates the student entered (not a statistical estimate, so no reliability) */
  const t0=today?new Date(today+'T12:00:00').getTime():null,soon=t0==null?[]:courses.filter(c=>!c.archived&&c.examDate).map(c=>({name:c.name,days:Math.ceil((new Date(c.examDate+'T12:00:00').getTime()-t0)/DAY)})).filter(x=>x.days>=0&&x.days<=30);
  if(soon.length>=3)cards.push({id:'exams_soon',params:{items:soon},basedOn:['self_reported_exam_dates'],reliability:null,n:soon.length,evidence:[],simulated:false});
  const sessions=twin.readiness.sessions;
  if(!cards.length)cards.push({id:sessions<5?'few_data':'no_supported_pattern',params:{},basedOn:[],reliability:null,n:sessions,evidence:[],simulated:sim});
  return cards}
return{build}})();
if(typeof module!=='undefined')module.exports=MTInsights;

/* ---------- Data layer ---------- */
const DEFAULT_WEIGHTS={importance:.25,urgency:.25,gap:.2,difficulty:.1,workload:.1,performance:.1};
function emptyState(){return{profile:{name:'',age:20,level:'دانشجو',field:'',term:'',goal:'',wake:'06:30',sleep:'23:30',studyFrom:'07:00',studyTo:'21:00',days:[0,1,2,3,4,5],dailyHours:4,session:60,breakMin:10,focus:5,procrast:5,consistency:5,fatigue:5},courses:[],sessions:[],plan:[],feedback:{},weights:{...DEFAULT_WEIGHTS},timer:null,onboarded:false}}
/* ---------- ذخیره‌سازی روی سرور پلتفرم (به‌جای localStorage): هر کاربر فقط داده خودش را می‌بیند ---------- */
let S;
{const d=first.data;
 if(d&&Array.isArray(d.courses)&&d.profile){const r=migrateState(d);S=r.state;if(r.changed)setTimeout(()=>save(),0)}
 else S=migrateState(emptyState()).state}
let rev=first.rev||0,ver=0,savedVer=0,stat='saved',lastErr='',retryT=0,saveT=0,conflictMine='',pendingImport=null;
const saveChip=()=>stat==='saved'?'<span id="savestat">ذخیره شد ✓</span>':stat==='pending'?'<span id="savestat">در حال ذخیره…</span>':`<span id="savestat" class="err">${esc(lastErr||'ذخیره نشد')}<button data-a="retry" type="button">تلاش مجدد</button></span>`;
const paintStat=()=>{const o=$('#savestat');if(o)o.outerHTML=saveChip()};
const save=()=>{ver++;stat='pending';paintStat();clearTimeout(saveT);saveT=setTimeout(flush,400)};
const flush=()=>{tail=tail.then(doFlush).catch(()=>{});return tail};
async function doFlush(){
  clearTimeout(retryT);const v=ver;if(v===savedVer&&stat==='saved')return;
  try{const r=await api('PUT',STATE_URL,{rev,data:S});rev=r.rev;savedVer=v;lastErr='';stat=ver===v?'saved':'pending'}
  catch(e){if(e.status===409)await onConflict();else{stat='error';lastErr=e.status===413?'حجم داده از حد مجاز بیشتر است':'ذخیره نشد؛ اتصال را بررسی کنید';retryT=setTimeout(flush,8000)}}
  paintStat()}
async function onConflict(){
  const mine=JSON.stringify(S,null,2),cur=await api('GET',STATE_URL);
  if(!cur.data||!Array.isArray(cur.data.courses)){rev=0;stat='pending';retryT=setTimeout(flush,0);return}   /* سرور خالی است: نسخهٔ همین دستگاه می‌ماند */
  conflictMine=mine;rev=cur.rev;const m=migrateState(cur.data);S=m.state;savedVer=ver;stat='saved';if(m.changed)save();
  if(booted){render();modal(`<h3>داده‌ها از دستگاه دیگری به‌روز شده بود</h3><p>نسخهٔ جدیدتر روی سرور بود و جایگزین شد. اگر تغییری از همین دستگاه ذخیره نشده بود، نسخهٔ آن را دانلود کنید و در صورت نیاز با «ورود JSON» برگردانید.</p><div class="row"><button class="btn" data-a="dlmine">دانلود نسخهٔ این دستگاه</button><button class="btn ghost" data-a="close">بستن</button></div>`)}}
const download=(text,name)=>{const u=URL.createObjectURL(new Blob([text],{type:'application/json'})),l=document.createElement('a');l.href=u;l.download=name;l.click();URL.revokeObjectURL(u)};

/* ---------- Academic catalog (preset courses; the user may always type a course by hand instead) ----------
   Line format:  "# group | field | stage"  starts a section; course lines are  name|credits|importance|difficulty|hours|chapter1؛chapter2
   Values are editable suggestions (importance/difficulty 1-10); to add a field or course just add lines here. */
const CATALOG_TXT=`# علوم پزشکی | پزشکی عمومی | علوم پایه
آناتومی اندام‌ها|4|9|8|70|استخوان‌شناسی و مفاصل؛ اندام فوقانی؛ اندام تحتانی؛ عروق و اعصاب اندام‌ها
آناتومی سر و گردن|3|8|8|55|استخوان‌های جمجمه؛ عضلات صورت و گردن؛ حفره دهان و حلق؛ حنجره و بینی؛ چشم و گوش
آناتومی تنه (قفسه سینه، شکم، لگن)|4|9|8|70|دیواره قفسه سینه؛ قلب و ریه؛ دیواره شکم؛ دستگاه گوارش؛ کلیه و مجاری ادراری؛ لگن و پرینه
نوروآناتومی|3|9|9|55|نخاع؛ ساقه مغز؛ مخچه؛ نیمکره‌ها و عقده‌های قاعده‌ای؛ راه‌های حسی و حرکتی؛ اعصاب کرانیال
جنین‌شناسی|2|7|6|30|گامتوژنز و لقاح؛ هفته‌های اول تکامل؛ تکامل قلب و عروق؛ تکامل دستگاه‌ها
بافت‌شناسی|3|7|6|50|بافت‌های پایه؛ قلب و عروق؛ گوارش؛ تنفس و ادراری؛ غدد؛ سیستم عصبی
فیزیولوژی ۱|4|10|8|60|فیزیولوژی سلول و غشا؛ عصب و عضله؛ فیزیولوژی قلب؛ گردش خون و فشار خون؛ خون و انعقاد
فیزیولوژی ۲|4|10|8|60|فیزیولوژی تنفس؛ فیزیولوژی کلیه؛ تعادل اسید و باز؛ فیزیولوژی گوارش؛ غدد درون‌ریز؛ تولیدمثل
فیزیولوژی اعصاب و حواس ویژه|3|9|9|45|سیناپس و انتقال عصبی؛ سیستم حسی؛ سیستم حرکتی؛ مخچه و عقده‌های قاعده‌ای؛ بینایی و شنوایی؛ هیپوتالاموس و خواب
بیوشیمی ۱|3|9|8|55|ساختار آمینواسیدها و پروتئین‌ها؛ آنزیم‌ها؛ متابولیسم کربوهیدرات‌ها؛ چرخه کربس و زنجیره تنفسی
بیوشیمی ۲|3|9|8|55|متابولیسم لیپیدها؛ متابولیسم آمینواسیدها؛ نوکلئوتیدها؛ ملکولی و ژنتیک؛ ویتامین‌ها
ایمنی‌شناسی|3|8|8|45|ایمنی ذاتی؛ ایمنی اکتسابی؛ آنتی‌بادی‌ها؛ حساسیت‌ها؛ نقص ایمنی
میکروب‌شناسی|3|9|8|55|باکتری‌شناسی عمومی؛ کوکسی‌های گرم مثبت؛ گرم منفی‌ها؛ ویروس‌شناسی؛ قارچ‌شناسی
انگل‌شناسی|2|7|6|30|تک‌یاخته‌ها؛ کرم‌ها؛ بندپایان
ژنتیک پزشکی|2|7|7|30
آمار حیاتی و روش تحقیق|2|6|5|30
اخلاق پزشکی|1|4|3|15
# علوم پزشکی | پزشکی عمومی | فیزیوپاتولوژی
پاتولوژی عمومی|3|10|8|55|آسیب و مرگ سلولی؛ التهاب؛ ترمیم؛ همودینامیک؛ نئوپلازی
پاتولوژی اختصاصی|4|10|8|70
فارماکولوژی ۱|3|10|8|55|فارماکوکینتیک؛ فارماکودینامیک؛ اتونوم؛ قلب و عروق
فارماکولوژی ۲|3|10|8|55|آنتی‌بیوتیک‌ها؛ اعصاب و روان؛ غدد؛ داروهای ضد درد و التهاب
فیزیوپاتولوژی قلب و عروق|4|10|8|65|آترواسکلروز و بیماری ایسکمیک؛ نارسایی قلب؛ آریتمی‌ها؛ بیماری‌های دریچه‌ای؛ فشار خون
فیزیوپاتولوژی تنفس|3|9|7|45
فیزیوپاتولوژی گوارش و کبد|4|9|8|60
فیزیوپاتولوژی کلیه و مجاری ادراری|3|9|8|45
فیزیوپاتولوژی غدد و متابولیسم|3|9|8|45
فیزیوپاتولوژی خون و انکولوژی|3|9|8|45
فیزیوپاتولوژی اعصاب|3|9|8|45
فیزیوپاتولوژی روان|2|7|6|30
فیزیوپاتولوژی اسکلتی-عضلانی و روماتولوژی|2|7|7|30
سمیولوژی|3|9|6|45
اپیدمیولوژی و بهداشت عمومی|3|7|5|40
# علوم پزشکی | پزشکی عمومی | کارآموزی (استیجری)
بخش داخلی (کارآموزی)|6|10|8|120
بخش جراحی (کارآموزی)|6|10|8|120
بخش کودکان (کارآموزی)|6|10|8|100
بخش زنان و زایمان (کارآموزی)|5|10|8|90
بخش عفونی (کارآموزی)|3|8|7|50
بخش اعصاب (کارآموزی)|3|8|7|50
بخش روان‌پزشکی (کارآموزی)|3|7|6|45
بخش ارتوپدی (کارآموزی)|3|7|6|45
بخش ارولوژی (کارآموزی)|2|6|6|30
بخش پوست (کارآموزی)|2|6|5|30
بخش چشم (کارآموزی)|2|6|6|30
بخش گوش و حلق و بینی (کارآموزی)|2|6|5|30
بخش رادیولوژی (کارآموزی)|2|6|6|30
بخش قلب (کارآموزی)|3|8|7|45
پزشکی اجتماعی (کارآموزی)|3|6|4|35
# علوم پزشکی | پزشکی عمومی | کارورزی (اینترنی)
داخلی (کارورزی)|4|10|8|90
جراحی (کارورزی)|4|10|8|90
اطفال (کارورزی)|4|10|8|90
زنان و زایمان (کارورزی)|4|10|8|90
اورژانس (کارورزی)|4|10|8|90
روان‌پزشکی (کارورزی)|2|6|6|40
عفونی (کارورزی)|2|7|6|40
پزشکی اجتماعی (کارورزی)|2|6|4|40
# علوم پزشکی | دندان‌پزشکی | علوم پایه
آناتومی سر و گردن (دندان‌پزشکی)|3|9|8|55
مورفولوژی دندان|3|9|7|50
بافت‌شناسی و جنین‌شناسی دهان|3|8|7|45
فیزیولوژی (دندان‌پزشکی)|4|9|8|60
بیوشیمی (دندان‌پزشکی)|3|8|7|50
میکروب‌شناسی و ایمنی‌شناسی|3|8|7|50
پاتولوژی عمومی (دندان‌پزشکی)|3|9|8|50
فارماکولوژی (دندان‌پزشکی)|3|9|8|50
مواد دندانی|3|8|6|45
# علوم پزشکی | دندان‌پزشکی | پیش‌بالینی
فانتوم ترمیمی|3|8|6|60
فانتوم پروتز ثابت|3|8|7|60
فانتوم پروتز متحرک|3|8|7|60
فانتوم اندودنتیکس|2|8|7|45
رادیولوژی دهان و فک و صورت (پیش‌بالینی)|2|8|7|35
پریودانتولوژی (پیش‌بالینی)|2|8|6|35
# علوم پزشکی | دندان‌پزشکی | بالینی
ترمیمی|6|10|7|100
اندودنتیکس|5|10|8|90
پریودانتولوژی|4|9|7|70
جراحی دهان، فک و صورت|5|9|8|80
بیماری‌های دهان|4|9|8|65
رادیولوژی دهان و فک و صورت|3|8|7|45
ارتودنسی|4|8|7|65
دندان‌پزشکی کودکان|4|9|7|65
پروتزهای ثابت|4|9|8|70
پروتزهای متحرک (کامل و پارسیل)|4|9|8|70
ایمپلنت|2|6|7|30
اورژانس‌های دندان‌پزشکی|2|7|6|30
دندان‌پزشکی اجتماعی|2|6|4|30
# علوم پزشکی | داروسازی | عمومی
شیمی دارویی ۱|3|9|8|55
شیمی دارویی ۲|3|9|8|55
فارماکولوژی ۱|3|10|8|55
فارماکولوژی ۲|3|10|8|55
فارماسیوتیکس|3|9|7|50
فارماکوگنوزی|3|8|7|45
بیوشیمی بالینی|3|8|7|45
داروسازی بالینی|3|9|8|50
سم‌شناسی|3|8|7|45
بیوفارماسی و فارماکوکینتیک|3|9|9|50
# علوم پزشکی | پرستاری | عمومی
اصول و مهارت‌های پرستاری|4|10|6|70
پرستاری بزرگسالان ۱|4|10|8|70
پرستاری بزرگسالان ۲|4|10|8|70
پرستاری کودکان|3|9|7|55
پرستاری سلامت جامعه|3|8|5|45
پرستاری بهداشت مادر و نوزاد|3|9|7|50
پرستاری بهداشت روان|3|8|6|45
فارماکولوژی (پرستاری)|2|9|7|35
پرستاری مراقبت‌های ویژه|3|9|8|50
# علوم پزشکی | مامایی | عمومی
بارداری و زایمان ۱|4|10|8|70
بارداری و زایمان ۲|4|10|8|70
بیماری‌های زنان|3|9|7|50
نوزادان|3|9|7|50
بهداشت مادر و کودک|3|8|5|45
مشاوره در مامایی|2|6|4|30
# علوم پزشکی | علوم آزمایشگاهی | عمومی
هماتولوژی|4|10|8|65
بانک خون|3|9|7|45
بیوشیمی بالینی (آزمایشگاه)|4|10|8|65
میکروب‌شناسی تشخیصی|4|10|8|65
ایمونولوژی تشخیصی|3|9|8|50
انگل‌شناسی و قارچ‌شناسی تشخیصی|3|8|7|45
ویروس‌شناسی|2|7|7|35
تکنیک‌های آزمایشگاهی|3|8|6|45
# علوم پزشکی | هوشبری | عمومی
مبانی بیهوشی|4|10|8|65
داروشناسی بیهوشی|3|10|8|50
فیزیولوژی (هوشبری)|3|9|8|50
مراقبت‌های پس از بیهوشی|3|8|6|40
احیای قلبی ریوی|2|8|6|30
# علوم پزشکی | اتاق عمل | عمومی
اصول و فنون اتاق عمل|4|10|7|65
ابزار و وسایل جراحی|3|9|6|45
تکنیک‌های جراحی ۱|4|10|8|65
تکنیک‌های جراحی ۲|4|10|8|65
کنترل عفونت و استریلیزاسیون|2|8|5|30
# علوم پزشکی | فیزیوتراپی | عمومی
آناتومی (فیزیوتراپی)|4|10|8|65
فیزیولوژی (فیزیوتراپی)|3|9|7|50
بیومکانیک|3|9|8|50
الکتروتراپی|3|9|7|45
تمرین‌درمانی|3|9|7|45
ارزیابی و درمان اسکلتی-عضلانی|4|10|8|65
فیزیوتراپی اعصاب|3|9|8|50
# علوم پزشکی | کاردرمانی | عمومی
آناتومی و فیزیولوژی (کاردرمانی)|4|9|7|60
کاردرمانی کودکان|4|10|7|60
کاردرمانی روان|3|9|6|45
اسپلینت و ارتز|3|8|7|45
کاردرمانی بزرگسالان|4|10|7|60
# علوم پزشکی | رادیولوژی | عمومی
فیزیک رادیولوژی|3|9|8|50
آناتومی رادیولوژیک|4|10|8|60
تکنیک‌های تصویربرداری|4|10|7|60
حفاظت در برابر اشعه|2|8|6|30
سی‌تی‌اسکن|3|9|8|45
ام‌آرآی|3|9|9|45
# علوم پزشکی | بهداشت عمومی | عمومی
اپیدمیولوژی|3|10|7|50
آمار حیاتی|3|9|7|50
بهداشت محیط|3|8|5|45
بهداشت حرفه‌ای|3|7|5|40
مدیریت خدمات بهداشتی|3|7|5|40
تغذیه عمومی|2|6|4|30
روش تحقیق|2|7|5|30
# علوم پزشکی | تغذیه | عمومی
بیوشیمی تغذیه|3|9|8|50
اصول تغذیه|3|10|6|45
تغذیه در بیماری‌ها|4|10|8|60
تغذیه جامعه|3|8|5|45
ارزیابی وضعیت تغذیه‌ای|3|9|6|45
علوم و صنایع غذایی|3|7|6|40
# علوم پزشکی | فوریت‌های پزشکی | عمومی
اصول احیا و ترومای پایه|4|10|7|60
فوریت‌های داخلی|4|10|8|60
فوریت‌های جراحی و تروما|4|10|8|60
فوریت‌های کودکان|3|9|7|45
فارماکولوژی اورژانس|3|9|7|45
عملیات اورژانس پیش‌بیمارستانی|3|9|6|45
# علوم پایه و مهندسی | زیست‌شناسی | عمومی
زیست‌شناسی سلولی و مولکولی|4|10|7|60
ژنتیک|4|10|8|60
بیوشیمی|4|10|8|60
میکروب‌شناسی|3|9|7|45
فیزیولوژی جانوری|3|8|7|45
تکامل و زیست‌شناسی جمعیت|3|7|6|40
# علوم پایه و مهندسی | شیمی | عمومی
شیمی عمومی|4|10|6|60
شیمی آلی ۱|4|10|8|60
شیمی آلی ۲|4|10|8|60
شیمی تجزیه|3|9|7|50
شیمی فیزیک|4|10|9|60
شیمی معدنی|3|8|7|45
# علوم پایه و مهندسی | فیزیک | عمومی
مکانیک کلاسیک|4|10|8|60
الکترومغناطیس|4|10|9|60
ترمودینامیک و مکانیک آماری|4|10|9|60
مکانیک کوانتومی|4|10|10|60
ریاضی فیزیک|4|9|9|60
فیزیک مدرن|3|8|8|45
# علوم پایه و مهندسی | مهندسی پزشکی | عمومی
مدارهای الکتریکی|3|9|8|50
سیگنال‌ها و سیستم‌ها|3|10|9|50
بیوالکتریسیته|3|9|8|45
تجهیزات پزشکی|3|9|7|45
پردازش سیگنال‌های زیستی|3|9|9|50
تصویربرداری پزشکی|3|9|8|45
# علوم پایه و مهندسی | مهندسی کامپیوتر | عمومی
ساختمان داده‌ها|3|10|8|55
الگوریتم‌ها|3|10|9|55
برنامه‌نویسی پیشرفته|3|9|7|50
سیستم‌عامل|3|10|8|55
پایگاه داده|3|9|7|50
شبکه‌های کامپیوتری|3|9|7|50
معماری کامپیوتر|3|9|8|50
هوش مصنوعی|3|8|8|50
# علوم پایه و مهندسی | مهندسی برق | عمومی
مدارهای الکتریکی ۱|3|10|8|50
مدارهای الکتریکی ۲|3|10|8|50
الکترونیک ۱|3|10|8|50
الکترونیک ۲|3|9|8|50
سیگنال‌ها و سیستم‌ها (برق)|3|10|9|50
کنترل خطی|3|10|9|50
الکترومغناطیس مهندسی|3|9|9|50
# علوم پایه و مهندسی | مهندسی شیمی | عمومی
ترمودینامیک مهندسی شیمی|3|10|9|55
مکانیک سیالات|3|10|8|50
انتقال حرارت|3|10|8|50
انتقال جرم|3|10|9|50
طراحی راکتور|3|10|9|50
کنترل فرآیند|3|8|8|45
# علوم پایه و مهندسی | مهندسی مواد | عمومی
علم مواد|3|10|7|50
ترمودینامیک مواد|3|10|9|50
خواص مکانیکی مواد|3|9|8|45
خوردگی|3|8|7|45
متالورژی فیزیکی|3|9|8|50
سرامیک و پلیمر|3|8|7|45
# علوم پایه و مهندسی | نانوتکنولوژی | عمومی
مبانی نانوفناوری|3|10|7|50
نانومواد|3|10|8|50
روش‌های مشخصه‌یابی نانومواد|3|9|8|45
نانوزیست‌فناوری|3|8|8|45
نانوالکترونیک|3|8|9|45
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۱
مقدمات علوم تشریح (نظری و عملی)
بیوشیمی سلول (نظری و عملی)
فیزیولوژی سلول
اصول اپیدمیولوژی
آداب پزشکی ۱
زبان انگلیسی عمومی
اندیشه اسلامی ۱
ادبیات فارسی
آیین زندگی (اخلاق کاربردی)
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۲
علوم تشریح اسکلتی و عضلانی (نظری و عملی)
علوم تشریح تنفس (نظری و عملی)
فیزیولوژی تنفس (نظری و عملی)
علوم تشریح قلب و عروق (نظری و عملی)
فیزیولوژی قلب (نظری و عملی)
اصول خدمات سلامت
فیزیولوژی گردش خون (نظری و عملی)
آداب پزشکی ۲
بیوشیمی دیسیپلین (نظری و عملی)
زبان تخصصی ۱
دانش خانواده و جمعیت
تربیت بدنی ۱ (آمادگی جسمانی)
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۳
علوم تشریح اعصاب (نظری و عملی)
فیزیولوژی اعصاب و حواس ویژه (نظری و عملی)
علوم تشریح حواس ویژه (نظری و عملی)
علوم تشریح سر و گردن (نظری و عملی)
انگل‌شناسی (نظری و عملی)
قارچ‌شناسی پزشکی (نظری و عملی)
ایمنی‌شناسی پزشکی (نظری و عملی)
آداب پزشکی ۳
زبان تخصصی ۲
انقلاب اسلامی ایران
تربیت بدنی ۲
درس انتخابی (اعلام توسط واحد علوم پایه)
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۴
علوم تشریح غدد درون‌ریز (نظری و عملی)
بیوشیمی هورمون‌ها
فیزیولوژی غدد و تولیدمثل (نظری و عملی)
علوم تشریح گوارش (نظری و عملی)
فیزیولوژی گوارش (نظری و عملی)
فیزیولوژی خون (نظری و عملی)
علوم تشریح ادراری تناسلی (نظری و عملی)
فیزیولوژی کلیه (نظری و عملی)
تاریخ امامت
تفسیر موضوعی نهج‌البلاغه
بیوشیمی کلیه
باکتری‌شناسی پزشکی (نظری و عملی)
آداب پزشکی ۴
ویروس‌شناسی
ایمنی‌شناسی پزشکی (نظری و عملی) - ترم ۴
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۵
روانشناسی سلامت
ژنتیک پزشکی
انسان در اسلام
فرهنگ و تمدن اسلام و ایران
ایمنی‌شناسی پزشکی (نظری و عملی) - ترم ۵
فیزیک پزشکی (نظری و عملی)
پاتولوژی عمومی (نظری و عملی)
اصول پایه فارماکولوژی پزشکی
اصول کلی تغذیه
حوادث و بلایا
درس انتخابی (علوم پایه) - ترم ۵
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۶
استدلال بالینی در رویکرد به علائم و نشانه‌های شایع
مقدمات بیماری‌های قلب و عروق
مقدمات بیماری‌های تنفس
مقدمات بیماری‌های خون
مقدمات بیماری‌های گوارش و کبد
مقدمات بیماری‌های غدد و متابولیسم
مقدمات بیماری‌های روماتولوژی
پاتولوژی دستگاه قلب و عروق
پاتولوژی دستگاه تنفس
پاتولوژی دستگاه گوارش
پاتولوژی کبد و مجاری صفراوی
پاتولوژی بیماری‌های خون و غدد درون‌ریز
پاتولوژی پوست، استخوان‌ها، نسج نرم و مفاصل
فارماکولوژی داروهای قلب و عروق و ریه
فارماکولوژی داروهای گوارش، خون و روماتولوژی
فارماکولوژی داروهای آندوکرین
ایمنی‌شناسی بالینی
آمار پزشکی
# علوم پزشکی | پزشکی عمومی (چارت شهید بهشتی) | ترم ۷
مقدمات بیماری‌های کلیه
مقدمات بیماری‌های کودکان
مقدمات بیماری‌های جراحی
مقدمات بیماری‌های اعصاب
مقدمات بیماری‌های روانپزشکی
مقدمات بیماری‌های عفونی
پاتولوژی دستگاه تناسلی، مجاری ادراری تحتانی و پستان
پاتولوژی دستگاه اعصاب مرکزی و محیطی
پاتولوژی کلیه و مجاری ادراری فوقانی
فارماکولوژی داروهای ضدمیکروبی
فارماکولوژی داروهای دستگاه اعصاب و روان
پاتولوژی بالینی
شرح حال و معاینه فیزیکی (شماره ناخوانا) (نظری و کارآموزی)
شرح حال و معاینه فیزیکی ۳ (نظری و کارآموزی)
`;
const CATALOG=(()=>{const fields=[];let f=null,st=null;
  CATALOG_TXT.split('\n').forEach(line=>{line=line.trim();if(!line)return;
    if(line[0]==='#'){const[g,fn,sn]=line.slice(1).split('|').map(x=>x.trim());
      f=fields.find(x=>x.name===fn&&x.group===g);if(!f){f={group:g,name:fn,stages:[]};fields.push(f)}
      st={name:sn,courses:[]};f.stages.push(st);return}
    if(!st)return;const p=line.split('|'),n=p[0].trim();if(!n)return;
    st.courses.push({key:f.name+'|'+n,name:n,credits:+p[1]||0,importance:+p[2]||5,difficulty:+p[3]||5,hours:+p[4]||30,chapters:(p[5]||'').split('؛').map(x=>x.trim()).filter(Boolean)})});
  return fields})();
const catFind=key=>{for(const f of CATALOG)for(const s of f.stages){const c=s.courses.find(x=>x.key===key);if(c)return{field:f,stage:s,course:c}}return null};
function catPicker(){const groups=[...new Set(CATALOG.map(f=>f.group))];
  return`<div data-st="border:1px dashed var(--line);border-radius:10px;padding:10px;margin-bottom:12px"><b>انتخاب از فهرست آماده</b>
  <div class="f"><label>رشته<select name="cat_field"><option value="">— انتخاب رشته —</option>${groups.map(g=>`<optgroup label="${esc(g)}">${CATALOG.map((f,i)=>f.group===g?`<option value="${i}">${esc(f.name)}</option>`:'').join('')}</optgroup>`).join('')}</select></label>
  <label>درس<select name="cat_course" disabled><option value="">— ابتدا رشته را انتخاب کنید —</option></select></label></div>
  <label id="cat_chw" hidden data-st="color:var(--ink)"><input type="checkbox" name="cat_topics" checked> افزودن فصل‌های پیشنهادی این درس (<span id="cat_chn"></span> فصل)</label>
  <input type="hidden" name="catalogId"><p class="mut" data-st="margin:0">درس شما در فهرست نیست؟ نامش را مستقیم در «نام درس» بنویسید و بقیه موارد را دستی وارد کنید. مقادیر انتخاب‌شده پیشنهادی‌اند و قابل ویرایش.</p></div>`}
root.addEventListener('change',e=>{const n=e.target.name,fm=e.target.form;if(!fm||!fm.matches('form[data-f=course]'))return;
  if(n==='cat_field'){const cs=fm.elements.cat_course,f=CATALOG[e.target.value],have=new Set(S.courses.map(c=>c.name));
    cs.innerHTML=f?'<option value="">— انتخاب درس —</option>'+f.stages.map(s=>`<optgroup label="${esc(s.name)}">${s.courses.map(c=>`<option value="${esc(c.key)}" ${have.has(c.name)?'disabled':''}>${esc(c.name)}${have.has(c.name)?' (قبلاً اضافه شده)':''}</option>`).join('')}</optgroup>`).join(''):'<option value="">— ابتدا رشته را انتخاب کنید —</option>';
    cs.disabled=!f;fm.elements.catalogId.value='';$('#cat_chw').hidden=true}
  if(n==='cat_course'){const r=catFind(e.target.value),E=fm.elements;fm.elements.catalogId.value=r?r.course.key:'';
    if(!r){$('#cat_chw').hidden=true;return}const c=r.course;E.name.value=c.name;if(E.credits)E.credits.value=c.credits;E.importance.value=c.importance;E.difficulty.value=c.difficulty;E.totalHours.value=c.hours;
    $('#cat_chw').hidden=!c.chapters.length;$('#cat_chn').textContent=fa(c.chapters.length)}});

/* ---------- Course model ---------- */
const cName=id=>(S.courses.find(c=>c.id==id)||{name:'؟'}).name;
const doneHours=c=>c.baseDoneHours+S.sessions.filter(x=>x.courseId==c.id).reduce((s,x)=>s+x.minutes,0)/60;
const progress=c=>Math.min(100,Math.round(doneHours(c)/Math.max(1,c.totalHours)*100));
const daysTo=c=>c.examDate?Math.ceil((new Date(c.examDate)-new Date())/864e5):null;

/* ---------- Weighted priority (transparent, min-max normalised) ---------- */
function priorities(){return MTScheduler.rank({courses:S.courses,sessions:S.sessions,weights:S.weights}).map(r=>({c:r.c,courseId:r.courseId,score:r.score,parts:r.parts,factors:r.factors}))}

/* ---------- Behavioural analytics ---------- */
function stats(){
  const ss=S.sessions,n=ss.length,days={};
  ss.forEach(x=>{const k=ymd(new Date(x.start));days[k]=(days[k]||0)+x.minutes});
  const dayVals=Object.values(days),bucket=h=>h<12?'صبح':h<17?'بعدازظهر':'عصر/شب';
  const byB={};ss.forEach(x=>{(byB[bucket(new Date(x.start).getHours())]??=[]).push(x.focus)});
  const long=ss.filter(x=>x.minutes>90),short=ss.filter(x=>x.minutes<=90);
  const pl=S.plan.filter(p=>p.status!='planned'||p.date<ymd(new Date())),pastPlan=pl.filter(p=>p.date<=ymd(new Date()));
  const recent=ss.slice().sort((a,b)=>a.start<b.start?1:-1).slice(0,5);
  return{n,days,effectiveMin:avg(dayVals),avgSession:avg(ss.map(x=>x.minutes)),byB,longDone:avg(long.map(x=>+x.completed)),shortDone:avg(short.map(x=>+x.completed)),longN:long.length,
    adherence:pastPlan.length>=3?pastPlan.filter(p=>p.status=='done'||p.status=='partial').length/pastPlan.length:null,planN:pastPlan.length,avgFocus:avg(ss.map(x=>x.focus)),recentFatigue:avg(recent.map(x=>x.fatigue))};
}
const conf=n=>n<10?'کم':n<25?'متوسط':'زیاد';
/* Suggestion cards (stage 3d-2): built by MTInsights from the twin result; this function only adds Persian wording and the user's feedback filter. */
const EVFA={focus:'تمرکز خودگزارشی در این بازه',completionShort:'تکمیل جلسه‌های کوتاه',completionLong:'تکمیل جلسه‌های بلند',activeDay:'میانگین دقیقه در روز فعال',coverage:'پوشش روزهای مطالعه',adherence:'پایبندی به برنامه'};
const ACTFA={best_focus_bucket:'سخت‌ترین درس را در همین بازه بگذارید؛ زمان‌بند هم وقتی این الگو قابل‌اعتماد باشد آن را ترجیح می‌دهد.',length_completion:'کارهای بزرگ را به جلسه‌های کوتاه‌تر (حدود ۴۵ تا ۷۵ دقیقه) تقسیم کنید.',
  declared_above_observed:'ساعت روزانه اعلامی را به ظرفیت ثبت‌شده نزدیک‌تر کنید؛ برنامه‌ها همین حالا بر پایه ظرفیت واقعی ساخته می‌شوند.',low_study_day_coverage:'بازه‌های آزاد یا روزهای مطالعه را با روزهایی که واقعاً مطالعه می‌کنید هماهنگ کنید.',
  low_adherence:'ظرفیت روزانه را کمتر کنید؛ برنامه کوتاه‌تر ولی ثابت‌تر بهتر از برنامه سنگین است.',load_above_forecast:'بار هفته آینده را کم یا بازتوزیع کنید و برنامه جدید بسازید.',
  exams_soon:'بار هفتگی را بازتوزیع کنید و برنامه جدید بسازید.',few_data:'چند جلسه دیگر با نمره تمرکز ثبت کنید (حداقل ۵ جلسه) تا الگوها قابل برآورد شوند.',
  no_supported_pattern:'این به معنی نبود مشکل نیست؛ فقط داده فعلی الگوی معناداری را پشتیبانی نمی‌کند. ثبت منظم ادامه دهید.'};
function insightCard(c){
  const obs=c.id=='exams_soon'?`${fa(c.n)} امتحان در ۳۰ روز آینده ثبت کرده‌اید.`:c.id=='few_data'?'داده کافی برای تشخیص الگو نیست.':c.id=='no_supported_pattern'?'با داده فعلی الگوی معناداری پشتیبانی نمی‌شود.':twinInterp(c);
  const ev=c.evidence.map(e=>`${EVFA[e.key]}: ${estTxt(e.estimate)}`);
  if(c.id=='exams_soon')ev.push(c.params.items.map(x=>`${esc(x.name)}: ${fa(x.days)} روز`).join('، '));
  if(c.id=='few_data')ev.push(`${fa(c.n)} جلسه ثبت شده است.`);
  if(c.id=='no_supported_pattern')ev.push(`${fa(c.n)} جلسه تحلیل شد.`);
  const conf=c.reliability?`اطمینان: ${RELFA[c.reliability]} · n=${fa(c.n)} · بر پایه: ${basisFa(c.basedOn)}`:(c.basedOn.length?`بر پایه: ${basisFa(c.basedOn)} (شمارش مستقیم، نه برآورد آماری)`:'');
  return{id:c.id,obs,data:ev.join('؛ ')||'—',act:ACTFA[c.id],conf,simulated:c.simulated}}
function insights(){const t=ymd(new Date()),T=MTTwin.build(S,{today:t,includeDemo:!!S.profile.demo}),f=S.feedback;
  return MTInsights.build({twin:T,courses:S.courses,today:t}).filter(c=>f[c.id]!=='no').sort((a,b)=>(f[b.id]==='yes')-(f[a.id]==='yes')).map(insightCard)}

/* ---------- Scheduler ---------- */
const DN=['یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنجشنبه','جمعه','شنبه'];
/* realistic daily capacity: observed effective minutes when >=10 sessions exist, otherwise 70% of the self-report */
const PLN=()=>{const st=S.settings=S.settings||{};return st.planner=Object.assign({mode:'adaptive',manualMin:240,maxPerDay:5,rest:[],interleave:true,deep:true,crunch:true},st.planner)};
const nearestExamDays=()=>{const d=S.courses.filter(c=>!c.archived).map(daysTo).filter(x=>x!=null&&x>=0);return d.length?Math.min(...d):null};
/* realistic daily capacity, with every step recorded so the UI can explain "why N sessions" */
function capacityInfo(){const P=S.profile,st=stats(),L=PLN(),goal=Math.round((P.dailyHours||2)*60),I={mode:L.mode,goal,obs:null,fatigue:false,ramp:null,crunch:null};let cap;
  if(L.mode=='manual')cap=Math.max(30,L.manualMin);
  else if(L.mode=='goal')cap=goal*.85;
  else{I.obs=st.n>=10&&st.effectiveMin?Math.round(Math.min(st.effectiveMin,goal)):null;cap=I.obs||goal*.7;
    if(st.recentFatigue>7){cap*=.85;I.fatigue=true}
    if(RAMP().on){I.ramp=rampInfo().target;if(I.ramp<cap)cap=I.ramp}}
  if(L.crunch&&L.mode!='manual'){const dd=nearestExamDays();if(dd!=null&&dd<=14){cap=Math.min(goal,cap*1.25);I.crunch=dd}}
  I.cap=cap;I.len=Math.max(30,Math.min(90,Math.round(st.n>=10&&st.avgSession?st.avgSession:P.session)));I.n=st.n;return I}
function calOpts(extra){const n=new Date(),ci=capacityInfo(),L=PLN(),P=S.profile,av=Object.assign({},P.availability||{});L.rest.forEach(d=>{av[d]=[]});
  const len=L.deep?Math.min(90,Math.max(ci.len,Math.round(ci.len*1.25/5)*5)):ci.len;
  return{today:ymd(n),days:7,nowMin:n.getHours()*60+n.getMinutes(),profile:{...P,availability:av},cap:ci.cap,len,baseLen:ci.len,maxN:L.maxPerDay,breakMin:P.breakMin,...extra}}
/* ---- plan page extras: explanation of the capacity, planner rules, weekly distribution, per-day load ---- */
function dayHead(d){const it=S.plan.filter(p=>p.date==d&&p.status!='missed'),m=it.reduce((s,p)=>s+p.minutes,0),cap=capacityInfo().cap;
  return`<div class="row sp"><h3>${pdate(d)}</h3><span class="mut">${fa(it.length)} جلسه · ${fa(m)} دقیقه · ${fa(new Set(it.map(p=>p.courseId)).size)} درس</span></div><div class="bar" data-st="margin-bottom:8px"><i data-st="width:${Math.min(100,Math.round(m/Math.max(1,cap)*100))}%"></i></div>`}
function planInfoCard(){const L=PLN(),C=capacityInfo(),t=ymd(new Date()),end=ymd(addDays(new Date(),7)),items=S.plan.filter(p=>p.date>=t&&p.date<end&&p.status!='missed'),
  byC={};items.forEach(p=>byC[p.courseId]=(byC[p.courseId]||0)+p.minutes);const tot=Object.values(byC).reduce((a,b)=>a+b,0),pr=priorities(),ps=pr.reduce((s,x)=>s+x.score,0)||1,
  nS=Math.max(1,Math.min(L.maxPerDay,Math.ceil(C.cap/C.len))),M={adaptive:'تطبیقی (بر پایهٔ رفتار واقعی)',goal:'بر اساس هدف اعلامی',manual:'دستی'},
  why=[];
  if(C.mode=='manual')why.push(`ظرفیت را خودتان روی ${fa(L.manualMin)} دقیقه در روز گذاشته‌اید.`);
  else if(C.mode=='goal')why.push(`۸۵٪ هدف اعلامی (${fa(C.goal)} دقیقه) = ${fa(Math.round(C.goal*.85))} دقیقه.`);
  else{why.push(C.obs?`میانگین مطالعهٔ واقعی روزهای فعال: ${fa(C.obs)} دقیقه (از ${fa(C.n)} جلسهٔ ثبت‌شده).`:`هنوز ۱۰ جلسه ثبت نشده؛ ۷۰٪ ساعت اعلامی = ${fa(Math.round(C.goal*.7))} دقیقه.`);
    if(C.fatigue)why.push('خستگی اخیر بالا بود؛ ظرفیت ۱۵٪ کم شد.');
    if(C.ramp!=null)why.push(`سقف «پیشرفت تدریجی» این هفته: ${fa(C.ramp)} دقیقه.`)}
  if(C.crunch!=null)why.push(`امتحان تا ${fa(C.crunch)} روز دیگر است؛ ظرفیت ۲۵٪ بیشتر شد (حداکثر تا هدف روزانه).`);
  const tgl=(k,l)=>`<button class="recbtn ${L[k]?'on':''}" data-a="pln" data-id="${k}">${L[k]?'✓ ':''}${l}</button>`;
  return`<div class="card"><div class="row sp"><h3>ظرفیت و قواعد برنامه‌ریزی</h3><span class="tag">${M[C.mode]}</span></div>
  <p><b>ظرفیت روزانهٔ فعلی: ${fa(Math.round(C.cap))} دقیقه</b> ← حدود ${fa(nS)} جلسهٔ ${fa(C.len)}دقیقه‌ای در روز (حداکثر ${fa(L.maxPerDay)} جلسه).</p>
  <ul class="mut">${why.map(w=>`<li>${w}</li>`).join('')}</ul>
  ${C.cap<C.goal*.6&&C.mode!='manual'?`<p class="mut" data-st="color:var(--warn)">هدف اعلامی شما ${fa(C.goal)} دقیقه در روز است، اما ظرفیت فعلی کمتر است. تعداد جلسه‌های کم از دادهٔ مطالعهٔ واقعی (در این نسخه داده نمونه) و قاعدهٔ تدریجی می‌آید، نه محدودیت برنامه. برای جلسهٔ بیشتر «بر اساس هدف» یا «دستی» را انتخاب کنید.</p>`:''}
  <div class="row"><span class="mut">حالت ظرفیت:</span>${[['adaptive','تطبیقی'],['goal','بر اساس هدف'],['manual','دستی']].map(([k,l])=>`<button class="recbtn ${L.mode==k?'on':''}" data-a="pln" data-id="mode" data-v="${k}">${l}</button>`).join('')}</div>
  <div class="f" data-st="margin-top:10px">${L.mode=='manual'?`<label>ظرفیت روزانه (دقیقه)<input type="number" min="30" max="960" step="15" value="${L.manualMin}" data-pn="manualMin"></label>`:''}<label>حداکثر جلسه در روز<input type="number" min="1" max="10" value="${L.maxPerDay}" data-pn="maxPerDay"></label></div>
  <div class="row" data-st="margin-top:8px"><span class="mut">قواعد:</span>${tgl('interleave','جابه‌جایی درس‌ها (بدون دو جلسهٔ پشت‌سرهم از یک درس)')}${tgl('deep','جلسهٔ عمیق‌تر برای درس سخت‌تر')}${tgl('crunch','افزایش خودکار ظرفیت نزدیک امتحان')}</div>
  <div class="row" data-st="margin-top:8px"><span class="mut">روز استراحت:</span>${[6,0,1,2,3,4,5].map(d=>`<button class="recbtn ${L.rest.includes(d)?'on':''}" data-a="pln" data-id="rest" data-v="${d}">${DN[d]}</button>`).join('')}</div>
  ${tot?`<h4 data-st="margin:14px 0 6px">توزیع ۷ روز آینده بین درس‌ها</h4>${pr.filter(x=>byC[x.courseId]||x.score>0).map(x=>{const m=byC[x.courseId]||0,share=m/tot,tg=x.score/ps;return`<div class="row sp mut" data-st="font-size:13px"><span>${esc(x.c.name)}</span><span>${fa(m)} دقیقه · ${fa(Math.round(share*100))}٪ (سهم اولویت ${fa(Math.round(tg*100))}٪)</span></div><div class="bar" data-st="margin-bottom:7px"><i data-st="width:${Math.min(100,share*100)}%"></i></div>`}).join('')}`:''}
  <p class="mut">پس از هر تغییر، برنامهٔ جلسه‌های قفل‌نشده خودکار دوباره ساخته می‌شود؛ جلسه‌های انجام‌شده، قفل‌شده و گذشته دست نمی‌خورند.</p></div>`}


/* ---------- Gradual progression ("کم‌کم پیشرفت"): the daily cap grows by a small % per week from what the user really does; it holds when adherence is low ---------- */
const RAMP=()=>{const st=S.settings=S.settings||{};return st.ramp=Object.assign({on:true,pct:10},st.ramp)};
const weekStartOf=d=>addDays(d,-((new Date(d).getDay()+1)%7));   /* Persian week starts on Saturday */
function rampInfo(){
  const P=S.profile,r=RAMP(),goal=Math.max(30,Math.round((P.dailyHours||2)*60)),st=stats(),t=new Date(),from=ymd(addDays(t,-27));
  const act=Object.entries(st.days).filter(([k])=>k>=from).map(([,v])=>v);
  const base=Math.min(goal,act.length>=3?Math.round(avg(act)):Math.round(goal*.5));
  const f=ymd(addDays(t,-7)),td=ymd(t),past=S.plan.filter(p=>p.date>=f&&p.date<td);
  const ad=past.length>=3?past.filter(p=>p.status=='done'||p.status=='partial').length/past.length:null;
  const mode=ad!=null&&ad<.6?'hold':'up',up=v=>Math.min(goal,Math.ceil(v*(1+r.pct/100)/5)*5);
  const target=Math.min(goal,Math.max(45,mode=='up'?up(base):Math.ceil(base/5)*5));
  const proj=[target];for(let i=1;i<6;i++)proj.push(up(proj[i-1]));
  return{goal,base,target,mode,ad,proj,on:r.on,pct:r.pct,sample:act.length,days:(P.days&&P.days.length)||5}}
function planProgress(){
  const R=rampInfo(),st=stats(),T=new Date(),td=ymd(T),dm=k=>st.days[k]||0,ws=weekStartOf(T),wk=i=>{let s=0;for(let d=0;d<7;d++)s+=dm(ymd(addDays(ws,i*7+d)));return s};
  let streak=0;for(let i=dm(td)>=20?0:1;i<400;i++){if(dm(ymd(addDays(T,-i)))>=20)streak++;else break}
  const items=S.plan.filter(p=>p.date==td),tot=items.reduce((s,p)=>s+p.minutes,0),dn=items.reduce((s,p)=>s+(p.status=='done'?p.minutes:p.status=='partial'?p.minutes/2:0),0),pc=tot?Math.round(dn/tot*100):0;
  const nxt=items.filter(p=>p.status=='planned').sort((a,b)=>(a.start||'')<(b.start||'')?-1:1)[0];
  const wkT=R.target*R.days,weeks=[-3,-2,-1,0].map(i=>({i,v:wk(i)})),mx=Math.max(wkT,...weeks.map(w=>w.v),1),wl={'-3':'۳ هفته پیش','-2':'۲ هفته پیش','-1':'هفتهٔ گذشته','0':'این هفته'};
  const h=m=>fa(Math.round(m/6)/10);
  const reach=R.proj.findIndex(v=>v>=R.goal),msg=R.base>=R.goal?'به ظرفیت هدف رسیده‌اید؛ حالا ثبات مهم‌تر از افزایش است.':R.mode=='hold'?`پایبندی هفتهٔ گذشته (${fa(Math.round(R.ad*100))}٪) پایین بود؛ این هفته افزایشی نداریم تا روی ثبات کار کنیم.`:R.sample<3?'هنوز داده کافی نیست؛ از نیمی از هدف شروع می‌کنیم و با ثبت جلسه‌ها دقیق‌تر می‌شود.':'پایبندی خوب است؛ سقف این هفته کمی بالاتر از میانگین واقعی شماست.';
  return`<div class="card"><div class="row sp"><h3>امروز</h3><span class="mut">${st.n?`<b>${fa(streak)}</b> روز پیاپی مطالعه (حداقل ۲۰ دقیقه)`:''}</span></div>
  ${tot?`<div class="row sp"><span>${fa(Math.round(dn))} از ${fa(tot)} دقیقهٔ برنامهٔ امروز</span><span class="mut">${fa(pc)}٪</span></div><div class="bar pg"><i data-st="width:${pc}%"></i></div>`:'<p class="mut">برای امروز جلسه‌ای برنامه‌ریزی نشده است.</p>'}
  <div class="row" data-st="margin-top:10px">${nxt?`<button class="btn" data-a="startp" data-id="${nxt.id}">شروع جلسهٔ بعدی${nxt.start?' ('+nxt.start.replace(/\d/g,d=>'۰۱۲۳۴۵۶۷۸۹'[d])+')':''}</button>`:''}<button class="btn ghost" data-a="quick">${tot?'یک جلسهٔ اضافه':'شروع کوچک؛ همین حالا'}</button></div></div>
  <div class="card"><div class="row sp"><h3>مسیر پیشرفت تدریجی</h3><div class="row"><button class="btn ghost sm" data-a="rampon">${R.on?'● فعال — خاموش کردن':'○ غیرفعال — روشن کردن'}</button></div></div>
  <p class="mut">${msg}</p>
  <div class="grid"><div class="card stat" data-st="margin:0"><b>${fa(R.base)}</b><span>دقیقه در روز · میانگین واقعی ۴ هفتهٔ اخیر</span></div><div class="card stat" data-st="margin:0"><b>${fa(R.target)}</b><span>سقف روزانهٔ این هفته ${R.on?'(در برنامه‌ساز اعمال می‌شود)':'(غیرفعال)'}</span></div><div class="card stat" data-st="margin:0"><b>${fa(R.goal)}</b><span>هدف روزانهٔ شما (دقیقه)</span></div></div>
  <h4 data-st="margin:14px 0 6px">هفته‌های اخیر (دقیقه)</h4>${weeks.map(w=>`<div class="row sp mut" data-st="font-size:13px"><span>${wl[w.i]}</span><span>${fa(Math.round(w.v))}${w.i==0?' از '+fa(wkT):''}</span></div><div class="bar" data-st="margin-bottom:8px"><i data-st="width:${Math.min(100,w.v/mx*100)}%;${w.i==0?'':'opacity:.55'}"></i></div>`).join('')}
  <h4 data-st="margin:14px 0 6px">نقشهٔ ${fa(R.proj.length)} هفتهٔ آینده</h4>
  <div data-st="overflow-x:auto"><table><tr><th>هفته</th>${R.proj.map((_,i)=>`<th>${i?fa(i+1):'این'}</th>`).join('')}</tr><tr><td>دقیقه در روز</td>${R.proj.map(v=>`<td>${fa(v)}</td>`).join('')}</tr><tr><td>ساعت در هفته</td>${R.proj.map(v=>`<td>${h(v*R.days)}</td>`).join('')}</tr></table></div>
  <p class="mut">${R.base>=R.goal?'':reach>=0?`با این روند حدود ${fa(reach+1)} هفتهٔ دیگر به هدف روزانه می‌رسید.`:'با این گام‌ها در ۶ هفتهٔ آینده هنوز به هدف نمی‌رسید؛ بهتر است صبر کنید یا گام را کمی بزرگ‌تر کنید.'}</p>
  <div class="row"><span class="mut">گام افزایش هفتگی:</span>${[5,10,15].map(p=>`<button class="recbtn ${R.pct==p?'on':''}" data-a="ramppct" data-v="${p}">${fa(p)}٪</button>`).join('')}</div>
  <p class="mut" data-st="margin-top:8px">قاعده: هر هفته فقط کمی از <b>رفتار واقعی</b> خودتان بالاتر می‌رویم. اگر پایبندی هفتهٔ گذشته زیر ۶۰٪ باشد، سقف ثابت می‌ماند. بعد از هر تغییر «ساخت برنامه جدید» را بزنید.</p></div>`}
/* "Why this session?" - renders the why snapshot stored on the plan item (nothing is recomputed here) */
function whyHtml(p){const w=p&&p.why,BN={night:'شب',morning:'صبح',afternoon:'بعدازظهر',evening:'عصر'},RL={low:'کم',medium:'متوسط',high:'زیاد'};
  const head=`<h3>چرا این جلسه؟</h3><p class="mut">${p?esc(cName(p.courseId)):''}</p>`,close='<button class="btn ghost" data-a="close">بستن</button>';
  if(!w)return head+'<p>برای این جلسه توضیحی ذخیره نشده است (جلسه قدیمی یا دستی). با «ساخت برنامه» جلسه‌های جدید با توضیح ساخته می‌شوند.</p>'+close;
  const sl=w.slot||{},bs=sl.basis;
  const slot=sl.reason=='best_focus'?`در بازه «${BN[sl.bucket]}» گذاشته شد چون تمرکز خوداظهارشده شما در این بازه بیشتر بوده است (${fa(bs.n)} جلسه، اطمینان ${RL[bs.reliability]||bs.reliability}${bs.simulated?'، داده شبیه‌سازی‌شده':''}). این برآورد از امتیازهای خودتان است، نه رفتار تأییدشده.`
   :sl.reason=='fallback'?'بازه پرتمرکز شما در آن روز جا نداشت؛ در اولین بازه آزاد قرار گرفت.'
   :sl.reason=='most_free_room'?'برای جبران، در روزی با بیشترین فضای آزاد قرار گرفت.'
   :'داده کافی برای تشخیص ساعت پرتمرکز وجود ندارد؛ در اولین بازه آزاد قرار گرفت.';
  if(w.reschedule)return head+`<p>جلسه جبرانی برای جلسه‌ای که انجام نشد.</p><p>${slot}</p>`+close;
  const top=(w.factors||[]).slice().sort((a,b)=>b.contribution-a.contribution);
  const tpc=w.topic?`موضوع «${esc(w.topic.name)}»: ${w.topic.reason=='srs_due'?'مرور تکرار فاصله‌دار سررسید شده است.':'سخت‌ترین موضوع هنوز یادنگرفته این درس است.'}`:'موضوع مشخصی انتخاب نشد (همه موضوع‌ها پوشش داده شده یا ثبت نشده‌اند).';
  const lw=w.lenWhy=='review'?'جلسهٔ کوتاه مرور (حدود ۳۰ دقیقه) چون مرور فاصله‌دار موضوع سررسید شده است.':w.lenWhy=='difficulty'?`طول جلسه (${fa(w.len)} دقیقه) با سختی درس تنظیم شد؛ درس سخت‌تر جلسهٔ عمیق‌تر می‌گیرد.`:w.lenWhy=='topic'?`طول جلسه برابر زمان تخمینی موضوع (${fa(w.len)} دقیقه) است.`:'';
  return head+`<p>رتبه اولویت درس: ${fa(w.rank)} (امتیاز ${fa(Math.round(w.score*100))})</p><table>${top.map(f=>`<tr><td>${f.label}</td><td>${fa(Math.round(f.norm*100))}٪ × وزن ${fa(f.weight)}</td><td>سهم ${fa(Math.round(f.contribution*100))}</td></tr>`).join('')}</table><p>${tpc}</p>${lw?`<p>${lw}</p>`:''}<p>${slot}</p>`+close}
function generatePlan(){const pr=priorities();if(!pr.length){toast('ابتدا درس اضافه کنید');return}
  const t=ymd(new Date()),keep=S.plan.filter(p=>p.locked||p.status!='planned'||p.date<t),o=calOpts({existing:keep});
  /* what/when decisions come from MTScheduler (priority + topic + best-focus preference); legality is still enforced by planWeek */
  o.pick=MTScheduler.buildPicker({ranked:pr,today:t,len:o.len,baseLen:o.baseLen,deep:PLN().deep,interleave:PLN().interleave,twin:MTTwin.build(S,{today:t,includeDemo:!!S.profile.demo})});
  const items=planWeek(o);S.plan=[...keep,...items.map(i=>({id:uid(),status:'planned',locked:false,review:i.why&&i.why.topic&&i.why.topic.reason==='srs_due'||undefined,...i}))];save();
  toast(items.length?`${fa(items.length)} جلسه با ساعت دقیق ساخته شد (ظرفیت روزانه ${fa(Math.round(o.cap))} دقیقه)`:'بازه آزادی برای برنامه‌ریزی پیدا نشد؛ «بازه‌های آزاد» را تنظیم کنید')}
/* adaptive reschedule: spread a missed session's minutes over the days with most room; locked/edited items are never touched */
function rescheduleMissed(p){if(p.rescheduled)return;const o=calOpts({existing:S.plan,minutes:p.minutes});o.len=Math.min(o.len,p.minutes);
  const r=redistribute(o);p.rescheduled=true;r.items.forEach(i=>S.plan.push({id:uid(),courseId:p.courseId,topicId:p.topicId||null,why:{reschedule:true,from:p.id,slot:{reason:'most_free_room'}},status:'planned',locked:false,rescheduledFrom:p.id,...i}));
  toast(r.unplaced?`${fa(r.unplaced)} دقیقه جا نشد؛ ظرفیت یا بازه آزاد کافی نیست`:`جبران در ${fa(new Set(r.items.map(i=>i.date)).size)} روز پخش شد`)}
/* Timer form: list the chosen course's topics so a session can be linked to a topic (schema 3) */
function fillTopicSelect(){const c=$('select[name=courseId]'),t=$('select[name=topicId]');if(!c||!t)return;
  const course=S.courses.find(x=>x.id===c.value);
  t.innerHTML='<option value="">— بدون پیوند به موضوع —</option>'+((course&&course.topics)||[]).map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')}
/* ---------- UI helpers ---------- */
const modal=h=>{const d=$('#dlg');d.innerHTML=h;if(!d.open)d.showModal()};
const closeModal=()=>$('#dlg').close();
function openTopics(cid){const c=S.courses.find(x=>x.id==cid);if(!c)return;
 modal(`<h3>فصل‌های ${esc(c.name)}</h3><table>${c.topics.map(t=>`<tr><td>${esc(t.name)}</td><td>${fa(t.estMinutes)} د</td><td>${t.learnedAt?'مرور بعدی: '+pdate(t.rev.due,{month:'short',day:'numeric'}):'یادگرفته نشده'}</td><td><div class="row">${t.learnedAt?'':`<button class="btn sm" data-a="tlearn" data-id="${cid}" data-t="${t.id}">یاد گرفتم</button>`}<button class="btn ghost sm" data-a="tdel" data-id="${cid}" data-t="${t.id}">حذف</button></div></td></tr>`).join('')||'<tr><td class="mut">فصلی ثبت نشده.</td></tr>'}</table>
 <form data-f="topic" data-id="${cid}" class="f" data-st="margin-top:12px">${field('نام فصل','name','','text','required')}${num('زمان تخمینی (دقیقه)','estMinutes',60,10,600)}${num('سختی (۱–۱۰)','difficulty',c.difficulty)}<div><button class="btn">افزودن فصل</button> <button type="button" class="btn ghost" data-a="close">بستن</button></div></form>`)}
const field=(l,n,v='',t='text',x='')=>`<label>${l}<input name="${n}" type="${t}" value="${esc(v)}" ${x}></label>`;
const sel=(l,n,opts,v)=>`<label>${l}<select name="${n}">${opts.map(o=>`<option ${o==v?'selected':''}>${o}</option>`).join('')}</select></label>`;
const num=(l,n,v,mn=1,mx=10)=>field(l,n,v,'number',`min="${mn}" max="${mx}" step="any"`);
function bars(id,labels,vals){const c=root.getElementById(id);if(!c)return;const r=devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;c.width=w*r;c.height=h*r;
  const g=c.getContext('2d');g.scale(r,r);const cs=getComputedStyle(host),mx=Math.max(1,...vals),bw=w/vals.length;
  g.font='11px system-ui,Tahoma';g.textAlign='center';vals.forEach((v,i)=>{const bh=(h-34)*v/mx;g.fillStyle=cs.getPropertyValue('--ac');g.fillRect(i*bw+bw*.18,h-20-bh,bw*.64,bh);g.fillStyle=cs.getPropertyValue('--mut');g.fillText(labels[i],i*bw+bw/2,h-6);if(v)g.fillText(fa(Math.round(v)),i*bw+bw/2,h-24-bh)})}

/* ---------- Pages ---------- */
const ICON={"dash": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><rect class=\"f\" x=\"3\" y=\"3\" width=\"8\" height=\"8\" rx=\"2.2\"/><rect class=\"gd\" x=\"13\" y=\"3\" width=\"8\" height=\"5\" rx=\"2\"/><rect class=\"f\" x=\"13\" y=\"11\" width=\"8\" height=\"10\" rx=\"2.2\"/><rect x=\"3\" y=\"14\" width=\"8\" height=\"7\" rx=\"2\"/></svg></span>", "courses": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path class=\"f\" d=\"M12 6.5C10 5 7 4.5 3.5 5v13c3.5-.5 6.5 0 8.5 1.5 2-1.5 5-2 8.5-1.5V5C17 4.5 14 5 12 6.5z\"/><path d=\"M12 6.5v13\"/><path class=\"gs\" d=\"M6.5 9.2c1.4 0 2.5.2 3.4.6M14.1 9.8c.9-.4 2-.6 3.4-.6\"/></svg></span>", "plan": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><rect class=\"f\" x=\"3.5\" y=\"5\" width=\"17\" height=\"15.5\" rx=\"3\"/><path d=\"M3.5 10h17M8 3v4M16 3v4\"/><path class=\"gs\" d=\"M8 14h3M13 14h3M8 17.2h3\"/></svg></span>", "revision": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M20 11a8 8 0 0 0-14.5-4.5L4 8\"/><path d=\"M4 4v4h4\"/><path d=\"M4 13a8 8 0 0 0 14.5 4.5L20 16\"/><path d=\"M20 20v-4h-4\"/><circle class=\"gdot\" cx=\"12\" cy=\"12\" r=\"1.7\"/></svg></span>", "timer": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><circle class=\"f\" cx=\"12\" cy=\"13.5\" r=\"7.5\"/><path d=\"M9.5 3h5M12 3v3\"/><path class=\"gs\" d=\"M12 9.5v4l2.5 1.5\"/></svg></span>", "analytics": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M3 21h18\"/><rect class=\"f\" x=\"5\" y=\"12\" width=\"3.6\" height=\"6.5\" rx=\"1.2\"/><rect class=\"gd\" x=\"10.2\" y=\"5\" width=\"3.6\" height=\"13.5\" rx=\"1.2\"/><rect class=\"f\" x=\"15.4\" y=\"9\" width=\"3.6\" height=\"9.5\" rx=\"1.2\"/></svg></span>", "twin": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><circle class=\"f\" cx=\"9\" cy=\"8\" r=\"3.5\"/><path d=\"M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6\"/><circle class=\"gs\" cx=\"17.2\" cy=\"9\" r=\"2.6\" stroke-dasharray=\"2 2\"/><path class=\"gs\" d=\"M17.5 14.4c2.4.3 4 2.1 4 4.6\" stroke-dasharray=\"2 2\"/></svg></span>", "rec": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path class=\"f\" d=\"M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z\"/><path d=\"M9 18h6M10 21h4\"/><path class=\"gs\" d=\"M3.2 8.2l-1.6-.9M20.8 8.2l1.6-.9M12 .6v0\"/></svg></span>", "settings": "<span class=\"ic\"><svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\"><path d=\"M4 7h9M17 7h3M4 17h3M11 17h9\"/><circle class=\"f\" cx=\"15\" cy=\"7\" r=\"2.2\"/><circle class=\"gd\" cx=\"9\" cy=\"17\" r=\"2.2\"/></svg></span>"};
const PAGES={dash:'داشبورد',courses:'درس‌ها',plan:'برنامه',revision:'مرور',timer:'تایمر',analytics:'تحلیل رفتار',twin:'دوقلوی دیجیتال',rec:'پیشنهادها',settings:'پروفایل و تنظیمات'};
let page='dash';
/* ---------- Advanced analytics view (stage 3b) - renders MTAnalytics.buildReport(); no statistics are computed here ---------- */
const DCLASS={observed:'مشاهده‌شده',self_reported:'خودگزارشی',estimate:'برآورد آماری',interpretation:'تفسیر'};
/* engine basis ids -> Persian labels for the "based on" line of interpretations */
const BASISFA={self_reported_exam_dates:'تاریخ امتحان‌هایی که خودتان وارد کرده‌اید','timeOfDay (self-reported focus)':'ساعت مطالعه (تمرکز خودگزارشی)','sessionLength (self-reported completion)':'طول جلسه (تکمیل خودگزارشی)','declaredVsObserved':'مقایسهٔ اعلامی با ثبت‌شده','planAdherence (self-reported statuses)':'پایبندی به برنامه (وضعیت خودگزارشی)','next7Days forecast':'پیش‌بینی هفتهٔ آینده','weekday':'مقایسهٔ روزهای هفته','dailyMinutesMovingAverage':'میانگین متحرک دقیقه‌ها','timeRatio':'نسبت زمان واقعی به برآورد'};
const basisFa=a=>a.map(x=>BASISFA[x]||x).join('، ');
const RELFA={insufficient:'ناکافی',low:'کم',medium:'متوسط',high:'زیاد'};
const DOWFA=['یکشنبه','دوشنبه','سه‌شنبه','چهارشنبه','پنج‌شنبه','جمعه','شنبه'];
const dtag=c=>`<span class="tag">${DCLASS[c]}</span>`;
const f1=x=>fa(Math.round(x*10)/10);
/* one estimate -> text: value, 95% interval, n, reliability - or an explicit "insufficient data" */
function estTxt(e,pct){
  if(e.value==null)return`<span class="mut">داده ناکافی (تعداد: ${fa(e.n)}؛ حداقل ${fa(MTAnalytics.MIN_N)} لازم است)</span>`;
  const v=pct?Math.round(e.value*100)+'٪':f1(e.value),ci=pct?`${fa(Math.round(e.ci.low*100))}–${fa(Math.round(e.ci.high*100))}٪`:`${f1(e.ci.low)}–${f1(e.ci.high)}`;
  return`<b>${pct?fa(Math.round(e.value*100))+'٪':v}</b> <span class="mut">بازه ۹۵٪: ${ci} · تعداد: ${fa(e.n)} · اطمینان: ${RELFA[e.reliability]}${e.simulated?' · شبیه‌سازی':''}</span>`}
const pd=s=>pdate(s+'T12:00:00',{year:'numeric',month:'long',day:'numeric'});  /* noon avoids a one-day shift from UTC parsing */
function sparkline(m){
  if(!m.points.length)return'<p class="mut">برای میانگین متحرک '+fa(m.window)+' روزه به حداقل '+fa(m.window)+' روز بازه نیاز است.</p>';
  const mx=Math.max(1,...m.points.map(p=>p.value)),W=300,H=70,x=i=>m.points.length>1?i*(W-8)/(m.points.length-1)+4:W/2,y=v=>H-4-v/mx*(H-8);
  return`<svg viewBox="0 0 ${W} ${H}" data-st="width:100%;max-width:480px;height:auto" role="img" aria-label="میانگین متحرک دقیقه‌های مطالعه"><polyline fill="none" stroke="var(--ac)" stroke-width="2" points="${m.points.map((p,i)=>x(i).toFixed(1)+','+y(p.value).toFixed(1)).join(' ')}"/></svg>
  <p class="mut">آخرین مقدار: ${f1(m.points[m.points.length-1].value)} دقیقه در روز · از ${pd(m.period.from)} تا ${pd(m.period.to)} · ${fa(m.activeDays)} روز دارای جلسه از ${fa(m.totalDays)} روز</p>`}
function interpTxt(i){const cn=id=>{const c=S.courses.find(x=>x.id===id);return c?c.name:'—'},p=i.params;
  if(i.id=='weekday_gap')return`در داده‌های ثبت‌شده، میانگین دقیقه‌های مطالعه در «${DOWFA[p.best]}» بیشتر از «${DOWFA[p.worst]}» بوده و بازه‌های اطمینان هم‌پوشانی ندارند. این یک مشاهدهٔ آماری است؛ علت آن مشخص نیست.`;
  if(i.id=='trend_up'||i.id=='trend_down')return`میانگین متحرک ${fa(p.window)} روزه نسبت به ${fa(p.window)} روز قبل از ${f1(p.from)} به ${f1(p.to)} دقیقه در روز ${i.id=='trend_up'?'افزایش':'کاهش'} یافته است. روزهای بدون جلسه صفر حساب شده‌اند و ممکن است فقط ثبت نشده باشند.`;
  if(i.id=='ratio_over'||i.id=='ratio_under')return`در درس «${cn(p.courseId)}»، زمان ثبت‌شده برای موضوع‌های یادگرفته‌شده حدود ${f1(p.ratio)} برابر برآورد خودتان بوده است (${i.id=='ratio_over'?'بیشتر':'کمتر'} از برآورد). فقط جلسه‌های پیوندخورده به موضوع شمرده شده‌اند.`;
  return i.id}
function advancedAnalytics(){
  const R=MTAnalytics.buildReport(S,{today:ymd(new Date()),includeDemo:!!S.profile.demo}),q=R.meta.quality,o=R.observed,sr=R.selfReported,E=R.estimates;
  const tbl=(head,rows)=>`<div data-st="overflow-x:auto"><table><tr>${head.map(x=>`<th>${x}</th>`).join('')}</tr>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</table></div>`;
  const sec=(t,tags,body)=>`<details class="card" open><summary><b>${t}</b> ${tags.map(dtag).join(' ')}</summary>${body}</details>`;
  return`<h2 data-st="margin-top:28px">تحلیل پیشرفته (مرحله ۳b)</h2>
  <p class="mut">هر عدد با برچسب نوع داده مشخص شده است: ${dtag('observed')} اندازه‌گیری‌شده توسط تایمر، ${dtag('self_reported')} چیزی که شما وارد کرده‌اید و راستی‌آزمایی نشده، ${dtag('estimate')} آمار محاسبه‌شده با اندازه نمونه و بازه اطمینان، ${dtag('interpretation')} برداشت محتاطانه فقط وقتی داده پشتیبانی کند. با کمتر از ${fa(MTAnalytics.MIN_N)} مشاهده، نتیجه‌ای نمایش داده نمی‌شود. این تحلیل تشخیص روانشناختی یا پزشکی نیست.</p>
  <div class="card"><b>کیفیت داده</b><p class="mut">${fa(q.usable)} جلسهٔ قابل‌استفاده از ${fa(q.sessionsTotal)} جلسه${q.invalid?` · ${fa(q.invalid)} جلسهٔ نامعتبر کنار گذاشته شد`:''}${q.demoExcluded?` · ${fa(q.demoExcluded)} جلسهٔ نمایشی کنار گذاشته شد`:''}${R.meta.simulated?' · <span class="tag demo">داده نمایشی (شبیه‌سازی‌شده)</span>':''}<br>جلسه‌های پیوندخورده به موضوع: ${q.linkedShare==null?'—':fa(Math.round(q.linkedShare*100))+'٪'} · بازه: ${q.period?pd(q.period.from)+' تا '+pd(q.period.to):'—'}</p></div>
  ${sec('مجموع ثبت‌شده',['observed'],`<p>${fa(o.sessions)} جلسه · ${fa(o.totalMinutes)} دقیقه · ${fa(o.activeDays)} روز دارای جلسه</p>`)}
  ${sec('میانگین ارزیابی‌های خودگزارشی',['self_reported','estimate'],`<p class="mut">میانگین چیزهایی که خودتان وارد کرده‌اید؛ رفتار راستی‌آزمایی‌شده نیست.</p><table>${[['تمرکز (از ۱۰)',sr.focus],['خستگی (از ۱۰)',sr.fatigue],['یادگیری (از ۱۰)',sr.learning]].map(([l,e])=>`<tr><td>${l}</td><td>${estTxt(e)}</td></tr>`).join('')}<tr><td>جلسه‌های کامل‌شده</td><td>${estTxt(sr.completion,true)}</td></tr><tr><td>حواس‌پرتی در هر جلسه</td><td>${estTxt(sr.distractions)}</td></tr></table>`)}
  ${sec('میانگین متحرک دقیقه‌های مطالعه',['observed','estimate'],`${sparkline(E.movingAverage)}<p class="mut">روزهای بدون جلسه صفر دقیقهٔ ثبت‌شده حساب می‌شوند؛ این به معنی مطالعه نکردن نیست، شاید فقط ثبت نشده باشد. · اطمینان: ${RELFA[E.movingAverage.reliability]}</p>`)}
  ${sec('مقایسه روزهای هفته',['observed','estimate'],E.weekday.days.length?`${tbl(['روز','دقیقه در روز','تمرکز (خودگزارشی)'],E.weekday.days.map(d=>[DOWFA[d.dow],estTxt(d.minutes),estTxt(d.focus)]))}<p class="mut">${E.weekday.distinguishable?'بازه‌های اطمینان بعضی روزها هم‌پوشانی ندارند.':'با داده فعلی نمی‌توان روزهای هفته را از هم تفکیک کرد (بازه‌ها هم‌پوشانی دارند یا داده کم است).'}</p>`:'<p class="mut">داده‌ای ثبت نشده است.</p>')}
  ${sec('مقایسه ماه‌ها',['observed'],E.monthly.months.length?`${tbl(['ماه','جلسه','روز فعال','دقیقه','تمرکز'],E.monthly.months.map(m=>[pdate(m.month+'-15',{month:'long',year:'numeric'})+(m.partial?' <span class="tag">ممکن است ناقص باشد</span>':''),fa(m.sessions),fa(m.activeDays),fa(m.totalMinutes),estTxt(m.avgFocus)]))}<p class="mut">${E.monthly.comparison?`تفاوت دو ماه کامل ${pdate(E.monthly.comparison.from+'-15',{month:'long',year:'numeric'})} و ${pdate(E.monthly.comparison.to+'-15',{month:'long',year:'numeric'})}: ${fa(E.monthly.comparison.deltaMinutes)} دقیقه${E.monthly.comparison.deltaPct==null?'':' ('+fa(Math.round(E.monthly.comparison.deltaPct*100))+'٪)'} — این مجموع مشاهده‌شده است نه برآورد آماری، و علت تفاوت مشخص نیست.`:'مقایسه ماه‌ها در دسترس نیست: دو ماه متوالی کامل لازم است (اولین ماه داده و ماه جاری ممکن است ناقص باشند).'}</p>`:'<p class="mut">داده‌ای ثبت نشده است.</p>')}
  ${sec('سرعت یادگیری هر درس',['observed','self_reported','estimate'],E.courseSpeed.length?E.courseSpeed.map(c=>`<h4>${esc(c.name)}</h4><p class="mut">زمان ثبت‌شده: ${fa(c.totalMinutes)} دقیقه · پیوندخورده به موضوع: ${c.linkedShare==null?'—':fa(Math.round(c.linkedShare*100))+'٪'} (${fa(c.unlinkedMinutes)} دقیقه بدون پیوند)</p><table><tr><td>نسبت زمان واقعی به برآورد خودتان (موضوع‌های یادگرفته‌شده)</td><td>${estTxt(c.timeRatio)}</td></tr><tr><td>دقیقه برای هر موضوع یادگرفته‌شده</td><td>${estTxt(c.minutesPerLearnedTopic)}</td></tr></table>`).join('')+'<p class="mut">فقط جلسه‌هایی که با موضوع پیوند خورده‌اند شمرده می‌شوند؛ زمان‌های قدیمی بدون پیوند ممکن است نسبت را کمتر نشان دهند.</p>':'<p class="mut">درسی ثبت نشده است.</p>')}
  <div class="card"><b>تفسیرها</b> ${dtag('interpretation')}${R.interpretations.length?R.interpretations.map(i=>`<p>${interpTxt(i)}<br><span class="mut">اطمینان: ${RELFA[i.reliability]} · بر پایه: ${basisFa(i.basedOn)}</span></p>`).join(''):'<p class="mut">با داده فعلی هیچ تفسیری پشتیبانی نمی‌شود؛ این به معنی نبود الگو نیست، فقط داده کافی نیست.</p>'}</div>`}
/* ---------- Digital twin view (stage 3c) - renders MTTwin.build(); no statistics are computed here ---------- */
const BUCKFA={night:'شب‌هنگام (۰–۵)',morning:'صبح (۵–۱۲)',afternoon:'بعدازظهر (۱۲–۱۷)',evening:'عصر و شب (۱۷–۲۴)'};
const MISSFA={timeOfDay:'برای «ساعت‌های مطالعه» دست‌کم ۵ جلسهٔ دارای نمرهٔ تمرکز در یکی از بازه‌های ساعت لازم است.',sessionLength:'برای «طول جلسه» دست‌کم ۵ جلسهٔ دارای پاسخ تکمیل در یکی از دو گروه لازم است.',declaredVsObserved:'برای مقایسهٔ اعلامی با ثبت‌شده دست‌کم ۵ روز دارای مطالعهٔ ثبت‌شده لازم است.',planAdherence:'برای پایبندی به برنامه دست‌کم ۵ آیتم گذشتهٔ برنامه لازم است.',next7DaysMinutes:'برای پیش‌بینی هفتهٔ آینده دست‌کم ۴ هفتهٔ کامل تاریخچه لازم است.'};
const LIMFA={self_report_unverified:'ارزیابی‌های شما (تمرکز، خستگی، تکمیل، ساعت اعلامی، وضعیت برنامه) خودگزارشی‌اند و راستی‌آزمایی نشده‌اند.',association_not_causation:'الگوها فقط هم‌زمانی را نشان می‌دهند و علت را اثبات نمی‌کنند.',stable_behaviour_assumed:'پیش‌بینی فرض می‌کند رفتار آینده شبیه هفته‌های اخیر است؛ امتحان، تعطیلی یا تغییر برنامه را در نظر نمی‌گیرد.',not_a_psychologist:'این یک مدل آماری ساده است، نه روان‌شناس یا پزشک؛ هیچ تشخیص روانشناختی یا پزشکی نمی‌دهد. در صورت فشار روحی جدی با متخصص صحبت کنید.',offline_rules_no_ai:'در نسخهٔ آفلاین فقط قواعد آماری ساده اجرا می‌شود؛ هوش مصنوعی یا سرور وجود ندارد.',simulated_data:'بخشی از داده‌ها نمایشی (شبیه‌سازی‌شده) است و رفتار واقعی نیست.'};
const ptag='<span class="tag">پیش‌بینی (نه مشاهده)</span>';
function twinInterp(i){const p=i.params;
  if(i.id=='best_focus_bucket')return`در جلسه‌های ثبت‌شده، تمرکزی که خودتان گزارش داده‌اید در «${BUCKFA[p.bucket]}» به‌طور معناداری بالاتر از بقیهٔ بازه‌ها بوده است (بازه‌های اطمینان هم‌پوشانی ندارند). این بر پایهٔ خودگزارشی است و علت آن مشخص نیست.`;
  if(i.id=='length_completion')return`جلسه‌های ${p.higher=='short'?'۹۰ دقیقه یا کوتاه‌تر':'بلندتر از ۹۰ دقیقه'} به‌طور معناداری بیشتر «کامل‌شده» گزارش شده‌اند (خودگزارشی).`;
  if(i.id=='declared_above_observed')return`ساعت روزانه‌ای که اعلام کرده‌اید (${fa(p.declared)} دقیقه) بالاتر از بازهٔ اطمینان میانگین ثبت‌شدهٔ روزهای فعال (حدود ${f1(p.observed)} دقیقه) است.`;
  if(i.id=='low_study_day_coverage')return`فقط حدود ${fa(Math.round(p.share*100))}٪ از روزهای مطالعهٔ اعلام‌شده جلسه‌ای ثبت‌شده دارند.`;
  if(i.id=='low_adherence')return`حدود ${fa(Math.round(p.share*100))}٪ از آیتم‌های گذشتهٔ برنامه «انجام‌شده» یا «نیمه‌انجام» علامت خورده‌اند (خودگزارشی).`;
  if(i.id=='load_above_forecast')return`مجموع برنامهٔ ۷ روز آینده (${fa(p.planned)} دقیقه) از بالاترین حد پیش‌بینی (${fa(Math.round(p.high))} دقیقه) بیشتر است؛ ممکن است برنامه از الگوی گذشتهٔ شما فشرده‌تر باشد.`;
  return i.id}
function twinView(){
  const T=MTTwin.build(S,{today:ymd(new Date()),includeDemo:!!S.profile.demo}),O=T.observations,P=T.predictions,R=T.readiness;
  const tbl=(head,rows)=>`<div data-st="overflow-x:auto"><table><tr>${head.map(x=>`<th>${x}</th>`).join('')}</tr>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</table></div>`;
  const pc=e=>e.value==null?'—':fa(Math.round(e.value*100))+'٪';
  const d=O.declaredVsObserved,f=P.next7Days,lc=P.loadCheck,wd=O.weekday.comparison,cs=O.courseSpeed.courses.filter(c=>c.timeRatio.value!=null);
  return`<h2>دوقلوی دیجیتال</h2>
  <div class="card"><p>یک مدل آماری از رفتار مطالعهٔ <b>ثبت‌شدهٔ</b> شما: چه چیزی دیده شده (مشاهده)، چه چیزی برآورد یا پیش‌بینی می‌شود، و چه چیزی هنوز معلوم نیست. چیزی از خودش اضافه نمی‌کند.</p><p class="mut">${LIMFA.not_a_psychologist}</p>${T.simulated?'<p><span class="tag demo">داده نمایشی (شبیه‌سازی‌شده)</span> '+LIMFA.simulated_data+'</p>':''}</div>
  <div class="card"><b>آمادگی داده</b> ${dtag('observed')}<p>${fa(R.sessions)} جلسه · ${fa(R.activeDays)} روز دارای جلسه · سطح اطمینان کلی: ${RELFA[R.level]}${R.period?' · بازه: '+pd(R.period.from)+' تا '+pd(R.period.to):''}</p>
  ${R.missing.length?`<p class="mut">هنوز پاسخ داده نشده:</p><ul>${R.missing.map(m=>`<li>${MISSFA[m.question]}</li>`).join('')}</ul>`:'<p class="mut">همهٔ پرسش‌ها حداقل داده را دارند (این به معنی قطعیت نیست؛ بازه‌های اطمینان را ببینید).</p>'}</div>
  <h3>مشاهده‌ها</h3>
  <details class="card" open><summary><b>چه ساعتی مطالعه می‌کنم؟</b> ${dtag('observed')} ${dtag('self_reported')}</summary>${tbl(['بازه','جلسه','سهم دقیقه‌ها','تمرکز (خودگزارشی)','کامل‌شده (خودگزارشی)'],O.timeOfDay.buckets.map(b=>[BUCKFA[b.bucket],fa(b.sessions),b.minutesShare==null?'—':fa(Math.round(b.minutesShare*100))+'٪',estTxt(b.focus),estTxt(b.completion,true)]))}<p class="mut">${O.timeOfDay.bestFocusBucket?'یک بازه به‌طور معنادار تمرکز بالاتری دارد.':'با داده فعلی نمی‌توان بازهٔ پرتمرکز را مشخص کرد.'}</p></details>
  <details class="card"><summary><b>جلسهٔ کوتاه یا بلند؟</b> ${dtag('self_reported')} ${dtag('estimate')}</summary>${tbl(['گروه','جلسه','میانگین طول','کامل‌شده (خودگزارشی)'],[['تا ۹۰ دقیقه',fa(O.sessionLength.short.sessions),O.sessionLength.short.avgMinutes==null?'—':f1(O.sessionLength.short.avgMinutes)+' دقیقه',estTxt(O.sessionLength.short.completion,true)],['بیش از ۹۰ دقیقه',fa(O.sessionLength.long.sessions),O.sessionLength.long.avgMinutes==null?'—':f1(O.sessionLength.long.avgMinutes)+' دقیقه',estTxt(O.sessionLength.long.completion,true)]])}</details>
  <details class="card"><summary><b>اعلامی در برابر ثبت‌شده</b> ${dtag('self_reported')} ${dtag('observed')}</summary><p>ساعت روزانهٔ اعلامی شما (خودگزارشی): ${d.declaredDailyMinutes.value==null?'—':fa(d.declaredDailyMinutes.value)+' دقیقه'}</p><p>میانگین دقیقه‌های ثبت‌شده در روزهای فعال: ${estTxt(d.observedActiveDayMinutes)}</p><p>روزهای مطالعهٔ اعلام‌شده که جلسه‌ای دارند: ${estTxt(d.studyDayCoverage,true)}</p></details>
  <details class="card"><summary><b>پایبندی به برنامه</b> ${dtag('self_reported')}</summary><p>${fa(O.planAdherence.pastItems)} آیتم گذشته · ${estTxt(O.planAdherence.adherence,true)}</p><p class="mut">وضعیت آیتم‌ها را خودتان علامت می‌زنید؛ پس راستی‌آزمایی‌شده نیست.</p></details>
  <details class="card"><summary><b>روزهای هفته و سرعت یادگیری درس‌ها</b> ${dtag('estimate')}</summary><p>${wd.distinguishable?`روزهای هفته با داده فعلی قابل‌تفکیک‌اند (بیشترین: ${DOWFA[wd.best]}، کمترین: ${DOWFA[wd.worst]}).`:'روزهای هفته با داده فعلی قابل‌تفکیک نیستند.'}</p><p>${cs.length?cs.map(c=>`${esc(c.name)}: ${estTxt(c.timeRatio)}`).join('<br>'):'سرعت یادگیری هیچ درسی هنوز داده کافی ندارد (به جلسه‌های پیوندخورده به موضوع نیاز است).'}</p><p class="mut">جزئیات در «تحلیل رفتار ← تحلیل پیشرفته».</p></details>
  <h3>پیش‌بینی‌ها</h3>
  <div class="card">${ptag} <b>دقیقه‌های مطالعهٔ ۷ روز آینده</b>${f.value==null?`<p class="mut">پیش‌بینی نمی‌شود: ${MISSFA.next7DaysMinutes} (تاریخچهٔ کامل فعلی: ${fa(f.basedOnWeeks)} هفته)</p>`:`<p><b>${fa(Math.round(f.value))}</b> دقیقه <span class="mut">· بازهٔ پیش‌بینی ۹۵٪: ${fa(Math.round(f.interval.low))}–${fa(Math.round(f.interval.high))} · بر پایهٔ ${fa(f.basedOnWeeks)} هفته · اطمینان: ${RELFA[f.reliability]}</span></p><p class="mut">روش: میانگین هفته‌های کامل قبل. فرض‌ها: ${LIMFA.stable_behaviour_assumed}</p>`}
  <p>${lc.status=='unknown'?'<span class="mut">مقایسهٔ برنامه با پیش‌بینی ممکن نیست.</span>':`برنامهٔ ۷ روز آینده: ${fa(lc.plannedMinutes)} دقیقه (${fa(lc.plannedItems)} آیتم) — ${lc.status=='above'?'<b>بیشتر از بالاترین حد پیش‌بینی</b>':'در محدودهٔ پیش‌بینی'}.`}</p></div>
  <h3>تفسیرها</h3><div class="card">${dtag('interpretation')}${T.interpretations.length?T.interpretations.map(i=>`<p>${twinInterp(i)}<br><span class="mut">اطمینان: ${RELFA[i.reliability]} · بر پایه: ${basisFa(i.basedOn)}</span></p>`).join(''):'<p class="mut">با داده فعلی هیچ تفسیری پشتیبانی نمی‌شود؛ این به معنی نبود الگو نیست، فقط داده کافی نیست.</p>'}</div>
  <details class="card" open><summary><b>محدودیت‌ها</b></summary><ul>${T.limitations.map(l=>`<li>${LIMFA[l]}</li>`).join('')}</ul></details>`}
const view={
dash(){const st=stats(),t=ymd(new Date()),today=S.plan.filter(p=>p.date==t),pm=today.reduce((s,p)=>s+p.minutes,0),am=st.days[t]||0;
  const wk=Object.entries(st.days).filter(([k])=>k>=ymd(addDays(new Date(),-6))).reduce((s,[,v])=>s+v,0),ex=S.courses.filter(c=>!c.archived&&daysTo(c)!=null&&daysTo(c)>=0).sort((a,b)=>daysTo(a)-daysTo(b));
  const miss=S.plan.filter(p=>p.status=='missed').length,dn=S.plan.filter(p=>p.status=='done').length;
  return`<h2>سلام ${esc(S.profile.name||ctx.userName||'')}</h2>
  ${!S.onboarded?`<div class="card"><b>پروفایل اولیه را کامل کنید</b><p class="mut">برای شخصی‌سازی برنامه، ساعت‌های مطالعه و عادت‌هایتان را وارد کنید.</p><button class="btn" data-a="onboard">شروع ارزیابی</button></div>`:''}
  <div class="grid"><div class="card stat"><b>${fa(pm)}</b><span>دقیقه برنامه امروز</span></div><div class="card stat"><b>${fa(am)}</b><span>دقیقه مطالعه امروز</span></div><div class="card stat"><b>${fa(Math.round(wk/6)/10)}</b><span>ساعت در ۷ روز اخیر</span></div><div class="card stat"><b>${fa(dn)}/${fa(miss)}</b><span>جلسه انجام/ازدست‌رفته</span></div><div class="card stat"><b>${st.avgFocus?fa(st.avgFocus):'—'}</b><span>میانگین تمرکز</span></div></div>
  <div class="card"><h3>مطالعه ۱۴ روز اخیر (دقیقه)</h3><canvas id="c1"></canvas></div>
  <div class="card"><h3>پیشرفت درس‌ها</h3>${S.courses.filter(c=>!c.archived).map(c=>`<div class="row sp"><span>${esc(c.name)}</span><span class="mut">${fa(progress(c))}٪</span></div><div class="bar pg"><i data-st="width:${progress(c)}%"></i></div><br>`).join('')||'<p class="mut">هنوز درسی ندارید.</p>'}</div>
  <div class="card"><h3>امتحان‌های پیش‌رو</h3>${ex.map(c=>`<div class="row sp"><span>${esc(c.name)}</span><span class="mut">${pdate(c.examDate)} · ${fa(daysTo(c))} روز مانده</span></div>`).join('')||'<p class="mut">امتحانی ثبت نشده.</p>'}</div>
  <div class="card"><h3>بینش رفتاری</h3>${insights().slice(0,2).map(i=>`<p><b>${i.obs}</b><br><span class="mut">${i.data}</span></p>`).join('')}</div>`},
courses(){const pr=Object.fromEntries(priorities().map(p=>[p.c.id,p]));
  return`<div class="row sp"><h2>درس‌ها</h2><button class="btn" data-a="course">+ درس جدید</button></div>
  ${S.courses.map(c=>`<div class="card" data-st="${c.archived?'opacity:.55':''}"><div class="row sp"><h3>${esc(c.name)} ${c.archived?'<span class="tag">بایگانی</span>':''}</h3><div class="row"><button class="btn ghost sm" data-a="rectestm" data-id="${c.id}">ثبت تست</button><button class="btn ghost sm" data-a="topics" data-id="${c.id}">فصل‌ها (${fa(c.topics.length)})</button><button class="btn ghost sm" data-a="course" data-id="${c.id}">ویرایش</button><button class="btn ghost sm" data-a="arch" data-id="${c.id}">${c.archived?'فعال‌سازی':'بایگانی'}</button><button class="btn bad sm" data-a="delc" data-id="${c.id}">حذف</button></div></div>
  <p class="mut">${S.profile.level=='دانشجو'?`${fa(c.credits)} واحد · `:''}اهمیت ${fa(c.importance)} · سختی ${fa(c.difficulty)} · تسلط ${fa(c.mastery)} · امتحان ${c.examDate?pdate(c.examDate):'—'} · اولویت ${pr[c.id]?fa(Math.round(pr[c.id].score*100)):'—'}</p>
  <div class="bar pg"><i data-st="width:${progress(c)}%"></i></div><p class="mut">${fa(Math.round(doneHours(c)))} از ${fa(c.totalHours)} ساعت (${fa(progress(c))}٪) · ${fa(S.sessions.filter(x=>x.courseId==c.id).length)} جلسه ثبت‌شده ${c.notes?'· '+esc(c.notes):''}</p></div>`).join('')||'<div class="card mut">درسی وجود ندارد. با «درس جدید» شروع کنید.</div>'}`},
plan(){const t=ymd(new Date()),items=S.plan.filter(p=>p.date>=t),days=[...new Set(items.map(p=>p.date))].sort(),P=S.profile,colors=['#0f766e','#b45309','#6d28d9','#be123c','#1d4ed8','#4d7c0f'],H0=6,H1=23,PX=.62,H=(H1-H0)*60*PX,hm=s=>s.replace(/\d/g,d=>'۰۱۲۳۴۵۶۷۸۹'[d]),ci=Object.fromEntries(S.courses.map((c,i)=>[c.id,i])),stt={planned:'برنامه‌ریزی',done:'انجام شد',partial:'نیمه‌کاره',missed:'ازدست‌رفته'};
  const grid=days.length?`<div class="card" data-st="overflow-x:auto"><div data-st="display:flex;min-width:640px;gap:4px"><div data-st="width:30px;position:relative;margin-top:20px;height:${H}px">${[...Array(H1-H0+1)].map((_,i)=>`<span class="mut" data-st="position:absolute;top:${i*60*PX-9}px;font-size:11px">${fa(H0+i)}</span>`).join('')}</div>${days.map(d=>`<div data-st="flex:1"><div class="mut" data-st="text-align:center;font-size:12px;height:20px">${pdate(d,{weekday:'short',day:'numeric'})}</div><div data-st="position:relative;height:${H}px;background:var(--bg);border-radius:6px">${S.plan.filter(p=>p.date==d&&p.start).map(p=>{const s=toMin(p.start),e=toMin(p.end);return`<div title="${esc(cName(p.courseId))} ${p.start}-${p.end}" data-st="position:absolute;inset-inline:2px;top:${(s-H0*60)*PX}px;height:${(e-s)*PX}px;background:${colors[(ci[p.courseId]||0)%6]};opacity:${p.status=='missed'?.3:1};color:#fff;font-size:11px;border-radius:5px;padding:1px 4px;overflow:hidden">${esc(cName(p.courseId))}</div>`}).join('')}</div></div>`).join('')}</div></div>`:'';
  return`<div class="row sp"><h2>برنامه مطالعه</h2><div class="row"><button class="btn ghost" data-a="avail">بازه‌های آزاد و مشغولیت</button><button class="btn" data-a="gen">ساخت برنامه جدید</button></div></div>
  <p class="mut">جلسه‌ها فقط در بازه‌های آزاد و بیرون از کلاس/کار قرار می‌گیرند و هم‌پوشانی ندارند. جلسه‌های قفل‌شده، انجام‌شده و گذشته هنگام ساخت مجدد حفظ می‌شوند. با «ازدست‌رفته» زدن، زمان آن بین روزهای دارای ظرفیت پخش می‌شود.</p>${planProgress()}${planInfoCard()}${grid}
  ${days.map(d=>`<div class="card">${dayHead(d)}<table>${S.plan.filter(p=>p.date==d).sort((x,y)=>(x.start||'')<(y.start||'')?-1:1).map(p=>`<tr><td>${esc(cName(p.courseId))}${p.topicId&&findTopic(S.courses,p.topicId)?' · '+esc(findTopic(S.courses,p.topicId).topic.name):''} ${p.review?'<span class="tag">مرور</span>':''} ${p.rescheduledFrom?'<span class="tag">جبرانی</span>':''} ${p.locked?'🔒':''}</td><td>${p.start?hm(p.start)+'–'+hm(p.end):''} (${fa(p.minutes)} د)</td><td>${stt[p.status]}</td><td><div class="row">${p.status=='planned'?`<button class="btn sm" data-a="startp" data-id="${p.id}">شروع</button>`:''}<button class="btn ghost sm" data-a="pst" data-id="${p.id}" data-v="done">✓</button><button class="btn ghost sm" data-a="pst" data-id="${p.id}" data-v="partial">½</button><button class="btn ghost sm" data-a="pst" data-id="${p.id}" data-v="missed">✗</button><button class="btn ghost sm" data-a="why" data-id="${p.id}">چرا؟</button><button class="btn ghost sm" data-a="pedit" data-id="${p.id}">ویرایش</button><button class="btn ghost sm" data-a="pdel" data-id="${p.id}">حذف</button></div></td></tr>`).join('')}</table></div>`).join('')||'<div class="card mut">برنامه‌ای وجود ندارد. ابتدا «بازه‌های آزاد» را بررسی و سپس «ساخت برنامه جدید» را بزنید.</div>'}`},
revision(){const today=ymd(new Date()),due=dueTopics(S.courses,today),up=upcomingTopics(S.courses,today,14);
  return`<h2>مرور با فاصله</h2><p class="mut">پس از «یاد گرفتم» روی هر فصل، مرورها خودکار زمان‌بندی می‌شوند و فاصله‌ها با پاسخ شما تنظیم می‌شود. یادگیری اولیه و مرور جدا ثبت می‌شوند.</p>
  <div class="card"><h3>موعد امروز (${fa(due.length)})</h3>${due.map(({c,t})=>`<div class="row sp" data-st="margin-bottom:10px"><span>${esc(c.name)} — ${esc(t.name)} <span class="mut">(مرور ${fa(t.rev.reps+1)}${t.rev.due<today?'، عقب‌افتاده':''})</span></span><span class="row">${[['0','فراموش کردم'],['1','سخت بود'],['2','با تلاش'],['3','آسان']].map(([r,l])=>`<button class="btn ghost sm" data-a="rate" data-id="${c.id}" data-t="${t.id}" data-v="${r}">${l}</button>`).join('')}</span></div>`).join('')||'<p class="mut">مروری برای امروز نیست. در «درس‌ها ← فصل‌ها» فصل اضافه کنید و پس از یادگیری «یاد گرفتم» بزنید.</p>'}</div>
  <div class="card"><h3>۱۴ روز آینده</h3>${up.map(({c,t})=>`<div class="row sp"><span>${esc(c.name)} — ${esc(t.name)}</span><span class="mut">${pdate(t.rev.due)}</span></div>`).join('')||'<p class="mut">چیزی زمان‌بندی نشده.</p>'}</div>`},
timer(){const T=S.timer;return`<h2>تایمر مطالعه</h2><div class="card">${T?`<p class="mut">${esc(cName(T.courseId))} — ${esc(T.topic||'بدون موضوع')}</p><div class="timer" id="tm">۰۰:۰۰:۰۰</div>
  <div class="row" data-st="justify-content:center"><button class="btn" data-a="tpause">${T.running?'توقف موقت':'ادامه'}</button><button class="btn ghost" data-a="tdis">+ حواس‌پرتی (${fa(T.distractions)})</button><button class="btn bad" data-a="tend">پایان جلسه</button></div>`
  :`<form data-f="tstart">${sel('درس','courseId',[],'')}<label>موضوع ثبت‌شده (اختیاری)<select name="topicId"><option value="">— بدون پیوند به موضوع —</option></select></label>${field('برچسب آزاد (اگر موضوع ثبت‌شده انتخاب نشد)','topic')}<button class="btn">شروع جلسه</button></form>`}</div>
  <div class="card"><h3>تاریخچه جلسات</h3><table>${S.sessions.slice().sort((a,b)=>a.start<b.start?1:-1).slice(0,15).map(x=>`<tr><td>${pdate(x.start,{month:'short',day:'numeric'})}</td><td>${esc(cName(x.courseId))}</td><td>${fa(x.minutes)} د</td><td>تمرکز ${fa(x.focus)}</td><td><button class="btn ghost sm" data-a="dels" data-id="${x.id}">حذف</button></td></tr>`).join('')||'<tr><td class="mut">جلسه‌ای ثبت نشده.</td></tr>'}</table></div>`},
twin(){return twinView()},
analytics(){const st=stats(),ins=insights(),hrs=Array(24).fill(0).map(()=>[]);S.sessions.forEach(x=>hrs[new Date(x.start).getHours()].push(x.focus));
  const wk=[...Array(8)].map((_,i)=>{const a=ymd(addDays(new Date(),-7*(7-i)-6)),b=ymd(addDays(new Date(),-7*(7-i)));return Object.entries(st.days).filter(([k])=>k>=a&&k<=b).reduce((s,[,v])=>s+v/60,0)});
  return`<h2>تحلیل رفتار</h2><p class="mut">تحلیل‌ها آماری و بر پایه جلسات ثبت‌شده‌اند، نه تشخیص روانشناختی. با داده کم، اعتماد پایین نمایش داده می‌شود.</p>
  <div class="grid"><div class="card stat"><b>${fa(st.n)}</b><span>جلسه تحلیل‌شده</span></div><div class="card stat"><b>${st.effectiveMin?fa(Math.round(st.effectiveMin)):'—'}</b><span>دقیقه مفید روزانه</span></div><div class="card stat"><b>${st.avgSession?fa(Math.round(st.avgSession)):'—'}</b><span>میانگین طول جلسه</span></div><div class="card stat"><b>${st.adherence!=null?fa(Math.round(st.adherence*100))+'٪':'—'}</b><span>پایبندی به برنامه</span></div></div>
  <div class="card"><h3>ساعت‌های مطالعه (میانگین تمرکز)</h3><canvas id="c2"></canvas></div><div class="card"><h3>روند هفتگی (ساعت)</h3><canvas id="c3"></canvas></div>
  <h3>پیشنهادها</h3>${ins.map(i=>`<div class="card"><b>${i.obs}</b>${i.simulated?' <span class="tag">داده نمایشی (شبیه‌سازی‌شده)</span>':''}<p class="mut">داده: ${i.data}<br>اقدام پیشنهادی: ${i.act}${i.conf?'<br>'+i.conf:''}</p>${['few_data','no_supported_pattern'].includes(i.id)?'':`<button class="btn ghost sm" data-a="fb" data-id="${i.id}" data-v="yes">مفید بود</button> <button class="btn ghost sm" data-a="fb" data-id="${i.id}" data-v="no">مفید نبود</button>`}</div>`).join('')}${advancedAnalytics()}`},
settings(){const P=S.profile,W=S.weights;return`<h2>پروفایل و تنظیمات</h2>
  <div class="card"><div class="row sp"><h3>پروفایل</h3><div class="row"><button class="btn ghost" data-a="avail">بازه‌های آزاد</button><button class="btn" data-a="onboard">ویرایش پروفایل</button></div></div><p class="mut">${esc(P.name)} · ${esc(P.level)} · ${esc(P.field)} · ${esc(P.term)}<br>هدف: ${esc(P.goal)}<br>مطالعه روزانه اعلامی ${fa(P.dailyHours)} ساعت · جلسه ${fa(P.session)} دقیقه · استراحت ${fa(P.breakMin)} دقیقه</p><p class="mut">این اطلاعات فقط برای ساخت برنامه لازم است. داده‌های این ماژول به حساب شما در پلتفرم وصل است و روی هر دستگاهی که وارد شوید در دسترس است.</p></div>
  <div class="card"><h3>وزن عوامل اولویت</h3><form data-f="weights" class="f">${Object.keys(W).map(k=>num({importance:'اهمیت',urgency:'نزدیکی امتحان',gap:'شکاف دانش',difficulty:'سختی',workload:'حجم باقی‌مانده',performance:'عملکرد قبلی'}[k],k,W[k],0,1)).join('')}</form><button class="btn" data-a="wsave">ذخیره وزن‌ها</button> <button class="btn ghost" data-a="wreset">بازنشانی</button></div>
  <div class="card"><h3>داده‌ها</h3><div class="row"><button class="btn ghost" data-a="export">خروجی JSON</button><button class="btn ghost" data-a="import">ورود JSON</button><button class="btn bad" data-a="wipe">حذف همه داده‌ها</button></div><input type="file" id="file" accept=".json" hidden></div>`}
};
function render(){
  $('#nav').innerHTML=Object.entries(PAGES).map(([k,v])=>`<button class="${k==page?'on':''}" data-a="go" data-id="${k}">${ICON[k]||''}<span>${v}</span></button>`).join('');$('#sv').innerHTML=saveChip();
  $('#main').innerHTML=view[page]();
  if(page=='timer'&&!S.timer){const s=$('select[name=courseId]');s.innerHTML=S.courses.filter(c=>!c.archived).map(c=>`<option value="${c.id}">${esc(c.name)}</option>`).join('');fillTopicSelect()}
  if(page=='dash'){const l=[],v=[];for(let i=13;i>=0;i--){const d=addDays(new Date(),-i);l.push(pdate(d,{day:'numeric'}));v.push(stats().days[ymd(d)]||0)}bars('c1',l,v)}
  if(page=='analytics'){const st=stats(),h=[...Array(24).keys()].filter(i=>6<=i&&i<=23),hv=h.map(i=>{const a=S.sessions.filter(x=>new Date(x.start).getHours()==i).map(x=>x.focus);return avg(a)||0});
    bars('c2',h.map(fa),hv);const w=[...Array(8)].map((_,i)=>{const a=ymd(addDays(new Date(),-7*(7-i)-6)),b=ymd(addDays(new Date(),-7*(7-i)));return Object.entries(st.days).filter(([k])=>k>=a&&k<=b).reduce((s,[,x])=>s+x/60,0)});bars('c3',w.map((_,i)=>fa(i+1)),w)}
  tick();
}
let tmr;function tick(){clearInterval(tmr);const T=S.timer;if(!T||page!='timer')return;const f=()=>{if(!host.isConnected){clearInterval(tmr);return}const e=Math.floor(elapsed()/1000),p=n=>String(n).padStart(2,'0'),el=$('#tm');if(el)el.textContent=`${p(Math.floor(e/3600))}:${p(Math.floor(e/60)%60)}:${p(e%60)}`.replace(/\d/g,d=>'۰۱۲۳۴۵۶۷۸۹'[d])};f();tmr=setInterval(f,500)}
const elapsed=()=>S.timer?S.timer.acc+(S.timer.running?Date.now()-S.timer.startedAt:0):0;

/* ===== MINDTRACK recommendation module: recommendations appear only when the user's own data triggers them. No browsing/search by the user. ===== */
const MTREC=(()=>{
const KB=[{"id":"R001","t":"یک درس «ستون» داشته باش","c":"exam_prioritization","s":["عمومی"],"g":"pass","m":"یک درس انتخاب کن که مطمئنی نمره‌اش بالای ۸۰٪ می‌شود و بیشترین وقت را به آن بده؛ بقیه درس‌ها حتی در حد ۴۰–۵۰٪ هم قابل‌قبول است.","e":"personal_experience","f":[],"x":"SRC-01","n":2,"cf":null,"st":"approved"},{"id":"R002","t":"ستون را بر اساس تعداد تست و علاقه انتخاب کن","c":"exam_prioritization","s":["اپیدمیولوژی","اصول خدمات سلامت","آناتومی","فیزیولوژی"],"g":"pass","m":"گوینده درس‌های اپید و اصول را به‌خاطر تعداد تست خوب انتخاب کرد (با اینکه دیگران ارزششان را کم می‌دانستند)؛ می‌گوید دیگران می‌توانند آناتومی، فیزیولوژی یا هر درس مورد علاقه را انتخاب کنند.","e":"personal_experience","f":["needs_interpretation"],"x":"SRC-01","n":1,"cf":null,"st":"pending"},{"id":"R003","t":"بانک سوال به‌تنهایی برای درس‌های سبک","c":"question_practice","s":["اپیدمیولوژی","اصول خدمات سلامت"],"g":"pass","m":"برای اپید و اصول مرجع درسی لازم نیست؛ فقط گنجینه پروگنوز و درس‌هایی که در پاسخ‌ها آمده. دو دور کامل زده شد و دور دوم روز قبل آزمون.","e":"personal_experience","f":["resource_specific","time_sensitive"],"x":"SRC-01","n":3,"cf":"C2","st":"approved"},{"id":"R004","t":"از پرسوال‌ترین مبحث شروع کن","c":"exam_prioritization","s":["عمومی","فیزیولوژی","آناتومی"],"g":"pass","m":"به‌جای شروع از فصل اول، فصل‌ها را بر اساس تعداد سوال (مثلاً در مدوفست یا سیب سبز) مرتب کن و از بیشترین سوال شروع کن. مبحثِ ناخوشایند را فقط به‌خاطر دوست‌نداشتن رها نکن اگر پرسوال است.","e":"personal_experience","f":["needs_interpretation","resource_specific"],"x":"SRC-01","n":2,"cf":null,"st":"pending"},{"id":"R005","t":"روزهای آخر فقط مرور آنچه خوانده‌ای","c":"review_strategy","s":["عمومی"],"g":"pass","m":"در روزهای آخر مطلب جدید شروع نکن؛ همان بخش‌هایی که خوانده‌ای را یک دور دیگر مرور کن، حتی اگر نصف فیزیولوژی خوانده نشده.","e":"personal_experience","f":[],"x":"SRC-01","n":3,"cf":null,"st":"approved"},{"id":"R006","t":"کار فقط با سوال برای بعضی افراد جواب داده","c":"question_practice","s":["عمومی"],"g":"pass","m":"گوینده دیده برخی همکلاسی‌ها فقط با تست (مدوفست) و بدون نکته‌خوانی موفق شدند؛ خودش تأکید می‌کند «بستگی به آدم دارد».","e":"hearsay","f":["resource_specific"],"x":"SRC-01","n":3,"cf":"C2","st":"approved"},{"id":"R007","t":"کمال‌گرایی را کنار بگذار","c":"motivation_consistency","s":["عمومی"],"g":"pass","m":"هر درس را تا هر جا که رسیدی بخوان؛ نخواندنِ بخشی از مطالب فاجعه نیست (گوینده با نخواندن حدود ۵۰٪ مطالب هم نمره‌ی قبولی گرفت).","e":"personal_experience","f":[],"x":"SRC-01","n":3,"cf":null,"st":"approved"},{"id":"R008","t":"مباحث پرتکرار آناتومی و فیزیولوژی","c":"subject_specific","s":["آناتومی","نوروآناتومی","آناتومی سر و گردن","فیزیولوژی"],"g":"pass","m":"برای آناتومی «سر و گردن و نوروآناتومی» تقریباً کفایت می‌کند؛ برای فیزیولوژی مباحث قلب و گردش خون مهم‌ترند (ترتیب اهمیت در سایت‌هایی مثل مدوفست).","e":"opinion","f":["time_sensitive"],"x":"SRC-01","n":1,"cf":null,"st":"approved"},{"id":"R009","t":"جزوه‌ی «مرور سریع» در روزهای آخر","c":"review_strategy","s":["آناتومی","فیزیولوژی"],"g":"pass","m":"در روزهای آخر آشنایی با جزوه‌ی مرور سریع به گوینده خیلی کمک کرد (پس از خواندن سیب سبز).","e":"personal_experience","f":["resource_specific","needs_interpretation"],"x":"SRC-01","n":1,"cf":null,"st":"pending"},{"id":"R010","t":"به آزمون‌های آزمایشی نامعتبر زیاد حساس نباش","c":"exam_preparation","s":["زبان"],"g":"pass","m":"گوینده آزمونی (قطب شهید بهشتی، شهریور ۴۰۴) را دارای سوالات نامناسب می‌داند و می‌گوید اگر آزمون می‌زنی همان دو آزمون اخیر کافی است.","e":"opinion","f":["needs_interpretation","time_sensitive"],"x":"SRC-01","n":1,"cf":null,"st":"pending"},{"id":"R011","t":"پایه‌ی ترمی سوال‌های کلی را قابل‌پاسخ می‌کند","c":"motivation_consistency","s":["آناتومی","باکتری‌شناسی"],"g":"pass","m":"کسانی که در طول ترم خوب خوانده بودند، سوالات کلی را بدون مرور عمیق می‌زدند؛ برخی سوالات (مثلاً آناتومی، باکتری) کلی‌اند نه جزئی.","e":"opinion","f":[],"x":"SRC-01","n":1,"cf":null,"st":"approved"},{"id":"R020","t":"انتخاب منبع بر اساس سطح پایه","c":"resource_selection","s":["عمومی"],"g":"pass","m":"برای کسی که چیزی از مبحث نمی‌داند: اول سیب سرخ (ساده و پایه)؛ بولینوس علمی‌تر و کم‌سادگی‌تر؛ برای نکته‌تستی: سیب سبز.","e":"opinion","f":["resource_specific","time_sensitive"],"x":"SRC-03","n":1,"cf":null,"st":"approved"},{"id":"R021","t":"سیب سبز برای آناتومی، فیزیولوژی و بیوشیمی","c":"resource_selection","s":["آناتومی","فیزیولوژی","بیوشیمی"],"g":"pass","m":"گوینده از سیب سبز برای این سه درس استفاده کرد و راضی بود.","e":"personal_experience","f":["resource_specific"],"x":"SRC-03","n":1,"cf":null,"st":"approved"},{"id":"R022","t":"در زمان کم، گنجینه سوال پروگنوز","c":"question_practice","s":["عمومی"],"g":"both","m":"در زمان کم، گنجینه سوال پروگنوز مهم‌ترین عامل بود؛ سوالات بسیار مشابه و تکراری دارد. گوینده ادعا می‌کند حتی استریت «دو و نیم» با همین منابع شدنی است.","e":"personal_experience","f":["resource_specific","time_sensitive","needs_interpretation"],"x":"SRC-03","n":3,"cf":"C2","st":"pending"},{"id":"R023","t":"سوالات را ۲–۳ بار کامل کار کن","c":"question_practice","s":["عمومی"],"g":"pass","m":"سوالات را دو سه بار کامل کار کن.","e":"personal_experience","f":[],"x":"SRC-03","n":3,"cf":null,"st":"approved"},{"id":"R024","t":"در مدوفست سوالات را کامل کار کن، رفع‌اشکال و بررسی غلط‌ها","c":"learning_from_mistakes","s":["عمومی"],"g":"pass","m":"سوالات مدوفست را کامل کار کن، اشکالاتت را رفع کن و غلط‌ها را بررسی کن.","e":"personal_experience","f":["resource_specific","needs_interpretation"],"x":"SRC-03","n":1,"cf":null,"st":"pending"},{"id":"R025","t":"پایه‌ی قبلی مهم است (محدودیت گفته‌شده)","c":"caveat","s":["عمومی"],"g":"pass","m":"گوینده تأکید می‌کند داشتن پایه‌ی قبلی مهم است و صریحاً می‌گوید نمی‌داند کسی که پایه ندارد چه کند. این یک محدودیتِ اعلام‌شده‌ی توصیه است.","e":"personal_experience","f":[],"x":"SRC-03","n":1,"cf":null,"st":"approved"},{"id":"R026","t":"هسته‌ی کار در فرجه‌ی ~۱۴ روزه","c":"study_scheduling","s":["عمومی"],"g":"pass","m":"گوینده می‌گوید لازم نبود ۲–۳ ماه بخواند؛ کار اصلی در حدود چهارده روز فرجه جمع شد.","e":"personal_experience","f":[],"x":"SRC-03","n":1,"cf":"C3","st":"approved"},{"id":"R030","t":"ماژورها را حداقل تا تابستان تمام کن","c":"study_scheduling","s":["آناتومی","فیزیولوژی","بیوشیمی"],"g":"both","m":"آناتومی، فیزیولوژی و بیوشیمی را دست‌کم در تابستان تمام کن.","e":"opinion","f":[],"x":"SRC-04","n":1,"cf":null,"st":"approved"},{"id":"R031","t":"عفونی‌ها را روتین مرور کن","c":"review_strategy","s":["باکتری‌شناسی","انگل‌شناسی","ویروس‌شناسی","قارچ‌شناسی"],"g":"both","m":"عفونی‌ها به مرور مداوم نیاز دارند؛ مدتی نخوانی زحمات هدر می‌رود.","e":"opinion","f":[],"x":"SRC-04","n":2,"cf":null,"st":"approved"},{"id":"R032","t":"پروگنوز برای عفونی‌ها","c":"resource_selection","s":["باکتری‌شناسی","انگل‌شناسی","ویروس‌شناسی","قارچ‌شناسی"],"g":"both","m":"برای عفونی‌ها پروگنوز کامل‌تر و دسته‌بندی‌شده‌تر است.","e":"opinion","f":["resource_specific"],"x":"SRC-04","n":1,"cf":null,"st":"approved"},{"id":"R040","t":"درس‌ها را به ماژور/مینور تقسیم کن","c":"exam_prioritization","s":["آناتومی","فیزیولوژی","بیوشیمی","انگل‌شناسی","باکتری‌شناسی","اپیدمیولوژی","اصول خدمات سلامت","ایمنی‌شناسی","معارف"],"g":"both","m":"ماژور: آناتومی، فیزیولوژی، بیوشیمی، انگل، باکتری. مینور: اپید، اصول، ایمنی، معارف/انقلاب، قارچ و ویروس.","e":"opinion","f":[],"x":"SRC-02","n":2,"cf":"C5","st":"approved"},{"id":"R041","t":"مینورها را از ابتدا شروع نکن","c":"study_scheduling","s":["اپیدمیولوژی","اصول خدمات سلامت","ایمنی‌شناسی"],"g":"both","m":"درس‌های مینور را همان اول شروع نکن؛ اواسط برنامه شروع کن.","e":"opinion","f":[],"x":"SRC-02","n":2,"cf":null,"st":"approved"},{"id":"R042","t":"مدت برنامه بر اساس هدف: ۷۰ روز، ۳ ماه، ۶ ماه","c":"study_scheduling","s":["عمومی"],"g":"both","m":"۷۰ روز مهلت: ~۴۰ روز مطالب و بقیه مرور؛ اگر ۶ ماه وقت داری از الان شروع کن. رتبه ~۶ ماه، استریت ~۳ ماه (یک نفر با ۲ ماه استریت شد).","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":"C3","st":"pending"},{"id":"R043","t":"۲۵–۳۰ روز مرور قبل از آزمون","c":"review_strategy","s":["عمومی"],"g":"both","m":"حدود ۲۵ روز (و در جای دیگر یک ماه) پیش از آزمون برای مرور خالص رزرو کن؛ مرور یعنی یادگیری مطلب جدید نیست.","e":"opinion","f":[],"x":"SRC-02","n":3,"cf":null,"st":"approved"},{"id":"R044","t":"برای مرور فقط یک منبع و یک نمودار","c":"review_strategy","s":["عمومی"],"g":"both","m":"تا قبل مرور هرچه می‌خواهی بخوان؛ برای مرور همه‌چیز را در یک کتاب و یک نمودار (یک کاسه) جمع کن.","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":3,"cf":null,"st":"pending"},{"id":"R045","t":"اولویت با جزوه، نه رفرنس","c":"reading_textbooks","s":["عمومی"],"g":"both","m":"رفرنس نباید اولویت اول باشد (حجم زیاد)؛ جزوه دید کلی می‌دهد و یادگیری را آسان‌تر می‌کند.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":"C2","st":"approved"},{"id":"R046","t":"انتخاب منبع بر اساس هدف (پاسی/رتبه)","c":"resource_selection","s":["آناتومی","جنین‌شناسی","فیزیولوژی","باکتری‌شناسی"],"g":"both","m":"سیب سبز برای پاسی و ضعیف‌ها. برای رتبه/استریت: آناتومی، جنین و فیزیو سیب سبز؛ بقیه پروگنوز.","e":"opinion","f":["resource_specific","time_sensitive"],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R047","t":"مطلب را کامل بفهم و بارها مرور کن","c":"understanding_concepts","s":["عمومی"],"g":"both","m":"یک مطلب را کامل بفهم و بارها مرور کن؛ درس را با یادگیری به خاطر بسپار نه صرف حفظ.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R048","t":"تسلط روی تست‌های علوم پایه کافی است؛ تألیفی آخر","c":"question_practice","s":["عمومی"],"g":"both","m":"طبق شنیده‌ها تسلط روی خود تست‌های علوم پایه کافی است و تست تألیفی اولویت آخر.","e":"hearsay","f":[],"x":"SRC-02","n":3,"cf":"C2","st":"approved"},{"id":"R049","t":"سایت‌های تست: دکتر آباد، مدوفست، مدکیو‌بی","c":"resource_selection","s":["عمومی"],"g":"both","m":"سایت‌های دکتر آباد، مدوفست و مدکیوبی؛ مدوفست «خیلی بهتر» پیشنهاد شد.","e":"opinion","f":["resource_specific","time_sensitive"],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R050","t":"مرور نزدیک آزمون از همان منبع اولیه","c":"review_strategy","s":["عمومی"],"g":"both","m":"مباحث را نزدیک آزمون از همان منبعی که اول خواندی مرور کن.","e":"opinion","f":[],"x":"SRC-02","n":3,"cf":null,"st":"approved"},{"id":"R051","t":"آزمون آزمایشی «مدیکال یونیورسیتی»","c":"exam_preparation","s":["عمومی"],"g":"both","m":"آزمون آزمایشی مدیکال یونیورسیتی پیشنهاد شد؛ «بولینوس» هم ذکر شده (همراه علامت سوال).","e":"opinion","f":["resource_specific","time_sensitive","needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R052","t":"شروع فشرده از اواسط بهمن؛ افزایش ساعت مطالعه","c":"study_scheduling","s":["عمومی"],"g":"rank","m":"شروع فشرده از اواسط بهمن؛ ساعت‌های روزانه ظاهراً از ۵–۶ ساعت به ۷ و تا ۱۴ ساعت افزایش یابد.","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":"C3","st":"pending"},{"id":"R053","t":"منابع فیلم برای درس‌ها","c":"resource_selection","s":["فیزیولوژی","آناتومی","بیوشیمی","باکتری‌شناسی","جنین‌شناسی"],"g":"both","m":"فیزیو: استاد ایمانی؛ آناتومی: کاشانی/افتخاری/نینجا نرد؛ بیوشیمی: مرد سلطانی؛ عفونی: لینوم؛ جنین: احتمالاً اسموزیس. فیلم برای فهم است نه نکته‌برداری سنگین.","e":"opinion","f":["resource_specific","time_sensitive"],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R054","t":"جست‌وجو (رفرنس، AI، نت)","c":"understanding_concepts","s":["عمومی"],"g":"both","m":"جست‌وجو برای رفع ابهام باید باشد (رفرنس، هوش مصنوعی، اینترنت).","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R055","t":"وسواس نداشته باش، اضافه نخوان","c":"motivation_consistency","s":["عمومی"],"g":"both","m":"وسواس نداشته باش و مطالب اضافه نخوان.","e":"opinion","f":[],"x":"SRC-02","n":3,"cf":null,"st":"approved"},{"id":"R056","t":"نکات را تکرار کن","c":"active_recall","s":["عمومی"],"g":"both","m":"نکات را تکرار کن.","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R057","t":"درس‌های پرجزئیات: خلاصه‌نویسی، نقشه، سوال‌سازی","c":"active_recall","s":["باکتری‌شناسی","انگل‌شناسی"],"g":"both","m":"برای درس‌های پرجزئیات از خلاصه‌نویسی و نقشه‌های مدوفست استفاده کن؛ فقط حفظ نکن، مفهومی بفهم؛ سوال بساز و جواب بده.","e":"opinion","f":["resource_specific"],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R058","t":"مرور دور دوم عفونی‌ها با خلاصه‌نویسی","c":"review_strategy","s":["باکتری‌شناسی","انگل‌شناسی","ویروس‌شناسی","قارچ‌شناسی"],"g":"both","m":"در دور دوم برای همه‌ی عفونی‌ها خلاصه‌نویسی انجام بده؛ فیلم برای عفونی خوب نیست، فقط مرور.","e":"opinion","f":[],"x":"SRC-02","n":2,"cf":"C6","st":"approved"},{"id":"R059","t":"زمان مرور بیوشیمی و باکتری نزدیک آزمون","c":"review_strategy","s":["بیوشیمی","باکتری‌شناسی"],"g":"both","m":"بیوشیمی بهتر است نزدیک آزمون مرور شود؛ باکتری و ماژورها هم.","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R060","t":"آناتومی بیشتر حفظی، فیزیو مفهومی","c":"subject_specific","s":["آناتومی","فیزیولوژی"],"g":"both","m":"آناتومی بیشتر حفظی است و فیزیولوژی مفهومی.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R061","t":"آناتومی: اطلس/نتر و تصویرسازی","c":"subject_specific","s":["آناتومی","آناتومی تنه (قفسه سینه، شکم، لگن)"],"g":"both","m":"از اطلس یا نتر استفاده کن؛ تصویرسازی ذهنی، به‌ویژه توراکس، شکم و لگن.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R062","t":"آناتومی: مسیرسازی عروق و اعصاب","c":"subject_specific","s":["آناتومی"],"g":"both","m":"مسیر عروق و اعصاب را همراه شاخه‌ها و نفوذها بساز.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R063","t":"آناتومی: توضیح دادن به خود","c":"active_recall","s":["آناتومی"],"g":"both","m":"مطلب را برای خودت توضیح بده (self-explanation).","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R064","t":"ترتیب منبع آناتومی/فیزیو: گنجینه سیب سپس مدوفست","c":"resource_selection","s":["آناتومی","فیزیولوژی"],"g":"both","m":"گنجینه (سیب) برای آنا و فیزیو و بعد مدوفست.","e":"opinion","f":["resource_specific","needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R065","t":"بافت: هفته‌ای ۲ بار؛ مرور با تست زیاد","c":"subject_specific","s":["بافت‌شناسی"],"g":"both","m":"بافت‌شناسی هفته‌ای ۲ بار کافی است؛ مرور با تست زیاد.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R066","t":"جنین مشکل اصلی؛ فیلم اسموزیس","c":"subject_specific","s":["جنین‌شناسی"],"g":"both","m":"جنین‌شناسی مشکل اصلی است؛ احتمالاً فیلم اسموزیس مفید است.","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R067","t":"فیزیولوژی را همان لحظه یاد بگیر","c":"subject_specific","s":["فیزیولوژی"],"g":"both","m":"فیزیولوژی را همان لحظه یاد بگیر و تا مفهوم جا نیفتاده به قسمت یا ساعت بعد نرو.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R068","t":"بیوشیمی: رسم چرخه‌ها و مرور مداوم","c":"subject_specific","s":["بیوشیمی"],"g":"both","m":"چرخه‌ها را رسم کن و مدام مرور کن.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R069","t":"۶۰ روز مداوم انگل و باکتری، ۲ ساعت","c":"study_scheduling","s":["انگل‌شناسی","باکتری‌شناسی"],"g":"rank","m":"نویسنده ۶۰ روز مداوم، حدود ۲ ساعت در روز، انگل و باکتری خوانده است.","e":"personal_experience","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"R070","t":"یک روز نخواندن تلاش چند هفته را از بین می‌برد","c":"motivation_consistency","s":["عمومی"],"g":"rank","m":"ادعای پیوستگی: یک روز نخواندن تلاش چند هفته را هدر می‌دهد.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R071","t":"برای اصول/اپید: اول تست بعد سیب","c":"question_practice","s":["اپیدمیولوژی","اصول خدمات سلامت"],"g":"both","m":"اول گنجینه مدوفست، بعد مدوفست، و روزهای آخر سیب؛ سیب اول نباشد.","e":"opinion","f":["resource_specific"],"x":"SRC-02","n":2,"cf":"C2","st":"approved"},{"id":"R072","t":"برنامه را روی کاغذ بنویس","c":"study_scheduling","s":["عمومی"],"g":"both","m":"برنامه را در ذهن نچین؛ روی کاغذ بنویس.","e":"opinion","f":[],"x":"SRC-02","n":1,"cf":null,"st":"approved"},{"id":"R073","t":"به دیگران توجه نکن؛ کار خودت را جلو ببر","c":"motivation_consistency","s":["عمومی"],"g":"both","m":"به بقیه توجه نکن و کار خودت را جلو ببر.","e":"opinion","f":["needs_interpretation"],"x":"SRC-02","n":1,"cf":null,"st":"pending"},{"id":"B2-R046","t":"ساعت مطالعه‌ی روزانه بر اساس پایه و هدف","c":"study_scheduling","s":["عمومی"],"g":"both","m":"ساعت مطالعه‌ی روزانه به پایه‌ی درسی و هدف (پاس یا استریت) بستگی دارد.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R047","t":"تداوم و ساعت ثابت مهم‌تر از ساعت زیاد","c":"motivation_consistency","s":["عمومی"],"g":"both","m":"هدف مطالعه‌ی زیاد نیست؛ داشتن ساعت ثابت و تداوم است.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R048","t":"ساعت پیشنهادی بر اساس پروفایل (۶ تا ۱۰ ساعت)","c":"study_scheduling","s":["عمومی"],"g":"both","m":"پایه خوب+پاس ۶ ساعت، پایه خوب+استریت ۸، پایه ضعیف+پاس ۶–۸، پایه ضعیف+استریت ۱۰ ساعت؛ فقط نقطه‌ی شروع.","e":"expert_advice","f":["needs_interpretation"],"x":"B2-SRC-02","n":1,"cf":null,"st":"pending"},{"id":"B2-R049","t":"آزمون علوم پایه مثل کنکور نیست","c":"exam_preparation","s":["عمومی"],"g":"both","m":"آزمون معمولاً آن‌قدر سخت نیست که نگران پاس‌نشدن باشی.","e":"expert_advice","f":["needs_interpretation"],"x":"B2-SRC-02","n":1,"cf":null,"st":"pending"},{"id":"B2-R050","t":"در یک ماه: دو هفته مطالعه، دو هفته مرور","c":"study_scheduling","s":["عمومی"],"g":"both","m":"برای یک ماه باقی‌مانده: نیمه‌ی اول مطالعه، نیمه‌ی دوم مرور.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R051","t":"تقسیم مطالعه به بازه‌های ۱٫۵ تا ۲ ساعته","c":"study_scheduling","s":["عمومی"],"g":"both","m":"۶ ساعت = ۴ بازه‌ی ۱٫۵ساعته؛ ۸ ساعت = ۴ بازه‌ی ۲ساعته.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R052","t":"نمونه‌ی تخصیص بازه‌ها به دروس","c":"study_scheduling","s":["فیزیولوژی","بافت‌شناسی","جنین‌شناسی","باکتری‌شناسی","بیوشیمی","اصول خدمات","معارف","ایمنی‌شناسی"],"g":"both","m":"نمونه: فیزیو ۶، بافت/جنین ۵، عفونی ۵، بیوشیمی ۲، اصول/معارف/ایمنی هرکدام ۱ بازه (نمونه است نه نسخه).","e":"expert_advice","f":["needs_interpretation"],"x":"B2-SRC-02","n":1,"cf":null,"st":"pending"},{"id":"B2-R053","t":"زبان: روزانه ۲۰ دقیقه جدا از بازه‌ها","c":"subject_specific","s":["زبان"],"g":"both","m":"روزانه ۲۰ دقیقه تست زبان (سال‌های قبل) خارج از بازه‌های اصلی.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R054","t":"یک درس را چند روز پشت‌هم نخوان","c":"study_scheduling","s":["عمومی"],"g":"both","m":"بقچه‌ای (چند روز فقط یک درس) نخوان؛ چند درس را در برنامه ترکیب کن تا قبلی‌ها فراموش نشوند.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R055","t":"فیلم آموزشی فقط برای مباحث سوال‌خیز","c":"resource_selection","s":["عمومی"],"g":"both","m":"از فیلم‌های آموزشی فقط مباحث سوال‌خیز را ببین؛ فیلم مرور سریع بیشتر برای دروس عمومی است.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":"C6","st":"approved"},{"id":"B2-R056","t":"کمال‌گرا نباش؛ اولویت‌بندی کن","c":"exam_prioritization","s":["عمومی"],"g":"both","m":"انتظار نداشته باش همه‌ی مباحث را کامل بخوانی؛ اولویت‌بندی کن.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":3,"cf":null,"st":"approved"},{"id":"B2-R057","t":"دو هفته‌ی آخر: تست مروری و بازیابی","c":"review_strategy","s":["عمومی"],"g":"both","m":"دو هفته‌ی آخر تست مروری بزن و مطالب سوال‌خیزِ فراموش‌شده را بازیابی کن.","e":"expert_advice","f":["resource_specific"],"x":"B2-SRC-02","n":3,"cf":null,"st":"approved"},{"id":"B2-R058","t":"حداکثر ۳–۴ آزمون جامع؛ سوال‌های غلط/شک‌دار را نشان‌دار کن","c":"exam_preparation","s":["عمومی"],"g":"both","m":"قبل از امتحان حداکثر ۳–۴ آزمون جامع بده و سوال‌های نامطمئن یا غلط را نشان‌دار و مطالعه کن؛ روش کنکور اینجا فقط برای محک است.","e":"expert_advice","f":[],"x":"B2-SRC-02","n":1,"cf":null,"st":"approved"},{"id":"B2-R059","t":"بیوشیمی و دروس عمومی: سکوی جهش نمره","c":"subject_specific","s":["بیوشیمی","اصول خدمات","اپیدمیولوژی","معارف"],"g":"both","m":"بیوشیمی و دروس عمومی با حجم کمتر می‌توانند نمره را بالا ببرند.","e":"expert_advice","f":["needs_interpretation"],"x":"B2-SRC-02","n":1,"cf":null,"st":"pending"},{"id":"B2-R060","t":"دروس عمومی: اول تست، بعد سیب سبز","c":"question_practice","s":["اصول خدمات","اپیدمیولوژی","معارف"],"g":"both","m":"برای دروس عمومی اول تست بزن و بعد مبحث را در سیب سبز بخوان.","e":"expert_advice","f":["needs_interpretation","resource_specific"],"x":"B2-SRC-02","n":2,"cf":null,"st":"pending"},{"id":"B2-R061","t":"تک‌منبعی جلو برو","c":"resource_selection","s":["عمومی"],"g":"both","m":"برای هر درس یک منبع اصلی انتخاب کن.","e":"expert_advice","f":[],"x":"B2-SRC-03","n":1,"cf":null,"st":"approved"},{"id":"B2-R062","t":"آزمون آزمایشی مبتنی بر سوالات سال‌های قبل","c":"exam_preparation","s":["عمومی"],"g":"both","m":"آزمونی را بزن که بر پایه‌ی سوالات گذشته باشد، نه تألیفی (تألیفی‌ها سخت‌ترند و روحیه را می‌شکنند).","e":"expert_advice","f":[],"x":"B2-SRC-03","n":1,"cf":null,"st":"approved"},{"id":"B2-R063","t":"حذف انتخابی: برای استریت حذف نکن، برای پاس ایمنی قابل حذف","c":"exam_prioritization","s":["ایمنی‌شناسی"],"g":"both","m":"برای استریت چیزی را حذف نکن؛ برای پاس فقط مباحث کم‌اهمیت (مثلاً ایمنی) گزینه‌ی حذف‌اند.","e":"expert_advice","f":[],"x":"B2-SRC-03","n":1,"cf":"C5","st":"approved"},{"id":"B2-R064","t":"تست‌خوانی به شرط خواندن درسنامه‌ی مبحث بعد از هر تست","c":"question_practice","s":["عمومی"],"g":"both","m":"می‌توانی تست‌محور بروی به شرط اینکه بعد از هر تست مبحثش را در درسنامه بخوانی.","e":"expert_advice","f":[],"x":"B2-SRC-03","n":1,"cf":null,"st":"approved"},{"id":"B2-R065","t":"با بیس خوب از صفر شروع نکن","c":"study_scheduling","s":["عمومی"],"g":"rank","m":"اگر بیس خوبی داری و هدفت استریت است، تست‌محور و مرورمحور برو و از صفر نخوان.","e":"expert_advice","f":[],"x":"B2-SRC-04","n":1,"cf":null,"st":"approved"},{"id":"B2-R066","t":"اشتراک یک‌ماهه‌ی سایت تست و شروع از مباحث شایع","c":"resource_selection","s":["فیزیولوژی","آناتومی","بافت‌شناسی"],"g":"both","m":"یک اشتراک یک‌ماهه تهیه کن و از مباحث شایع فیزیو، آناتومی و بافت شروع کن.","e":"expert_advice","f":["needs_interpretation","resource_specific","time_sensitive"],"x":"B2-SRC-04","n":1,"cf":null,"st":"pending"}];
const CF={C2:'تجربه‌ها درباره‌ی شروع با جزوه یا شروع با تست هم‌نظر نیستند؛ بسته به تسلط فعلی و زمان باقی‌مانده انتخاب کن.',C3:'زمان لازم در تجربه‌ها بسته به هدف (پاس یا رتبه) فرق می‌کند.',C5:'جایگاه ایمنی‌شناسی در تجربه‌ها یکسان نیست: برای یادگیری بلندمدت مهم و برای پاس قابل حذف دانسته شده.',C6:'تجربه‌ها درباره‌ی فیلم برای عفونی یکسان نیست.'};
const LV={exam_prioritization:1,review_strategy:1,learning_from_mistakes:1,exam_preparation:1,question_practice:1,resource_selection:2,subject_specific:2,active_recall:2,reading_textbooks:2,understanding_concepts:2,study_scheduling:3,motivation_consistency:3},GRP={1:'همین حالا',2:'در این هفته',3:'بلندمدت'};
const FB=[['try','امتحان می‌کنم'],['done','انجام دادم'],['have','خودم انجام می‌دهم'],['irrel','به کارم نمی‌آید']];
const NEED={question_practice:['testLow','noTest','passive'],learning_from_mistakes:['testLow'],active_recall:['passive','testLow'],review_strategy:['behind','testLow'],exam_prioritization:['behind','noTest'],exam_preparation:['noTest','behind'],subject_specific:['testLow','behind','passive'],resource_selection:['testLow','noTest','behind'],understanding_concepts:['testLow','passive'],reading_textbooks:['behind','passive']};
const R=()=>{if(!S.rec)S.rec={goal:'pass',tests:[],fb:{},admin:{}};return S.rec};
const nz=s=>String(s).replace(/ي/g,'ی').replace(/ك/g,'ک').replace(/[\u200c\s]/g,'');
const G=[['آناتومی','تشریح'],['فیزیولوژی','فیزیو'],['بیوشیمی'],['باکتری','میکروب'],['انگل'],['ویروس'],['قارچ'],['اپید'],['اصولخدمات'],['بافت','هیستول'],['جنین'],['ایمنی','ایمونو'],['معارف','انقلاب','اندیشه','اسلام','امامت','نهج'],['زبان']];
const match=(s,name)=>{const a=nz(s),b=nz(name),g=G.find(g=>g.some(k=>a.includes(k)));return g?g.some(k=>b.includes(k)):b.includes(a)};
const adm=r=>R().admin[r.id]||r.st;
function ctx(){const r=R(),T=ymd(new Date()),since=Date.now()-14*864e5,all=S.sessions;
 const cs=S.courses.filter(c=>!c.archived).map(c=>{const t=r.tests.filter(x=>x.courseId===c.id),n=t.reduce((s,x)=>s+x.n,0),ss=all.filter(x=>x.courseId===c.id&&new Date(x.start)>since);
  return{id:c.id,name:c.name,d:daysTo(c),n,pct:n?t.reduce((s,x)=>s+x.n*x.pct,0)/n:null,h:ss.reduce((s,x)=>s+x.minutes,0)/60,foc:avg(ss.map(x=>x.focus).filter(x=>x>0)),prog:progress(c)}});
 const past=S.plan.filter(p=>p.date<T),a=past.length>=3?past.filter(p=>p.status=='done'||p.status=='partial').length/past.length:null;
 const rc=all.filter(x=>new Date(x.start)>since),lg=rc.filter(x=>x.minutes>=90&&x.focus>0).map(x=>x.focus),sh=rc.filter(x=>x.minutes<60&&x.focus>0).map(x=>x.focus),ds=cs.map(c=>c.d).filter(d=>d!=null&&d>=0);
 return{goal:r.goal,cs,a,d:ds.length?Math.min(...ds):null,foc:avg(rc.map(x=>x.focus).filter(x=>x>0)),longBad:lg.length>=3&&sh.length>=3&&avg(lg)<avg(sh)-1,nT:r.tests.length,nQ:r.tests.reduce((s,x)=>s+x.n,0)}}
const sig=c=>{const w=[],D=c.d!=null&&c.d>=0&&c.d<=30;
 if(c.n>=20&&c.pct<60)w.push(['testLow',`درصد تست ${c.name} حدود ${fa(Math.round(c.pct))}٪ (از ${fa(c.n)} سوال)`]);
 if(c.n>=20&&c.pct<60&&c.h>=5)w.push(['passive',`${fa(Math.round(c.h))} ساعت ${c.name} در ۱۴ روز گذشته، ولی درصد تستت پایین است`]);
 if(D&&!c.n)w.push(['noTest',`${fa(c.d)} روز تا امتحان ${c.name} و تستی ثبت نشده`]);
 if(D&&c.prog<50)w.push(['behind',`${fa(c.d)} روز تا امتحان ${c.name} و پیشرفت ${fa(c.prog)}٪`]);
 return w};

const MEDRX=/سیب|مدوفست|پروگنوز|گنجینه|مدیکال|دکتر ?آباد|مدکیو|علوم ?پایه|ماژور|مینور|استریت|اسموزیس|نتر|بولینوس/;
const MEDK=['آناتومی','تشریح','فیزیولوژی','بیوشیمی','باکتری','انگل','ویروس','قارچ','اپید','بافتشناسی','جنینشناسی','ایمنیشناسی','پاتولوژی','فارماکولوژی','داخلی','جراحی'];
/* is this learner in a medical field? Medical-exam-specific advice (sites, "major/minor" subjects...) is hidden for everyone else */
const isMed=()=>{const P=S.profile||{};if(/پزشک|پرستار|دندان|دارو|مامایی|بهداشت|آزمایشگاه|پیراپزشک|تغذیه|فیزیوتراپی|هوشبری|رادیولوژی|اتاق عمل/.test((P.field||'')))return true;
 return S.courses.some(c=>{if(c.archived)return false;const h=c.catalogId&&catFind(c.catalogId);if(h&&h.field.group==='علوم پزشکی')return true;const n=nz(c.name);return MEDK.some(k=>n.includes(k))})};
/* data-driven recommendations: built from this learner's own courses/sessions/plan/tests, work for any field, and always name the course and the numbers */
function dyn(X){
 const out=[],P=S.profile,F=R().fb,T=ymd(new Date()),cap=Math.round((P.dailyHours||2)*60),o=v=>Math.round(v*10)/10,cm=Object.fromEntries(S.courses.map(c=>[c.id,c]));
 const add=(id,lv,sc,t,m,why,act,cs)=>{const f=F[id];if(f&&['have','irrel','done'].includes(f.k))return;out.push({r:{id,t,m,e:'data',n:1,cf:null,act},sc,why:[why],lv,cs:cs||[]})};
 const tot=X.cs.reduce((s,c)=>s+c.h,0);
 X.cs.forEach(c=>{const f=cm[c.id];if(!f)return;
  if(c.d!=null&&c.d>=0&&c.d<=21){const rem=Math.max(0,f.totalHours-doneHours(f));if(rem>=.5){const need=Math.ceil(rem*60/Math.max(1,c.d));
   add('D-crunch-'+c.id,1,2.5+(21-c.d)/21,`برای «${c.name}» همین حالا زمان‌بندی کن`,need>cap*.6?`${fa(c.d)} روز مانده و حدود ${fa(o(rem))} ساعت از حجم درس باقی است؛ یعنی روزی ${fa(need)} دقیقه فقط برای این درس، که بیش از ۶۰٪ ظرفیت روزانهٔ توست. فصل‌های کم‌اهمیت‌تر را کنار بگذار و وقتت را روی فصل‌های مهم و پرتکرار بگذار.`:`${fa(c.d)} روز مانده و حدود ${fa(o(rem))} ساعت باقی است؛ روزی ${fa(need)} دقیقه کافی است. همین الان «ساخت برنامه جدید» را بزن تا این زمان قفل شود.`,`${fa(c.d)} روز تا امتحان «${c.name}»`,{l:'رفتن به برنامه',p:'plan'},[c.name])}}
  if(c.n>=20&&c.pct<60)add('D-wrong-'+c.id,1,2,`غلط‌های «${c.name}» را دسته‌بندی کن`,`درصد تست «${c.name}» حدود ${fa(Math.round(c.pct))}٪ است (از ${fa(c.n)} سوال). قبل از خواندن مطلب جدید، غلط‌ها را در سه دسته بنویس: «مفهوم را نمی‌دانستم»، «یادم نبود»، «بی‌دقتی». فقط دستهٔ اول را دوباره بخوان.`,`درصد تست «${c.name}»: ${fa(Math.round(c.pct))}٪`,{l:'ثبت تست جدید',p:'courses'},[c.name]);
  if(c.d!=null&&c.d>=0&&c.d<=45&&!c.n)add('D-notest-'+c.id,2,1.4,`اولین تست «${c.name}» را ثبت کن`,`${fa(c.d)} روز تا امتحان «${c.name}» مانده و هنوز تستی ثبت نکرده‌ای. حتی ۱۰ سوال کافی است تا بفهمیم کدام بخش ضعیف است. نتیجه را از «درس‌ها ← ثبت تست» وارد کن.`,`بدون تست ثبت‌شده`,{l:'رفتن به درس‌ها',p:'courses'},[c.name]);
  if(!(f.topics||[]).length&&(c.prog>0||(c.d!=null&&c.d>=0&&c.d<=90)))add('D-topics-'+c.id,3,1,`فصل‌های «${c.name}» را وارد کن`,`برای «${c.name}» فصلی ثبت نشده است. با افزودن فصل‌ها، برنامه‌ساز می‌تواند هر جلسه را به یک فصل مشخص بدهد و مرور با فاصله فعال می‌شود؛ هر دو پیشرفت تدریجی را سریع‌تر می‌کنند.`,`بدون فصل ثبت‌شده`,{l:'رفتن به درس‌ها',p:'courses'},[c.name])});
 /* top-priority course that gets little time */
 if(tot>=3)priorities().slice().sort((a,b)=>b.score-a.score).slice(0,3).forEach(p=>{const c=X.cs.find(x=>x.id==p.c.id);if(!c)return;const sh=c.h/tot;
  if(sh<.15)add('D-neglect-'+c.id,2,1.8,`«${c.name}» اولویت بالا ولی زمان کم`,`در ۱۴ روز گذشته فقط ${fa(Math.round(sh*100))}٪ مطالعه‌ات (${fa(o(c.h))} ساعت) به «${c.name}» رسیده، درحالی‌که جزو سه درس اولویت‌دار توست. یک جلسهٔ ثابت هفتگی برایش قفل کن یا برنامه را دوباره بساز.`,`سهم زمان ${fa(Math.round(sh*100))}٪ در ۱۴ روز`,{l:'رفتن به برنامه',p:'plan'},[c.name])});
 /* rebalance: a strong course vs the weakest tested one */
 const tested=X.cs.filter(c=>c.n>=20),strong=tested.filter(c=>c.pct>=80).sort((a,b)=>b.pct-a.pct)[0],weak=tested.filter(c=>c.pct<70).sort((a,b)=>a.pct-b.pct)[0];
 if(strong&&weak&&strong.id!==weak.id)add('D-rebal-'+strong.id+'-'+weak.id,2,1.5,`از «${strong.name}» کم کن، به «${weak.name}» اضافه کن`,`«${strong.name}» با ${fa(Math.round(strong.pct))}٪ در وضعیت خوبی است ولی «${weak.name}» روی ${fa(Math.round(weak.pct))}٪ مانده. بخشی از زمان درس قوی‌تر را به درس ضعیف‌تر بده؛ بازده هر ساعت در درس ضعیف بیشتر است.`,`${fa(Math.round(strong.pct))}٪ در برابر ${fa(Math.round(weak.pct))}٪`,{l:'رفتن به برنامه',p:'plan'},[strong.name,weak.name]);
 const due=dueTopics(S.courses,T);
 if(due.length>=3){const by={};due.forEach(({c})=>by[c.name]=(by[c.name]||0)+1);const top=Object.entries(by).sort((a,b)=>b[1]-a[1]).slice(0,2).map(([n,k])=>`«${n}» (${fa(k)})`).join('، ');
  add('D-due',1,2.2,`${fa(due.length)} مرور موعد دارد`,`امروز ${fa(due.length)} فصل برای مرور موعد دارد، بیشتر در ${top}. ۱۵ دقیقه مرور سریع از جلسه‌های طولانی بعدی مؤثرتر است.`,`${fa(due.length)} مرور عقب‌مانده یا امروزی`,{l:'رفتن به مرور',p:'revision'})}
 if(X.a!=null&&X.a<.6)add('D-adh',1,2.1,'به‌جای برنامهٔ سنگین‌تر، ثبات بساز',`فقط ${fa(Math.round(X.a*100))}٪ از جلسه‌های گذشته انجام شده. سقف روزانه را بالا نبر: «مسیر پیشرفت تدریجی» در صفحهٔ برنامه تا وقتی پایبندی از ۶۰٪ بالاتر نرود، افزایشی نمی‌دهد. جلسه‌ها را کوتاه کن و یک جلسهٔ ثابت هر روز بگذار.`,`پایبندی ${fa(Math.round(X.a*100))}٪`,{l:'رفتن به برنامه',p:'plan'});
 if(X.longBad)add('D-long',2,1.3,'جلسه‌های بلند را کوتاه کن','تمرکزت در جلسه‌های ۹۰ دقیقه به بالا کمتر از جلسه‌های کوتاه است. «طول جلسه» را در پروفایل روی ۴۵ تا ۶۰ دقیقه بگذار و بین جلسه‌ها استراحت کن.','تمرکز جلسه‌های بلند پایین‌تر است',{l:'رفتن به تنظیمات',p:'settings'});
 if(S.sessions.length<5)add('D-few',1,.8,'چند جلسه با تایمر ثبت کن','هنوز کمتر از ۵ جلسه ثبت شده. با ثبت چند جلسه (و نمرهٔ تمرکز) پیشنهادها دقیق‌تر و شخصی‌تر می‌شوند.','داده کم',{l:'رفتن به تایمر',p:'timer'});
 return out}
function rank(){const X=ctx(),F=R().fb,gl=[],out=[];
 if(X.a!=null&&X.a<.6)gl.push(['lowAdh',`فقط ${fa(Math.round(X.a*100))}٪ از برنامه‌ی گذشته انجام شده`]);
 if(X.longBad)gl.push(['longBad','تمرکزت در جلسه‌های بلند (۹۰ دقیقه به بالا) از جلسه‌های کوتاه کمتر است']);
 if(X.d!=null&&X.d>=60)gl.push(['far',`${fa(X.d)} روز تا نزدیک‌ترین امتحان؛ وقت برنامه‌ریزی بلندمدت است`]);
 const med=isMed();KB.forEach(r=>{if(adm(r)!=='approved')return;if(!med&&MEDRX.test(r.t+' '+r.m))return;const f=F[r.id];if(f&&['have','irrel','done'].includes(f.k))return;
  const gen=r.s.includes('عمومی'),hit=gen?X.cs:X.cs.filter(c=>r.s.some(s=>match(s,c.name)));if(!hit.length)return;
  let why=[];
  if(r.c==='study_scheduling')why=gl.filter(g=>['lowAdh','longBad','far'].includes(g[0]));else if(r.c==='motivation_consistency')why=gl.filter(g=>g[0]==='lowAdh');
  else{const k=NEED[r.c];if(!k)return;why=hit.flatMap(sig).filter(w=>k.includes(w[0]))}
  if(!why.length)return;
  const sc=why.length*.5+(r.g===X.goal||r.g==='both'?.3:-.6)+.1*(r.n-1)+(gen?0:.2)+(f&&f.k==='try'?.1:0);
  out.push({r,sc,why:[...new Set(why.map(w=>w[1]))].slice(0,3),lv:LV[r.c]||2,cs:gen?[]:hit.map(c=>c.name).slice(0,3)})});
 out.push(...dyn(X));
 return out.sort((a,b)=>b.sc-a.sc)}
const card=x=>{const r=x.r,f=R().fb[r.id];
 return`<div class="card"><div class="row" data-st="margin-bottom:6px">${x.why.map(w=>`<span class="tag warn">${esc(w)}</span>`).join('')}${(x.cs||[]).map(n=>`<span class="tag">${esc(n)}</span>`).join('')}</div><b>${esc(r.t)}</b><p>${esc(r.m)}</p>
 <details><summary class="mut">چرا؟</summary><p class="mut">${r.e==='data'?'این پیشنهاد مستقیم از داده‌های ثبت‌شدهٔ خودت (جلسه‌ها، تست‌ها، برنامه و فصل‌ها) ساخته شده، نه از تجربهٔ دیگران.':'بر پایه‌ی '+(r.e==='expert_advice'?'توصیه‌ی مشاور یا استاد':'تجربه‌ی '+(r.n>1?fa(r.n)+' دانشجو':'یک دانشجو'))+' و داده‌ی بالا.'+(r.cf?' '+CF[r.cf]:'')} بعد از اجرا، درصد تست و پایبندی‌ات را دوباره مقایسه می‌کنیم.</p></details>
  ${r.act?`<div class="row" data-st="margin-top:8px"><button class="btn sm" data-a="go" data-id="${r.act.p}">${r.act.l}</button></div>`:''}
 <div class="row" data-st="margin-top:8px">${FB.map(([k,l])=>`<button class="recbtn ${f&&f.k===k?'on':''}" data-a="recfb" data-id="${r.id}" data-v="${k}">${l}</button>`).join('')}</div></div>`};
function admin(){const c={approved:0,pending:0,rejected:0};KB.forEach(r=>c[adm(r)]++);
 return`<div class="card"><p class="mut">تأییدشده ${fa(c.approved)} · در انتظار ${fa(c.pending)} · ردشده ${fa(c.rejected)}. فقط رکوردهای تأییدشده به کاربر نشان داده می‌شوند؛ رکوردهای نیازمند تفسیر تا تأیید شما در انتظار می‌مانند. شناسه‌ی منبع فقط اینجا دیده می‌شود. ویرایش متن و بارگذاری فایل منبع هنوز در این نسخه نیست.</p></div>`+KB.map(r=>{const s=adm(r);return`<div class="card"><div class="row sp"><b>${r.id} · ${esc(r.t)}</b><span class="tag ${s==='approved'?'ok':s==='pending'?'warn':'bad'}">${{approved:'تأییدشده',pending:'در انتظار',rejected:'ردشده'}[s]}</span></div><p class="mut">${esc(r.m)}</p><div class="row"><span class="tag">${r.x}</span>${['approved','pending','rejected'].map(v=>`<button class="recbtn ${s===v?'on':''}" data-a="recadm" data-id="${r.id}" data-v="${v}">${{approved:'تأیید',pending:'در انتظار',rejected:'رد'}[v]}</button>`).join('')}</div></div>`}).join('')}
function page(){const X=ctx(),r=R(),all=rank(),g=[1,2,3].map(l=>({l,a:all.filter(x=>x.lv===l).slice(0,3)})).filter(x=>x.a.length);
 const rows=X.cs.map(c=>({c,w:sig(c).length})).sort((a,b)=>b.w-a.w||(a.c.d??999)-(b.c.d??999)).slice(0,8),o=v=>Math.round(v*10)/10;
 return`<h2>پیشنهادهای هوشمند</h2>
 <div class="grid"><div class="card stat"><b>${X.d==null?'—':fa(X.d)}</b><span>روز تا نزدیک‌ترین امتحان</span></div><div class="card stat"><b>${X.a==null?'—':fa(Math.round(X.a*100))+'٪'}</b><span>پایبندی به برنامه</span></div><div class="card stat"><b>${X.foc==null?'—':fa(o(X.foc))}</b><span>میانگین تمرکز ۱۴ روز</span></div><div class="card stat"><b>${X.nT?fa(X.nQ):'—'}</b><span>سوال حل‌شده</span></div></div>
 <div class="card"><h3>وضعیت درس‌ها</h3><table><tr><th>درس</th><th>تست</th><th>ساعت ۱۴ روز</th><th>تمرکز</th><th>امتحان</th></tr>${rows.map(({c})=>`<tr><td>${esc(c.name)}</td><td>${c.n?fa(Math.round(c.pct))+'٪':'—'}</td><td>${fa(o(c.h))}</td><td>${c.foc==null?'—':fa(o(c.foc))}</td><td>${c.d==null?'—':fa(c.d)+' روز'}</td></tr>`).join('')}</table>${X.nT?'':'<p class="mut">نتیجه‌ی تست‌ها را از صفحه‌ی «درس‌ها» (دکمه‌ی «ثبت تست») وارد کن.</p>'}</div>
 ${g.length?g.map(x=>`<h3>${GRP[x.l]}</h3>${x.a.map(card).join('')}`).join(''):'<div class="card"><b>فعلاً پیشنهادی نیست.</b><p class="mut">پیشنهادها از روی جلسه‌های مطالعه، پایبندی به برنامه و نتیجه‌ی تست‌ها ساخته می‌شود. جلسه‌ها را با تایمر ثبت کن و نتیجه‌ی تست‌ها را از صفحه‌ی «درس‌ها» وارد کن.</p></div>'}
 <div class="row"><b>هدف:</b>${[['pass',isMed()?'پاس شدن':'قبولی با اطمینان'],['rank',isMed()?'رتبه/استریت':'نمرهٔ بالا']].map(([k,l])=>`<button class="recbtn ${r.goal===k?'on':''}" data-a="recgoal" data-v="${k}">${l}</button>`).join('')}</div>
 ${ctx.isOwner?admin():''}`}
return{page,rank,ctx,KB,actions:(id,b)=>({
 recgoal(){R().goal=b.dataset.v;save();render()},
 recfb(){R().fb[id]={k:b.dataset.v,ts:Date.now()};save();render()},
 recadm(){R().admin[id]=b.dataset.v;save();render()},
 rectestm(){const c=S.courses.find(x=>x.id==id);if(!c)return;modal(`<h3>ثبت نتیجه‌ی تست — ${esc(c.name)}</h3><div class="row"><input id="rt_n" type="number" min="1" placeholder="تعداد سوال"><input id="rt_p" type="number" min="0" max="100" placeholder="درصد درست"></div><div class="row" data-st="margin-top:10px"><button class="btn" data-a="rectest" data-id="${c.id}">ثبت</button><button class="btn ghost" data-a="close">بستن</button></div>`)},
 rectest(){const n=+$('#rt_n').value,p=+$('#rt_p').value;if(!(n>0)||$('#rt_p').value===''||p<0||p>100)return toast('تعداد سوال و درصد (۰ تا ۱۰۰) را درست وارد کنید');R().tests.push({id:uid(),courseId:id,date:ymd(new Date()),n,pct:p});save();closeModal();render();toast('نتیجه ثبت شد')}})}})();
view.rec=()=>MTREC.page();

/* ---------- Events ---------- */
root.addEventListener('click',e=>{const b=e.target.closest('[data-a]');if(!b)return;const a=b.dataset.a,id=b.dataset.id,v=b.dataset.v;
  const A={
   go(){page=id;render();host.scrollIntoView({block:'start'})},...MTREC.actions(id,b),
   gen(){generatePlan();render()},
   pln(){const L=PLN();if(id=='mode')L.mode=v;else if(id=='rest'){const d=+v;L.rest=L.rest.includes(d)?L.rest.filter(x=>x!=d):[...L.rest,d]}else L[id]=!L[id];save();generatePlan();render()},
   rampon(){const r=RAMP();r.on=!r.on;save();render();toast(r.on?'مسیر تدریجی روشن شد؛ برنامه جدید بسازید':'مسیر تدریجی خاموش شد')},
   ramppct(){RAMP().pct=+v;save();render();toast('گام هفتگی '+fa(+v)+'٪ شد؛ برای اعمال، برنامه جدید بسازید')},
   quick(){const pr=priorities();if(!pr.length){toast('ابتدا درس اضافه کنید');return}const c=pr.slice().sort((a,b)=>b.score-a.score)[0].c;S.timer={courseId:c.id,topicId:null,topic:'',acc:0,startedAt:Date.now(),running:true,distractions:0};save();page='timer';render()},
   onboard(){const P=S.profile;modal(`<form data-f="profile"><h3>ارزیابی اولیه</h3><div class="f">${field('نام','name',P.name)}${num('سن','age',P.age,5,90)}${sel('سطح تحصیلی','level',['دانش‌آموز','دبیرستان','دانشجو','تحصیلات تکمیلی','یادگیرنده مستقل','سایر'],P.level)}${field('رشته','field',P.field)}${field('ترم/پایه','term',P.term)}${field('هدف اصلی','goal',P.goal)}${field('بیداری','wake',P.wake,'time')}${field('خواب','sleep',P.sleep,'time')}${field('شروع بازه مطالعه','studyFrom',P.studyFrom,'time')}${field('پایان بازه مطالعه','studyTo',P.studyTo,'time')}${num('مطالعه روزانه (ساعت)','dailyHours',P.dailyHours,1,16)}${num('طول جلسه (دقیقه)','session',P.session,15,180)}${num('استراحت (دقیقه)','breakMin',P.breakMin,3,45)}${num('تمرکز (۱–۱۰)','focus',P.focus)}${num('تعلل (۱–۱۰)','procrast',P.procrast)}${num('پایداری (۱–۱۰)','consistency',P.consistency)}${num('خستگی ذهنی (۱–۱۰)','fatigue',P.fatigue)}</div><label>روزهای مطالعه</label><div class="row">${['ی','د','س','چ','پ','ج','ش'].map((n,i)=>`<label><input type="checkbox" name="day${i}" data-st="width:auto" ${P.days.includes(i)?'checked':''}> ${n}</label>`).join('')}</div><p class="mut">این اطلاعات فقط روی همین مرورگر ذخیره می‌شود و برای ساخت برنامه لازم است.</p><div class="row"><button class="btn">ذخیره</button><button type="button" class="btn ghost" data-a="close">انصراف</button></div></form>`)},
   topics(){openTopics(id)},
   tlearn(){const t=S.courses.find(x=>x.id==id).topics.find(x=>x.id==b.dataset.t);markLearned(t,ymd(new Date()),S.settings.srs);save();openTopics(id);render()},
   tdel(){const c=S.courses.find(x=>x.id==id);c.topics=c.topics.filter(x=>x.id!=b.dataset.t);S.sessions=unlinkTopic(S.sessions,b.dataset.t);S.plan=unlinkPlanTopic(S.plan,b.dataset.t);save();openTopics(id);render()},
   rate(){const t=S.courses.find(x=>x.id==id).topics.find(x=>x.id==b.dataset.t);reviewTopic(t,+v,ymd(new Date()),S.settings.srs);save();render();toast('مرور ثبت شد')},
   close:closeModal,
   course(){const c=S.courses.find(x=>x.id==id)||{name:'',credits:3,importance:7,difficulty:6,mastery:5,totalHours:30,baseDoneHours:0,examDate:'',weeklyClassHours:2,notes:''};
     modal(`<form data-f="course" data-id="${id||''}"><h3>${id?'ویرایش':'افزودن'} درس</h3>${id?'':catPicker()}<div class="f">${field('نام درس','name',c.name,'text','required')}${S.profile.level=='دانشجو'?num('تعداد واحد','credits',c.credits,0,10):''}${num('اهمیت (۱–۱۰)','importance',c.importance)}${num('سختی (۱–۱۰)','difficulty',c.difficulty)}${num('تسلط فعلی (۱–۱۰)','mastery',c.mastery)}${num('کل حجم (ساعت)','totalHours',c.totalHours,1,1000)}${num('انجام‌شده قبلی (ساعت)','baseDoneHours',c.baseDoneHours,0,1000)}${field('تاریخ امتحان','examDate',c.examDate,'date')}${num('ساعت کلاس هفتگی','weeklyClassHours',c.weeklyClassHours,0,40)}</div>${field('یادداشت','notes',c.notes)}<div class="row"><button class="btn">ذخیره</button><button type="button" class="btn ghost" data-a="close">انصراف</button></div></form>`)},
   arch(){const c=S.courses.find(x=>x.id==id);c.archived=!c.archived;save();render()},
   delc(){modal(`<h3>حذف درس؟</h3><p>درس و جلسات و برنامه مربوط به آن حذف می‌شود.</p><div class="row"><button class="btn bad" data-a="delc2" data-id="${id}">حذف</button><button class="btn ghost" data-a="close">انصراف</button></div>`)},
   delc2(){S.courses=S.courses.filter(c=>c.id!=id);S.sessions=S.sessions.filter(x=>x.courseId!=id);S.plan=S.plan.filter(p=>p.courseId!=id);save();closeModal();render();toast('درس حذف شد')},
   why(){const p=S.plan.find(x=>x.id==id);modal(whyHtml(p))},
   pst(){const p=S.plan.find(x=>x.id==id);p.status=v;p.locked=true;if(v=='missed')rescheduleMissed(p);save();render()},
   pdel(){S.plan=S.plan.filter(p=>p.id!=id);save();render()},
   pedit(){const p=S.plan.find(x=>x.id==id);modal(`<form data-f="pedit" data-id="${id}"><h3>ویرایش جلسه</h3>${field('تاریخ','date',p.date,'date')}${p.start?field('ساعت شروع','start',p.start,'time'):''}${num('دقیقه','minutes',p.minutes,10,240)}<p class="mut">هم‌پوشانی یا قرار گرفتن در زمان کلاس/کار پذیرفته نمی‌شود. جلسه ویرایش‌شده قفل می‌شود.</p><div class="row"><button class="btn">ذخیره</button><button type="button" class="btn ghost" data-a="close">انصراف</button></div></form>`)},
   avail(){const P=S.profile;modal(`<form data-f="avail"><h3>بازه‌های آزاد و مشغولیت</h3><p class="mut">هر خط یک بازه، مثل <b dir="ltr">07:00-12:00</b>. برای کلاس/کار می‌توانید برچسب هم بنویسید: <b dir="ltr">09:00-11:00 کلاس</b></p>${[6,0,1,2,3,4,5].map(d=>`<div class="card"><b>${DN[d]}</b><div class="f"><label>آزاد برای مطالعه<textarea name="free${d}" rows="2" dir="ltr">${((P.availability||{})[d]||[]).map(x=>x.from+'-'+x.to).join('\\n')}</textarea></label><label>کلاس / کار / تعهد<textarea name="busy${d}" rows="2" dir="ltr">${((P.busy||{})[d]||[]).map(x=>x.from+'-'+x.to+' '+(x.label||'')).join('\\n')}</textarea></label></div></div>`).join('')}<div class="row"><button class="btn">ذخیره</button><button type="button" class="btn ghost" data-a="close">انصراف</button></div></form>`)},
   startp(){const p=S.plan.find(x=>x.id==id);S.timer={courseId:p.courseId,topic:'',planId:id,acc:0,startedAt:Date.now(),running:true,distractions:0};save();page='timer';render()},
   tpause(){const T=S.timer;if(T.running){T.acc+=Date.now()-T.startedAt;T.running=false}else{T.startedAt=Date.now();T.running=true}save();render()},
   tdis(){S.timer.distractions++;save();render()},
   tend(){const T=S.timer;if(T.running){T.acc+=Date.now()-T.startedAt;T.running=false;save()}
     modal(`<form data-f="eval"><h3>ارزیابی کوتاه جلسه (${fa(Math.max(1,Math.round(T.acc/60000)))} دقیقه)</h3>${num('چقدر تمرکز داشتید؟ (۱–۱۰)','focus',6)}${num('چقدر خسته‌اید؟ (۱–۱۰)','fatigue',5)}${num('چقدر یاد گرفتید؟ (۱–۱۰)','learning',6)}<label><input type="checkbox" name="harder" data-st="width:auto"> سخت‌تر از انتظار بود</label><label><input type="checkbox" name="completed" data-st="width:auto" checked> کار برنامه‌ریزی‌شده را کامل کردم</label><label>یادداشت<input name="notes"></label><button class="btn">ثبت جلسه</button></form>`)},
   dels(){S.sessions=S.sessions.filter(x=>x.id!=id);save();render()},
   fb(){S.feedback[id]=v;save();render();toast('بازخورد شما ثبت شد')},
   wsave(){root.querySelectorAll('[data-f=weights] input').forEach(i=>S.weights[i.name]=Math.max(0,+i.value||0));save();toast('وزن‌ها ذخیره شد')},
   wreset(){S.weights={...DEFAULT_WEIGHTS};save();render()},
   export(){download(JSON.stringify(S,null,2),'mindtrack-data.json')},
   import(){$('#file').click()},
   wipe(){modal(`<h3>حذف همه داده‌ها؟</h3><p>این کار قابل بازگشت نیست. ابتدا خروجی JSON بگیرید.</p><div class="row"><button class="btn bad" data-a="wipe2">حذف همه</button><button class="btn ghost" data-a="close">انصراف</button></div>`)},
   wipe2(){S=migrateState(emptyState()).state;save();closeModal();page='dash';render()},
   retry(){flush()},dlmine(){download(conflictMine||JSON.stringify(S,null,2),'mindtrack-local-copy.json')},
   importok(){const j=pendingImport;pendingImport=null;if(!j)return;const base=emptyState(),hasDemo=j.courses.some(c=>c.demo)||j.sessions.some(x=>x.demo)||(j.profile&&j.profile.demo);
     const n=hasDemo?{...base,...j,profile:j.profile.demo?base.profile:j.profile,courses:j.courses.filter(c=>!c.demo),sessions:j.sessions.filter(x=>!x.demo),plan:[],rec:undefined}:{...base,...j};
     S=migrateState(n).state;save();closeModal();page='dash';render();toast(hasDemo?'داده‌ها وارد شد (داده‌های نمونهٔ داخل فایل حذف شد)':'داده‌ها وارد شد')},
  };A[a]&&A[a]()});
root.addEventListener('submit',e=>{const f=e.target.closest('[data-f]');if(!f)return;e.preventDefault();const d=Object.fromEntries(new FormData(f)),k=f.dataset.f,N=x=>Math.max(0,+x||0);
  if(k=='profile'){const P=S.profile;Object.assign(P,{name:d.name,age:N(d.age),level:d.level,field:d.field,term:d.term,goal:d.goal,wake:d.wake,sleep:d.sleep,studyFrom:d.studyFrom,studyTo:d.studyTo,dailyHours:N(d.dailyHours)||1,session:N(d.session)||60,breakMin:N(d.breakMin)||10,focus:N(d.focus),procrast:N(d.procrast),consistency:N(d.consistency),fatigue:N(d.fatigue),demo:false,days:[0,1,2,3,4,5,6].filter(i=>d['day'+i])});{const av=P.availability||{};[0,1,2,3,4,5,6].forEach(i=>{av[i]=P.days.includes(i)?((av[i]&&av[i].length)?av[i]:[{from:P.studyFrom,to:P.studyTo}]):[]});P.availability=av}S.onboarded=true;closeModal();toast('پروفایل ذخیره شد')}
  if(k=='course'){const o={name:d.name.trim(),credits:N(d.credits)||0,importance:N(d.importance),difficulty:N(d.difficulty),mastery:N(d.mastery),totalHours:N(d.totalHours)||1,baseDoneHours:N(d.baseDoneHours),examDate:d.examDate,weeklyClassHours:N(d.weeklyClassHours),notes:d.notes};
    if(!o.name){toast('نام درس الزامی است');return}if(f.dataset.id)Object.assign(S.courses.find(c=>c.id==f.dataset.id),o);else{const hit=d.catalogId&&catFind(d.catalogId),topics=hit&&d.cat_topics?hit.course.chapters.map(n=>makeTopic(n,60,Math.round(o.difficulty)||5)):[];
      S.courses.push({id:uid(),archived:false,topics,...(hit?{category:hit.field.name,catalogId:d.catalogId}:{}),...o})}closeModal();toast('درس ذخیره شد')}
  if(k=='topic'){const c=S.courses.find(x=>x.id==f.dataset.id),n=(d.name||'').trim();if(!n){toast('نام فصل الزامی است');return}c.topics.push(makeTopic(n,N(d.estMinutes)||60,N(d.difficulty)||5));save();render();openTopics(c.id);return}
  if(k=='pedit'){const p=S.plan.find(x=>x.id==f.dataset.id),m=N(d.minutes)||p.minutes,date=d.date||p.date,start=d.start||p.start;
    if(start){const c={date,start,end:toHM(Math.min(1500,toMin(start)+m))},bad=conflict(S.profile,S.plan,c,p.id);if(bad){toast(bad=='overlap'?'این بازه با جلسه دیگری هم‌پوشانی دارد':'این بازه در زمان مشغولیت شما یا بعد از نیمه‌شب است');return}p.start=c.start;p.end=c.end}
    p.date=date;p.minutes=m;p.locked=true;closeModal()}
  if(k=='avail'){const P=S.profile,av={},bz={};for(let i=0;i<7;i++){const x=parseIntervals(d['free'+i]),y=parseIntervals(d['busy'+i]);if(x.err||y.err){toast(DN[i]+': '+(x.err||y.err));return}av[i]=x.list.map(({from,to})=>({from,to}));bz[i]=y.list}
    P.availability=av;P.busy=bz;P.days=[0,1,2,3,4,5,6].filter(i=>av[i].length);closeModal();toast('بازه‌ها ذخیره شد')}
  if(k=='tstart'){if(!d.courseId){toast('ابتدا یک درس اضافه کنید');return}const lk=resolveSessionTopic(S.courses,d.courseId,d.topicId);S.timer={courseId:d.courseId,topicId:lk?lk.topicId:null,topic:lk?lk.topic:d.topic,acc:0,startedAt:Date.now(),running:true,distractions:0}}
  if(k=='eval'){const T=S.timer;S.sessions.push({id:uid(),courseId:T.courseId,topicId:T.topicId||null,topic:T.topic,start:new Date(Date.now()-T.acc).toISOString(),minutes:Math.max(1,Math.round(T.acc/60000)),focus:N(d.focus),fatigue:N(d.fatigue),learning:N(d.learning),harder:!!d.harder,completed:!!d.completed,distractions:T.distractions,notes:d.notes});
    if(T.planId){const p=S.plan.find(x=>x.id==T.planId);if(p){p.status=d.completed?'done':'partial';p.locked=true}}S.timer=null;closeModal();toast('جلسه ثبت شد')}
  save();render();
});
root.addEventListener('change',e=>{if(e.target.name==='courseId'&&e.target.closest('form[data-f=tstart]')){fillTopicSelect();return}if(e.target.id!=='file')return;const inp=e.target,f=inp.files[0];if(!f)return;const r=new FileReader();r.onload=()=>{try{const j=JSON.parse(r.result);if(!Array.isArray(j.courses)||!Array.isArray(j.sessions)||!j.profile)throw 0;pendingImport=j;modal(`<h3>جایگزینی داده‌ها؟</h3><p>با ورود این فایل، همهٔ داده‌های فعلی شما در این ماژول جایگزین می‌شود. اگر مطمئن نیستید، ابتدا «خروجی JSON» بگیرید.</p><div class="row"><button class="btn bad" data-a="importok">جایگزین کن</button><button class="btn ghost" data-a="close">انصراف</button></div>`)}catch(x){toast('فایل JSON معتبر نیست')}inp.value=''};r.readAsText(f)});
root.addEventListener('change',e=>{const k=e.target.dataset&&e.target.dataset.pn;if(!k)return;const L=PLN(),m=k=='manualMin'?[30,960]:[1,10];L[k]=Math.max(m[0],Math.min(m[1],Math.round(+e.target.value)||m[0]));save();generatePlan();render()});
booted=true;render();

  redraw = render;
  const bu = e => { if (stat !== 'saved') { e.preventDefault(); e.returnValue = ''; } };
  const vc = () => { if (document.hidden && stat !== 'saved') flush(); };
  addEventListener('beforeunload', bu); document.addEventListener('visibilitychange', vc);
  if (ctx.onLeave) ctx.onLeave(() => {
    removeEventListener('beforeunload', bu); document.removeEventListener('visibilitychange', vc);
    mo.disconnect(); clearInterval(tmr); clearTimeout(saveT);
    if (stat !== 'saved') flush();
  });
}
