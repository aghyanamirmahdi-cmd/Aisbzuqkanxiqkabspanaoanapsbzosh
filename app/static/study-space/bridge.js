// پل «نگاه زنده» StudySpace — هنگام سرو فایل HTML (با ?bridge=1) به‌صورت inline تزریق می‌شود و در iframe ایزوله (sandbox بدون allow-same-origin) اجرا می‌شود؛ هیچ دسترسی‌ای به سایت/نشست ندارد.
// پروتکل postMessage (پیام‌ها نامعتبر فرض می‌شوند و والد باید همه را اعتبارسنجی کند): فرزند→والد {ss:'ready'|'snap'|'result'|'toobig'}، والد→فرزند {ss:'watch',on:bool}.
// تا وقتی صفحه‌ی اتاق نگوید «کسی تماشا می‌کند» هیچ‌چیز نمی‌فرستد. عکس لحظه‌ای = نسخه‌ی کلون‌شده‌ی DOM (بدون اسکریپت) با وضعیت فرم‌ها.
(function(){
  if(window.__ssBridge)return;window.__ssBridge=1;
  var on=false,timer=0,last=0,lastH='',MAX=700000,warned=false;
  function post(m){try{parent.postMessage(m,'*')}catch(e){}}
  function hash(s){var h=5381,i=s.length;while(i){h=(h*33)^s.charCodeAt(--i)}return (h>>>0).toString(36)}
  function each(list,fn){for(var i=0;i<list.length;i++)fn(list[i],i)}
  function build(){
    var de=document.documentElement,c=de.cloneNode(true);
    var sf=de.querySelectorAll('input,textarea,select'),df=c.querySelectorAll('input,textarea,select');
    each(sf,function(a,i){
      var b=df[i];if(!b)return;var t=(a.type||'').toLowerCase();
      if(a.tagName==='INPUT'){
        if(t==='checkbox'||t==='radio'){if(a.checked)b.setAttribute('checked','');else b.removeAttribute('checked')}
        else if(t==='password'||t==='file'){b.removeAttribute('value')}
        else b.setAttribute('value',a.value);
      }else if(a.tagName==='TEXTAREA'){b.textContent=a.value}
      else if(a.tagName==='SELECT'){each(a.options,function(o,j){var q=b.options[j];if(!q)return;if(o.selected)q.setAttribute('selected','');else q.removeAttribute('selected')})}
    });
    var sc=de.querySelectorAll('canvas'),dc=c.querySelectorAll('canvas');
    each(sc,function(a,i){
      try{var u=a.toDataURL('image/png');if(u.length<250000){var im=document.createElement('img');im.src=u;im.setAttribute('style',(dc[i].getAttribute('style')||'')+';width:'+a.clientWidth+'px;height:'+a.clientHeight+'px');im.className=dc[i].className;dc[i].parentNode.replaceChild(im,dc[i])}}catch(e){}
    });
    var ss=de.querySelectorAll('style'),ds=c.querySelectorAll('style');
    each(ss,function(a,i){try{if(!(a.textContent||'').trim()&&a.sheet&&ds[i]){var t='';each(a.sheet.cssRules,function(r){t+=r.cssText});ds[i].textContent=t}}catch(e){}});
    each(c.querySelectorAll('script,noscript,base,meta[http-equiv],#__ssbn'),function(n){n.parentNode&&n.parentNode.removeChild(n)});
    return '<!DOCTYPE html>'+c.outerHTML;
  }
  function send(){
    timer=0;if(!on)return;
    var html;try{html=build()}catch(e){return}
    if(html.length>MAX){if(!warned){warned=true;post({ss:'toobig'})}return}
    var de=document.documentElement,b=document.body;
    var vw=window.innerWidth||de.clientWidth||390,vh=window.innerHeight||de.clientHeight||700,sy=Math.round(window.pageYOffset||de.scrollTop||0);
    var dh=Math.max(de.scrollHeight||0,b?b.scrollHeight:0,vh);
    var h=hash(html+'|'+sy+'|'+vw+'|'+dh);
    if(h===lastH)return;lastH=h;last=Date.now();
    post({ss:'snap',h:h,html:html,vw:vw,vh:vh,sy:sy,dh:dh});
  }
  function schedule(){if(!on||timer)return;timer=setTimeout(send,Math.max(300,1000-(Date.now()-last)))}
  try{new MutationObserver(schedule).observe(document,{subtree:true,childList:true,attributes:true,characterData:true})}catch(e){}
  ['input','change','click','keyup','scroll','resize','focusin'].forEach(function(t){window.addEventListener(t,schedule,true)});
  // V06a: گزارش نتیجه‌ی تست. فایل تست یکی از این دو را صدا می‌زند: window.rrReport(correct,total[,seconds]) یا window.postMessage({f1:'result',correct,total,seconds},'*').
  // seconds نداد ⇒ از لحظه‌ی بارگذاری صفحه حساب می‌شود. هر نتیجه فقط یک‌بار به‌ازای (correct,total) در ۳ ثانیه؛ اعتبارسنجی نهایی در والد و سرور است.
  var t0=Date.now(),lastRes='',lastResT=0;
  function report(c,t,s){
    c=Math.round(+c);t=Math.round(+t);s=(s===undefined||s===null)?Math.round((Date.now()-t0)/1000):Math.round(+s);
    if(!isFinite(c)||!isFinite(t)||!isFinite(s)||t<1||c<0||c>t||s<0)return false;
    var k=c+'/'+t,n=Date.now();if(k===lastRes&&n-lastResT<3000)return false;lastRes=k;lastResT=n;
    post({ss:'result',correct:c,total:t,seconds:Math.min(s,172800)});return true;
  }
  window.ssReport=report;window.rrReport=report;   // rrReport: سازگاری با فایل‌های تست قدیمی
  window.addEventListener('message',function(e){var d=e.data;if(e.source!==window||!d||d.f1!=='result')return;report(d.correct,d.total,d.seconds)});
  setInterval(schedule,3000);                                                   // canvas/CSSOM تغییر می‌کنند بی‌آنکه رویدادی بیاید
  window.addEventListener('message',function(e){
    if(e.source!==parent)return;var d=e.data;if(!d||d.ss!=='watch')return;
    on=!!d.on;if(on){lastH='';if(timer){clearTimeout(timer);timer=0}schedule()}
  });
  // D7: بنر ثابتِ هشدار (فقط overlay؛ چیدمانِ فایل را تغییر نمی‌دهد و در عکس لحظه‌ای نمی‌آید). اگر خودِ فایل آن را پاک کند، هر ۲ ثانیه برمی‌گردد.
  function banner(){
    try{
      if(document.getElementById('__ssbn'))return;
      var b=document.createElement('div');b.id='__ssbn';b.textContent='فایل تعاملیِ کاربر — رمز یا اطلاعات شخصی وارد نکنید';
      b.setAttribute('style','position:fixed!important;top:0!important;left:0!important;right:0!important;z-index:2147483647!important;pointer-events:none!important;margin:0!important;padding:3px 8px!important;background:rgba(255,243,205,.96)!important;color:#664d03!important;font:600 11px/1.5 system-ui,sans-serif!important;text-align:center!important;direction:rtl!important;border-bottom:1px solid #e0c36a!important;display:block!important;opacity:1!important;visibility:visible!important');
      (document.body||document.documentElement).appendChild(b);
    }catch(e){}
  }
  if(document.body)banner();else document.addEventListener('DOMContentLoaded',banner);
  setInterval(banner,2000);
  post({ss:'ready'});
})();
