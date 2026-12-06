import { h, api, toast, guard, field, empty, badge, fmt } from '/static/common.js?v=20261206-4';

const API='/api/m/marketplace';
const money=(n,c='IRR')=>{try{const d=new Intl.NumberFormat('en',{style:'currency',currency:c}).resolvedOptions().maximumFractionDigits;return new Intl.NumberFormat('fa-IR',{style:'currency',currency:c,maximumFractionDigits:d}).format((Number(n)||0)/(10**d));}catch(_){return new Intl.NumberFormat('fa-IR').format(Number(n)||0)+' '+c+' (واحد خرد)';}};
const card=(title,body,...actions)=>h('article',{class:'card mp-card'},h('h3',{},title),body,...actions);

export function mount(root,{user}={}){
  let tab='products',q='',products=[],stores=[],cart=null,status=null;
  const content=h('div',{class:'mp-stack'}),nav=h('div',{class:'mp-tabs','role':'tablist'});
  const tabs=[['products','محصولات'],['stores','فروشگاه‌ها'],['cart','سبد خرید'],['orders','سفارش‌های من'],['vendor','پنل فروشنده']];
  if(user?.role==='owner')tabs.push(['admin','مدیریت بازار']);
  const search=h('input',{type:'search',placeholder:'جست‌وجوی فروشگاه یا محصول…',class:'mp-search'});
  const refresh=async()=>{
    status=await api('GET',API+'/status');
    if(tab==='products')products=await api('GET',API+'/products?q='+encodeURIComponent(q));
    if(tab==='stores')stores=await api('GET',API+'/stores?q='+encodeURIComponent(q));
    if(tab==='cart')cart=await api('GET',API+'/cart');
    if(tab==='orders')products=await api('GET',API+'/orders/mine');
    draw();
  };
  function switchTab(t){tab=t;search.hidden=!['products','stores'].includes(t);refresh().catch(e=>toast(e.message,true));}
  function drawProducts(){
    if(!products.length)return empty('box','محصولی پیدا نشد','بعداً دوباره جست‌وجو کنید.');
    return h('div',{class:'mp-grid'},products.map(p=>card(p.name,
      h('div',{class:'mp-product-image'},p.image?h('img',{src:API+'/media/'+p.image.split('/').pop(),alt:p.name,loading:'lazy'}):'🛍️'),
      h('p',{class:'mut'},p.store_name+' · '+p.short_description),
      h('strong',{},money(p.final_price_minor,p.currency)),
      h('button',{class:'btn sm',type:'button',onclick:guard(async()=>{await api('POST',API+'/cart/items',{product_id:p.id,quantity:1});toast('به سبد خرید اضافه شد');})},'افزودن به سبد'))));
  }
  function drawStores(){
    if(!stores.length)return empty('box','فروشگاهی پیدا نشد');
    return h('div',{class:'mp-grid'},stores.map(s=>card(s.name,h('p',{class:'mut'},s.short_description),h('p',{},[s.city,s.country].filter(Boolean).join('، ')),badge(s.verification_status==='verified'?'تأییدشده':'فروشگاه فعال'),h('a',{class:'btn sec sm',href:'#m:marketplace',onclick:guard(async e=>{e.preventDefault();const d=await api('GET',API+'/stores/'+encodeURIComponent(s.slug));products=d.products;tab='store-products';draw();})},'مشاهده فروشگاه'))));
  }
  function drawCart(){
    if(!cart?.items?.length)return empty('box','سبد خرید خالی است','محصولی از بازار انتخاب کنید.');
    return h('div',{class:'stack'},...cart.items.map(i=>h('div',{class:'card mp-cart-row'},h('div',{class:'grow'},h('b',{},i.product.name),h('p',{class:'mut'},i.product.store_name+' · '+money(i.line_total_minor,i.product.currency))),h('span',{},'× '+i.quantity),h('button',{class:'btn ghost sm',type:'button',onclick:guard(async()=>{await api('DELETE',API+'/cart/items/'+i.id);await refresh();})},'حذف'))),
      h('div',{class:'card'},h('div',{class:'row'},h('b',{},'جمع سبد'),h('span',{class:'grow'}),h('strong',{},money(cart.subtotal_minor,cart.currency))),
        h('button',{class:'btn sec',type:'button',onclick:guard(async()=>{const p=await api('GET',API+'/checkout/preview');toast('مجموع محاسبه‌شده: '+money(p.total_minor,p.currency));})},'محاسبه نهایی'),
        h('button',{class:'btn',type:'button',onclick:guard(async()=>{try{await api('POST',API+'/checkout',{});}catch(e){toast(e.message,true);}})},'ادامه به پرداخت')));
  }
  function drawOrders(){
    if(!products.length)return empty('box','هنوز سفارشی ندارید');
    return h('div',{class:'mp-grid'},products.map(o=>card(o.order_number,h('p',{class:'mut'},'وضعیت: '+o.status+' · پرداخت: '+o.payment_status),h('strong',{},money(o.total_minor,o.currency)),h('button',{class:'btn sec sm',type:'button',onclick:guard(async()=>{const d=await api('GET',API+'/orders/'+o.id);const details=d.items.map(i=>`${i.name} × ${i.quantity} — ${money(i.line_total_minor,d.currency)}`).join('؛ ');toast(details||'جزئیات سفارش');})},'جزئیات'))));
  }
  function drawVendor(){
    return api('GET',API+'/vendor/me').then(async v=>{
      const box=h('div',{class:'stack'},card('وضعیت فروشندگی',h('p',{},v.status==='active'?'مجوز فروشندگی فعال است':v.status==='applied'?'درخواست شما در انتظار بررسی است':'هنوز درخواست فروشندگی ثبت نکرده‌اید')));
      if(v.status==='not_applied'||v.status==='revoked')box.append(h('button',{class:'btn',type:'button',onclick:guard(async()=>{await api('POST',API+'/vendor/apply',{note:''});toast('درخواست ثبت شد');await refresh();})},'درخواست دسترسی فروشندگی'));
      if(v.status==='active'){
        const name=h('input',{placeholder:'نام فروشگاه'}),desc=h('textarea',{placeholder:'توضیح کوتاه فروشگاه',rows:3});
        box.append(h('form',{class:'card stack',onsubmit:guard(async e=>{e.preventDefault();await api('POST',API+'/stores',{name:name.value,short_description:desc.value,description:desc.value});toast('فروشگاه برای بررسی ارسال شد');await refresh();})},h('h3',{},'ایجاد فروشگاه'),field('نام فروشگاه',name),field('توضیحات',desc),h('button',{class:'btn',type:'submit'},'ثبت فروشگاه')));
        const mine=await api('GET',API+'/stores/mine');
        for(const st of mine){
          const parts=[h('p',{class:'mut'},'وضعیت: '+st.status+' · '+st.slug)];
          if(v.permissions.can_publish_products && st.status==='approved'){
            const pn=h('input',{placeholder:'نام محصول'}),price=h('input',{type:'number',min:'0',placeholder:'قیمت به واحد خرد'}),stock=h('input',{type:'number',min:'0',placeholder:'موجودی'}),descP=h('textarea',{placeholder:'توضیح کوتاه محصول',rows:2}),img=h('input',{type:'file',accept:'image/jpeg,image/png,image/webp'});
            parts.push(h('form',{class:'mp-product-form',onsubmit:guard(async e=>{e.preventDefault();let image='';if(img.files[0]){const fd=new FormData();fd.append('file',img.files[0]);const up=await api('POST',API+'/stores/'+st.id+'/images',fd,true);image=up.file_key;}await api('POST',API+'/stores/'+st.id+'/products',{name:pn.value,price_minor:Number(price.value),discount_minor:0,stock_qty:Number(stock.value||0),product_type:'physical',currency:'IRR',short_description:descP.value,description:descP.value,main_image_key:image});toast('محصول برای بررسی ارسال شد');await refresh();})},h('h4',{},'افزودن محصول'),field('نام',pn),field('قیمت (واحد خرد)',price),field('موجودی',stock),field('توضیحات',descP),field('تصویر',img),h('button',{class:'btn sm',type:'submit'},'ثبت محصول')));
            const mineProducts=await api('GET',API+'/stores/'+st.id+'/products/mine');
            parts.push(...mineProducts.map(p=>h('p',{class:'mut'},p.main_image_key?h('img',{src:API+'/media/'+p.main_image_key.split('/').pop(),alt:p.name,loading:'lazy',style:'width:40px;height:40px;object-fit:cover;border-radius:6px;vertical-align:middle;margin-inline-end:8px'}):'',p.name+' · '+p.status+' · '+money(p.price_minor-p.discount_minor,'IRR'))));
          }
          box.append(card(st.name,h('div',{class:'stack'},...parts)));
        }
        if(v.permissions.can_manage_orders){
          const orders=await api('GET',API+'/vendor/orders');
          box.append(card('سفارش‌های فروشنده',orders.length?orders.map(o=>h('p',{},o.order_number+' · '+o.status+' · '+money(o.total_minor,o.currency))):h('p',{class:'mut'},'سفارشی وجود ندارد')));
        }
        if(v.permissions.can_view_finances){
          const fin=await api('GET',API+'/vendor/finance');
          box.append(card('خلاصه مالی',Object.entries(fin.summary).map(([c,x])=>h('div',{class:'mp-finance'},h('b',{},c),h('p',{},'فروش: '+money(x.sales_minor,c)),h('p',{},'درآمد فروشنده: '+money(x.vendor_earnings_minor,c)),h('p',{},'رزرو: '+money(x.reserved_minor,c)),h('p',{},'تسویه‌شده: '+money(x.paid_minor,c)),h('strong',{},'قابل برداشت: '+money(x.available_minor,c))))));
        }
        if(v.permissions.can_request_payout){
          const holder=h('input',{placeholder:'نام صاحب حساب'}),bank=h('input',{placeholder:'نام بانک'}),account=h('input',{placeholder:'شماره حساب / IBAN',dir:'ltr'});
          box.append(h('form',{class:'card stack',onsubmit:guard(async e=>{e.preventDefault();await api('PUT',API+'/vendor/payout-profile',{holder_name:holder.value,bank_name:bank.value,account_details:account.value,payout_method:'bank_transfer'});toast('اطلاعات تسویه رمزنگاری و برای بررسی ارسال شد');})},h('h3',{},'اطلاعات تسویه'),field('صاحب حساب',holder),field('بانک',bank),field('شماره حساب',account),h('p',{class:'mut'},'تا زمان تأیید مالک، درخواست تسویه ممکن نیست.'),h('button',{class:'btn sec',type:'submit'},'ذخیره امن اطلاعات')));
          const amount=h('input',{type:'number',min:'1',placeholder:'مبلغ به واحد خرد'});
          box.append(h('form',{class:'card stack',onsubmit:guard(async e=>{e.preventDefault();await api('POST',API+'/vendor/payouts',{amount_minor:Number(amount.value),currency:'IRR'});toast('درخواست تسویه ثبت شد');await refresh();})},h('h3',{},'درخواست تسویه'),field('مبلغ (واحد خرد)',amount),h('button',{class:'btn',type:'submit'},'درخواست پرداخت')));
        }
      }
      content.replaceChildren(box);
    }).catch(e=>content.replaceChildren(h('div',{class:'card'},e.message)));
  }
  async function drawAdmin(){
    const [overview,stores,vendors,products,payouts]=await Promise.all([api('GET',API+'/admin/overview'),api('GET',API+'/admin/stores'),api('GET',API+'/admin/vendors'),api('GET',API+'/admin/products'),api('GET',API+'/admin/payouts')]);
    const pending=stores.filter(s=>s.status==='pending_review'),pendingProducts=products.filter(p=>p.status==='pending_review');
    const uid=h('input',{type:'number',min:'1',placeholder:'شناسه کاربر'});
    const grant=h('form',{class:'card stack',onsubmit:guard(async e=>{e.preventDefault();await api('PUT',API+'/admin/vendors/'+uid.value,{can_create_store:true,can_publish_products:true,can_manage_orders:true,can_view_finances:true,can_request_payout:true,max_stores:2,product_publish_limit:100});toast('مجوز فروشندگی اعطا شد');await refresh();})},h('h3',{},'اعطای مجوز فروشندگی'),field('شناسه کاربر',uid),h('button',{class:'btn',type:'submit'},'اعطای همه مجوزهای پایه'));
    content.replaceChildren(h('div',{class:'mp-grid'},...Object.entries(overview).filter(([k,v])=>typeof v==='number').map(([k,v])=>card(k,String(v)))),grant,
      card('فروشندگان',vendors.length?vendors.map(v=>h('p',{},v.name+' · '+v.status+' · '+v.email)):h('p',{class:'mut'},'فروشنده‌ای ثبت نشده')),
      h('h3',{},'فروشگاه‌های در انتظار بررسی'),pending.length?h('div',{class:'mp-grid'},pending.map(st=>card(st.name,h('p',{class:'mut'},'فروشنده: '+st.vendor_id),h('div',{class:'row'},h('button',{class:'btn sm',type:'button',onclick:guard(async()=>{await api('POST',API+'/admin/stores/'+st.id+'/review',{approve:true,reason:''});toast('فروشگاه تأیید شد');await refresh();})},'تأیید'),h('button',{class:'btn sec sm',type:'button',onclick:guard(async()=>{await api('POST',API+'/admin/stores/'+st.id+'/review',{approve:false,reason:'نیازمند اصلاح'});await refresh();})},'رد'))))):empty('box','فروشگاه معوقی وجود ندارد'),
      h('h3',{},'محصولات در انتظار بررسی'),pendingProducts.length?h('div',{class:'mp-grid'},pendingProducts.map(p=>card(p.name,h('p',{class:'mut'},p.store_name+' · '+money(p.final_price_minor,p.currency)),h('div',{class:'row'},h('button',{class:'btn sm',type:'button',onclick:guard(async()=>{await api('POST',API+'/admin/products/'+p.id+'/review',{approve:true,reason:''});await refresh();})},'تأیید'),h('button',{class:'btn sec sm',type:'button',onclick:guard(async()=>{await api('POST',API+'/admin/products/'+p.id+'/review',{approve:false,reason:'نیازمند اصلاح'});await refresh();})},'رد'))))):empty('box','محصول معوقی وجود ندارد'),
      card('درخواست‌های تسویه',payouts.length?payouts.map(p=>h('div',{class:'mp-payout'},h('p',{},`#${p.id} · فروشنده ${p.vendor_id} · ${money(p.amount_minor,p.currency)} · ${p.status}`),h('div',{class:'row'},...['approve','processing','paid','failed','reject'].map(action=>h('button',{class:'btn sec sm',type:'button',onclick:guard(async()=>{const ref=action==='paid'?prompt('شناسه انتقال بانکی:'):'';if(action==='paid'&&!ref)return;await api('POST',API+'/admin/payouts/'+p.id+'/decision',{action,transfer_reference:ref||'',reason:''});await refresh();})},action))))):h('p',{class:'mut'},'درخواست تسویه‌ای وجود ندارد')));
  }
  function draw(){
    nav.replaceChildren(...tabs.map(([k,label])=>h('button',{class:'mp-tab'+(tab===k?' active':''),type:'button','aria-pressed':tab===k,onclick:()=>switchTab(k)},label)));
    if(tab==='products')content.replaceChildren(drawProducts());
    else if(tab==='stores')content.replaceChildren(drawStores());
    else if(tab==='cart')content.replaceChildren(drawCart());
    else if(tab==='orders')content.replaceChildren(drawOrders());
    else if(tab==='vendor')drawVendor();
    else if(tab==='admin')drawAdmin().catch(e=>content.replaceChildren(h('div',{class:'card'},e.message)));
    else if(tab==='store-products')content.replaceChildren(drawProducts(),h('button',{class:'btn sec',type:'button',onclick:()=>switchTab('stores')},'بازگشت به فروشگاه‌ها'));
  }
  search.addEventListener('input',()=>{q=search.value;clearTimeout(window.__mpSearchTimer);window.__mpSearchTimer=setTimeout(()=>refresh().catch(e=>toast(e.message,true)),300);});
  root.replaceChildren(h('section',{class:'mp-page'},h('div',{class:'mp-heading'},h('div',{},h('h2',{},'فروشگاه‌ها'),h('p',{class:'mut'},'بازار خرید و فروش در پلتفرم')),badge(status?.checkout_enabled?'پرداخت فعال':'پرداخت غیرفعال','warn')),nav,search,content));
  refresh().catch(e=>content.replaceChildren(h('div',{class:'card'},e.message)));
}
