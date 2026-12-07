import json, os, secrets
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Request, Query, UploadFile, File
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, func, or_, case
from sqlalchemy.orm import Session
from app.core.db import get_db, utcnow
from app.core.deps import current_user, require_owner
from app.core.audit import audit
from app.core.security import rate_limit
from app.notifications.models import Notification
from app.modules.access import require_module
from app.users.models import OWNER, User
from .models import (VendorProfile, Store, StoreCategory, Product, ProductCategory, CartItem, ProductImage,
                     VendorOrder, OrderItem, LedgerEntry, MarketplaceUpload,
                     CommissionRule, PayoutProfile, PayoutRequest, Refund, ShippingRecord)
from .payments import payment_status
from .pricing import (effective_discount, effective_discount_sql, final_price_sql, on_sale_sql, price_fields,
                      rating_fields, to_naive_utc, validate_sale, vendor_sale_fields)
from .permissions import require_vendor, store_for_vendor
from .service import (slugify, vendor_profile, public_store, public_product, get_cart,
                      cart_view, vendor_balance, ledger_post, request_payout)

router=APIRouter(prefix="/api/m/marketplace",tags=["marketplace"])
mod=Depends(require_module("marketplace"))

class ApplyIn(BaseModel):
    note: str = Field("",max_length=1000)

class StoreIn(BaseModel):
    name: str=Field(min_length=2,max_length=160)
    short_description: str=Field("",max_length=500)
    description: str=Field("",max_length=10000)
    category_id: int|None=None
    contact_email: str=Field("",max_length=255)
    contact_phone: str=Field("",max_length=40)
    country: str=Field("",max_length=80)
    city: str=Field("",max_length=100)
    address: str=Field("",max_length=500)
    logo_key: str=Field("",max_length=500)
    cover_key: str=Field("",max_length=500)

class ProductIn(BaseModel):
    name: str=Field(min_length=2,max_length=180)
    short_description: str=Field("",max_length=500)
    description: str=Field("",max_length=10000)
    category_id: int|None=None
    price_minor: int=Field(ge=0,le=2_000_000_000)
    discount_minor: int=Field(default=0,ge=0,le=2_000_000_000)
    currency: str=Field("IRR",min_length=3,max_length=8)
    stock_qty: int=Field(default=0,ge=0,le=2_000_000_000)
    sku: str=Field("",max_length=80)
    product_type: str=Field("physical",pattern="^(physical|digital|service)$")
    main_image_key: str=Field("",max_length=500)
    image_keys: list[str]=Field(default_factory=list,max_length=6)
    delivery_info: str=Field("",max_length=5000)
    # تخفیف زمان‌دار (اختیاری). تاریخ‌ها ISO-8601 هستند؛ مقدار بدون منطقهٔ زمانی UTC فرض می‌شود.
    sale_discount_minor: int=Field(default=0,ge=0,le=2_000_000_000)
    sale_starts_at: datetime|None=None
    sale_ends_at: datetime|None=None
    @field_validator("currency")
    @classmethod
    def currency_upper(cls,v): return v.upper()
    @field_validator("sale_starts_at","sale_ends_at")
    @classmethod
    def sale_dates_utc(cls,v): return to_naive_utc(v)
    @model_validator(mode="after")
    def sale_consistent(self):
        if self.sale_discount_minor<=0:
            self.sale_discount_minor=0;self.sale_starts_at=None;self.sale_ends_at=None;return self
        err=validate_sale(self.price_minor,self.sale_discount_minor,self.sale_starts_at,self.sale_ends_at,utcnow(),require_future_end=False)
        if err:raise ValueError(err)
        return self
    @field_validator("discount_minor")
    @classmethod
    def discount_valid(cls,v,info):
        price=info.data.get("price_minor")
        if price is not None and v>price: raise ValueError("تخفیف نمی‌تواند از قیمت بیشتر باشد")
        return v

class CartAdd(BaseModel):
    product_id:int=Field(gt=0)
    quantity:int=Field(default=1,ge=1,le=1000)
class CartQuantity(BaseModel):
    quantity:int=Field(ge=1,le=1000)
class RefundRequestIn(BaseModel):
    amount_minor:int|None=Field(default=None,gt=0)
    reason:str=Field(min_length=3,max_length=1000)

class RefundDecisionIn(BaseModel):
    action:str=Field(pattern="^(reject|manual_refunded)$")
    transfer_reference:str=Field("",max_length=180)
    reason:str=Field("",max_length=500)

class ShippingIn(BaseModel):
    carrier:str=Field("",max_length=100)
    tracking_code:str=Field("",max_length=180)
    status:str=Field(pattern="^(shipped|delivered)$")

class PayoutProfileIn(BaseModel):
    holder_name:str=Field(min_length=2,max_length=160)
    bank_name:str=Field(min_length=2,max_length=120)
    account_details:str=Field(min_length=5,max_length=1000)
    payout_method:str=Field("bank_transfer",pattern="^(bank_transfer|other)$")

class PayoutIn(BaseModel):
    amount_minor:int=Field(gt=0)
    currency:str=Field("IRR",min_length=3,max_length=8)
class VendorGrant(BaseModel):
    can_create_store:bool=True
    can_publish_products:bool=False
    can_manage_orders:bool=False
    can_view_finances:bool=False
    can_request_payout:bool=False
    max_stores:int=Field(1,ge=1,le=100)
    product_publish_limit:int=Field(0,ge=0,le=100000)
    auto_publish:bool=False
class ReviewDecision(BaseModel):
    approve:bool
    reason:str=Field("",max_length=500)
class CommissionIn(BaseModel):
    scope:str=Field(pattern="^(global|category|store)$")
    scope_id:int|None=None
    rate_bps:int=Field(ge=0,le=10000)
    fixed_fee_minor:int=Field(default=0,ge=0)
    currency:str=Field("IRR",min_length=3,max_length=8)
    effective_at:datetime|None=None
class PayoutVerificationIn(BaseModel):
    verification_reference:str=Field(min_length=4,max_length=180)
    verification_method:str=Field(min_length=3,max_length=80)

class PayoutDecision(BaseModel):
    action:str=Field(pattern="^(approve|reject|processing|paid|failed)$")
    reason:str=Field("",max_length=500)
    transfer_reference:str=Field("",max_length=180)
    internal_note:str=Field("",max_length=1000)


def notify(db,uid,title,body): db.add(Notification(user_id=uid,title=title,body=body))
def notify_owner(db,title,body):
    owner=db.scalar(select(User).where(User.role==OWNER).order_by(User.id).limit(1))
    if owner: notify(db,owner.id,title,body)
def optional_user(request:Request,db:Session):
    try:return current_user(request,db)
    except HTTPException:return None

def check_image_key(db:Session,store:Store,key:str):
    """A product image must be one that this very store uploaded (blocks reusing another vendor's file)."""
    if not key:return
    if not key.startswith("marketplace/products/") or ".." in key:raise HTTPException(422,"کلید تصویر نامعتبر است")
    owned=db.scalar(select(MarketplaceUpload.id).where(MarketplaceUpload.file_key==key,MarketplaceUpload.store_id==store.id))
    if not owned:raise HTTPException(422,"تصویر باید از طریق آپلود همین فروشگاه ثبت شده باشد")

def limit_action(user,action,limit,window): rate_limit(f"marketplace:{action}:user:{user.id}",limit,window)
def require_owner_module(user:User=Depends(require_owner), db:Session=Depends(get_db)):
    # Owner is implicitly allowed by module access if module is active; require_module handles this on regular endpoints.
    return user

@router.post("/vendor/apply",status_code=201)
def apply_vendor(body:ApplyIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    limit_action(user,"vendor-apply",5,3600)
    p=vendor_profile(db,user.id)
    if p:
        if p.status in ("applied","active"): raise HTTPException(409,"درخواست فروشندگی قبلاً ثبت شده است")
        p.status="applied";p.application_note=body.note
    else:
        p=VendorProfile(user_id=user.id,status="applied",application_note=body.note); db.add(p)
    notify_owner(db,"درخواست فروشندگی جدید",f"درخواست کاربر {user.id} ثبت شد")
    db.commit(); return {"status":p.status}

@router.get("/vendor/me")
def vendor_me(user:User=Depends(current_user),db:Session=Depends(get_db)):
    p=vendor_profile(db,user.id)
    if not p:return {"status":"not_applied"}
    return {"status":p.status,"application_note":p.application_note,"permissions":{k:getattr(p,k) for k in ("can_create_store","can_publish_products","can_manage_orders","can_view_finances","can_request_payout")},"max_stores":p.max_stores,"auto_publish":p.auto_publish,"product_publish_limit":p.product_publish_limit}

@router.post("/stores",status_code=201)
def create_store(body:StoreIn,user:User=Depends(require_vendor("can_create_store")),db:Session=Depends(get_db),_=mod):
    limit_action(user,"store-create",10,3600)
    if body.category_id and not db.scalar(select(StoreCategory.id).where(StoreCategory.id==body.category_id)):raise HTTPException(422,"دسته‌بندی فروشگاه نامعتبر است")
    p=db.scalar(select(VendorProfile).where(VendorProfile.user_id==user.id).with_for_update())
    count=db.scalar(select(func.count(Store.id)).where(Store.vendor_id==user.id,Store.status!="closed")) or 0
    if user.role!=OWNER and count>=p.max_stores: raise HTTPException(409,"به سقف تعداد فروشگاه مجاز رسیده‌اید")
    slug=slugify(body.name)
    if db.scalar(select(Store.id).where(Store.slug==slug)): slug+= "-"+secrets.token_hex(3)
    data=body.model_dump(); data["slug"]=slug; data["logo_key"]=""; data["cover_key"]=""  # لوگو/کاور بعد از ساخت فروشگاه و آپلود قابل ثبت است
    row=Store(vendor_id=user.id,status="pending_review",is_public=False,**data); db.add(row)
    notify_owner(db,"فروشگاه جدید در انتظار بررسی",f"فروشگاه {row.name} توسط کاربر {user.id} ثبت شد")
    audit(db,user,"marketplace.store.create",slug,request=None); db.commit(); db.refresh(row)
    return {"id":row.id,"slug":row.slug,"status":row.status}

@router.get("/stores/mine")
def my_stores(user:User=Depends(require_vendor()),db:Session=Depends(get_db),_ = mod):
    rows=db.scalars(select(Store).where(Store.vendor_id==user.id).order_by(Store.created_at.desc())).all()
    return [{**public_store(s),"status":s.status,"is_public":s.is_public,"rejection_reason":s.rejection_reason} for s in rows]

@router.patch("/stores/{store_id}")
def update_store(store_id:int,body:StoreIn,user:User=Depends(require_vendor("can_create_store")),db:Session=Depends(get_db),_=mod):
    s=store_for_vendor(db,store_id,user)
    if body.category_id and not db.scalar(select(StoreCategory.id).where(StoreCategory.id==body.category_id)):raise HTTPException(422,"دسته‌بندی فروشگاه نامعتبر است")
    if s.status=="suspended": raise HTTPException(409,"فروشگاه تعلیق شده است")
    if s.status=="closed": raise HTTPException(409,"فروشگاه بسته شده است")
    check_image_key(db,s,body.logo_key);check_image_key(db,s,body.cover_key)
    vp=vendor_profile(db,user.id)
    for k,v in body.model_dump().items(): setattr(s,k,v)
    if not (vp and vp.auto_publish and s.status=="approved"):
        s.status="pending_review";s.is_public=False
    db.commit();return {"id":s.id,"status":s.status}

@router.post("/stores/{store_id}/submit")
def submit_store(store_id:int,user:User=Depends(require_vendor("can_create_store")),db:Session=Depends(get_db),_=mod):
    s=store_for_vendor(db,store_id,user)
    if s.status in ("suspended","closed"):raise HTTPException(409,"این فروشگاه قابل ارسال برای بررسی نیست؛ با مالک پلتفرم تماس بگیرید")
    s.status="pending_review";s.is_public=False;db.commit();return {"status":s.status}

@router.post("/stores/{store_id}/close")
def close_store(store_id:int,user:User=Depends(require_vendor("can_create_store")),db:Session=Depends(get_db),_=mod):
    s=store_for_vendor(db,store_id,user);s.status="closed";s.is_public=False;db.commit();return {"status":s.status}

@router.post("/products/{product_id}/archive")
def archive_product(product_id:int,user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    p=db.get(Product,product_id)
    if not p:raise HTTPException(404,"محصول یافت نشد")
    store_for_vendor(db,p.store_id,user);p.status="archived";db.commit();return {"status":p.status}

@router.post("/stores/{store_id}/images",status_code=201)
async def upload_product_image(store_id:int,file:UploadFile=File(...),user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    store_for_vendor(db,store_id,user)
    limit=max(1,min(10,int(os.environ.get("MARKETPLACE_MAX_IMAGE_MB","5"))))*1024*1024
    data=await file.read(limit+1)
    if len(data)>limit:raise HTTPException(413,"حجم تصویر بیش از حد مجاز است")
    signatures=(("image/jpeg",b"\xff\xd8\xff","jpg"),("image/png",b"\x89PNG\r\n\x1a\n","png"),("image/webp",b"RIFF","webp"))
    detected=None
    for mime,magic,ext in signatures:
        if data.startswith(magic) and (ext!="webp" or data[8:12]==b"WEBP"):
            detected=(mime,ext);break
    if not detected:raise HTTPException(415,"فقط تصویر JPEG، PNG یا WebP پذیرفته می‌شود")
    from app.files.storage import get_storage
    key=f"marketplace/products/{secrets.token_urlsafe(24)}.{detected[1]}"
    get_storage().put(key,data)
    db.add(MarketplaceUpload(store_id=store_id,vendor_id=user.id,file_key=key));db.commit()
    return {"file_key":key,"url":"/api/m/marketplace/media/"+key.split("/")[-1]}

@router.get("/media/{file_name}")
def product_media(file_name:str,request:Request,db:Session=Depends(get_db)):
    if "/" in file_name or ".." in file_name:raise HTTPException(404,"تصویر یافت نشد")
    key="marketplace/products/"+file_name
    found=db.scalar(select(Product.id).join(Store,Store.id==Product.store_id).where(Product.main_image_key==key,Product.status=="published",Store.status=="approved",Store.is_public.is_(True)))
    if not found:
        found=db.scalar(select(ProductImage.id).join(Product,Product.id==ProductImage.product_id).join(Store,Store.id==Product.store_id).where(ProductImage.file_key==key,Product.status=="published",Store.status=="approved",Store.is_public.is_(True)))
    if not found:
        found=db.scalar(select(Store.id).where(or_(Store.logo_key==key,Store.cover_key==key),Store.status=="approved",Store.is_public.is_(True)))
    private=False
    if not found:
        # Not public yet: only the uploading vendor or the platform owner may preview it.
        viewer=optional_user(request,db)
        upload=db.scalar(select(MarketplaceUpload).where(MarketplaceUpload.file_key==key)) if viewer else None
        if not upload or (viewer.id!=upload.vendor_id and viewer.role!=OWNER):raise HTTPException(404,"تصویر یافت نشد")
        private=True
    from app.files.storage import get_storage
    from fastapi.responses import Response
    try:data=get_storage().get(key)
    except FileNotFoundError:raise HTTPException(404,"تصویر یافت نشد")
    mime="image/jpeg" if key.endswith(".jpg") else "image/png" if key.endswith(".png") else "image/webp"
    return Response(data,media_type=mime,headers={"Cache-Control":"private, no-store" if private else "public, max-age=3600","X-Content-Type-Options":"nosniff"})

@router.get("/stores/{store_id}/products/mine")
def my_store_products(store_id:int,user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    store=store_for_vendor(db,store_id,user)
    rows=db.scalars(select(Product).where(Product.store_id==store.id).order_by(Product.created_at.desc())).all()
    now=utcnow()
    return [{"id":p.id,"name":p.name,"slug":p.slug,**price_fields(p,now),**vendor_sale_fields(p,now),**rating_fields(p),"stock_qty":p.stock_qty,"status":p.status,"product_type":p.product_type,"main_image_key":p.main_image_key,"short_description":p.short_description,"sku":p.sku,"is_featured":p.is_featured} for p in rows]

@router.get("/products/{product_id}/mine")
def my_product_detail(product_id:int,user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    p=db.get(Product,product_id)
    if not p:raise HTTPException(404,"محصول یافت نشد")
    store_for_vendor(db,p.store_id,user)
    imgs=db.scalars(select(ProductImage).where(ProductImage.product_id==p.id).order_by(ProductImage.sort_order,ProductImage.id)).all()
    return {"id":p.id,"store_id":p.store_id,"name":p.name,"short_description":p.short_description,"description":p.description,"category_id":p.category_id,"price_minor":p.price_minor,"discount_minor":p.discount_minor,**vendor_sale_fields(p,utcnow()),"currency":p.currency,"stock_qty":p.stock_qty,"sku":p.sku,"product_type":p.product_type,"status":p.status,"main_image_key":p.main_image_key,"image_keys":[i.file_key for i in imgs],"delivery_info":p.delivery_info or ""}

@router.post("/stores/{store_id}/products",status_code=201)
def create_product(store_id:int,body:ProductIn,user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    limit_action(user,"product-create",60,3600)
    if body.category_id and not db.scalar(select(ProductCategory.id).where(ProductCategory.id==body.category_id)):raise HTTPException(422,"دسته‌بندی محصول نامعتبر است")
    s=store_for_vendor(db,store_id,user)
    check_image_key(db,s,body.main_image_key)
    for k in body.image_keys:check_image_key(db,s,k)
    if s.status not in ("approved",): raise HTTPException(409,"ابتدا باید فروشگاه تأیید شود")
    if body.discount_minor>body.price_minor: raise HTTPException(422,"تخفیف نامعتبر است")
    sale_err=validate_sale(body.price_minor,body.sale_discount_minor,body.sale_starts_at,body.sale_ends_at,utcnow(),require_future_end=True)
    if sale_err:raise HTTPException(422,sale_err)
    vp=vendor_profile(db,user.id)
    product_count=db.scalar(select(func.count(Product.id)).join(Store,Store.id==Product.store_id).where(Store.vendor_id==user.id)) or 0
    if vp and vp.product_publish_limit and product_count>=vp.product_publish_limit:raise HTTPException(409,"به سقف تعداد محصولات مجاز رسیده‌اید")
    slug=slugify(body.name)
    if db.scalar(select(Product.id).where(Product.store_id==s.id,Product.slug==slug)):slug+="-"+secrets.token_hex(3)
    data=body.model_dump();gallery=data.pop("image_keys")
    trusted=bool(vp and vp.auto_publish)
    p=Product(store_id=s.id,slug=slug,status="published" if trusted else "pending_review",**data);db.add(p);db.flush()
    for i,k in enumerate(gallery):db.add(ProductImage(product_id=p.id,file_key=k,sort_order=i))
    if not trusted:notify_owner(db,"محصول جدید در انتظار بررسی",f"محصول {p.name} در فروشگاه {s.name}")
    db.commit();db.refresh(p)
    return {"id":p.id,"slug":p.slug,"status":p.status}

@router.patch("/products/{product_id}")
def update_product(product_id:int,body:ProductIn,user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    p=db.get(Product,product_id)
    if not p:raise HTTPException(404,"محصول یافت نشد")
    s=store_for_vendor(db,p.store_id,user)
    if s.status!="approved":raise HTTPException(409,"فروشگاه فعال نیست")
    if body.category_id and not db.scalar(select(ProductCategory.id).where(ProductCategory.id==body.category_id)):raise HTTPException(422,"دسته‌بندی محصول نامعتبر است")
    check_image_key(db,s,body.main_image_key)
    for k in body.image_keys:check_image_key(db,s,k)
    if p.status=="archived":raise HTTPException(409,"محصول بایگانی‌شده است؛ ابتدا آن را از بایگانی خارج کنید")
    data=body.model_dump();gallery=data.pop("image_keys")
    sale_keys=("sale_discount_minor","sale_starts_at","sale_ends_at")
    sale_before=tuple(getattr(p,k) for k in sale_keys)
    if not (set(sale_keys)&body.model_fields_set):
        for k in sale_keys:data.pop(k)  # کلاینت قدیمی که فیلد تخفیف زمان‌دار نفرستاده، تخفیف فعلی را پاک نمی‌کند
    elif tuple(data[k] for k in sale_keys)!=sale_before:
        sale_err=validate_sale(body.price_minor,body.sale_discount_minor,body.sale_starts_at,body.sale_ends_at,utcnow(),require_future_end=True)
        if sale_err:raise HTTPException(422,sale_err)
    old_gallery=[i.file_key for i in db.scalars(select(ProductImage).where(ProductImage.product_id==p.id).order_by(ProductImage.sort_order,ProductImage.id))]
    # فقط تغییر محتوا نیازمند بازبینی است؛ قیمت/تخفیف/موجودی/SKU/اطلاعات تحویل روی وضعیت اثر ندارد.
    content_changed=any(getattr(p,k)!=data[k] for k in ("name","short_description","description","category_id","product_type","main_image_key","currency")) or old_gallery!=gallery
    for k,v in data.items():setattr(p,k,v)
    vp=vendor_profile(db,user.id)
    if content_changed and (not (vp and vp.auto_publish) or p.status in ("rejected","suspended")):p.status="pending_review"
    if old_gallery!=gallery:
        for i in db.scalars(select(ProductImage).where(ProductImage.product_id==p.id)):db.delete(i)
        for n,k in enumerate(gallery):db.add(ProductImage(product_id=p.id,file_key=k,sort_order=n))
    if tuple(getattr(p,k) for k in sale_keys)!=sale_before:
        audit(db,user,"marketplace.product.sale",str(p.id),{"sale_discount_minor":p.sale_discount_minor,"starts":str(p.sale_starts_at),"ends":str(p.sale_ends_at)})
    db.commit();return {"id":p.id,"status":p.status}

@router.post("/products/{product_id}/unarchive")
def unarchive_product(product_id:int,user:User=Depends(require_vendor("can_publish_products")),db:Session=Depends(get_db),_=mod):
    p=db.get(Product,product_id)
    if not p:raise HTTPException(404,"محصول یافت نشد")
    s=store_for_vendor(db,p.store_id,user)
    if p.status!="archived":raise HTTPException(409,"محصول بایگانی‌شده نیست")
    if s.status!="approved":raise HTTPException(409,"فروشگاه فعال نیست")
    vp=vendor_profile(db,user.id)
    p.status="published" if (vp and vp.auto_publish) else "pending_review";db.commit();return {"status":p.status}

@router.get("/stores")
def list_stores(q:str="",category_id:int|None=None,page:int=1,page_size:int=20,db:Session=Depends(get_db),_=mod):
    page=max(1,page);page_size=min(max(1,page_size),50)
    stmt=select(Store).where(Store.status=="approved",Store.is_public.is_(True))
    if q:stmt=stmt.where(or_(Store.name.ilike(f"%{q[:80]}%"),Store.short_description.ilike(f"%{q[:80]}%")))
    if category_id:stmt=stmt.where(Store.category_id==category_id)
    rows=db.scalars(stmt.order_by(Store.is_featured.desc(),Store.name).offset((page-1)*page_size).limit(page_size)).all()
    return [public_store(s) for s in rows]

@router.get("/stores/{slug}")
def store_detail(slug:str,db:Session=Depends(get_db),_=mod):
    s=db.scalar(select(Store).where(Store.slug==slug,Store.status=="approved",Store.is_public.is_(True)))
    if not s:raise HTTPException(404,"فروشگاه یافت نشد")
    products=db.scalars(select(Product).where(Product.store_id==s.id,Product.status=="published").order_by(Product.created_at.desc())).all()
    return {**public_store(s),"products":[public_product(p,s) for p in products]}

@router.get("/products")
def list_products(q:str="",category_id:int|None=None,store_id:int|None=None,min_price:int|None=None,max_price:int|None=None,on_sale:bool=False,min_rating:float|None=Query(None,ge=1,le=5),sort:str="new",page:int=1,page_size:int=24,db:Session=Depends(get_db),_=mod):
    stmt=select(Product,Store).join(Store,Store.id==Product.store_id).where(Product.status=="published",Store.status=="approved",Store.is_public.is_(True))
    if q:stmt=stmt.where(or_(Product.name.ilike(f"%{q[:80]}%"),Product.short_description.ilike(f"%{q[:80]}%")))
    if category_id:stmt=stmt.where(Product.category_id==category_id)
    if store_id:stmt=stmt.where(Store.id==store_id)
    now=utcnow();final=final_price_sql(now)
    if min_price is not None:stmt=stmt.where(final>=max(0,min_price))
    if max_price is not None:stmt=stmt.where(final<=max(0,max_price))
    if on_sale:stmt=stmt.where(on_sale_sql(now))
    if min_rating is not None:stmt=stmt.where(Product.rating_count>0,Product.rating_sum>=min_rating*Product.rating_count)
    if sort=="featured":stmt=stmt.order_by(Product.is_featured.desc(),Product.created_at.desc())
    elif sort=="rating":stmt=stmt.order_by(case((Product.rating_count>0,Product.rating_sum*1.0/Product.rating_count),else_=0).desc(),Product.rating_count.desc(),Product.created_at.desc())
    elif sort=="discount":stmt=stmt.order_by((effective_discount_sql(now)*1.0/case((Product.price_minor>0,Product.price_minor),else_=1)).desc(),Product.created_at.desc())
    elif sort=="price_asc":stmt=stmt.order_by(final.asc(),Product.id.asc())
    elif sort=="price_desc":stmt=stmt.order_by(final.desc(),Product.id.desc())
    else:stmt=stmt.order_by(Product.created_at.desc())
    size=min(max(1,page_size),50)
    rows=db.execute(stmt.offset((max(1,page)-1)*size).limit(size)).all()
    return [public_product(p,s,now) for p,s in rows]

@router.get("/products/{product_id}")
def product_detail(product_id:int,db:Session=Depends(get_db),_=mod):
    p=db.get(Product,product_id)
    if not p or p.status!="published":raise HTTPException(404,"محصول یافت نشد")
    s=db.get(Store,p.store_id)
    if not s or s.status!="approved" or not s.is_public:raise HTTPException(404,"محصول یافت نشد")
    imgs=db.scalars(select(ProductImage).where(ProductImage.product_id==p.id).order_by(ProductImage.sort_order,ProductImage.id)).all()
    return {**public_product(p,s),"images":[i.file_key for i in imgs]}

@router.get("/cart")
def get_cart_api(user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):return cart_view(db,user.id)

@router.post("/cart/items",status_code=201)
def add_cart_item(body:CartAdd,user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):
    limit_action(user,"cart-add",120,3600)
    p=db.get(Product,body.product_id)
    if not p or p.status!="published":raise HTTPException(404,"محصول در دسترس نیست")
    s=db.get(Store,p.store_id)
    if not s or s.status!="approved" or not s.is_public:raise HTTPException(409,"فروشگاه فعال نیست")
    if p.product_type=="physical" and body.quantity>p.stock_qty:raise HTTPException(409,"موجودی کافی نیست")
    cart=get_cart(db,user.id);item=db.scalar(select(CartItem).where(CartItem.cart_id==cart.id,CartItem.product_id==p.id))
    if item:item.quantity=body.quantity
    else:db.add(CartItem(cart_id=cart.id,product_id=p.id,quantity=body.quantity))
    db.commit();return cart_view(db,user.id)

@router.patch("/cart/items/{item_id}")
def update_cart_item(item_id:int,body:CartQuantity,user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):
    cart=get_cart(db,user.id);item=db.scalar(select(CartItem).where(CartItem.id==item_id,CartItem.cart_id==cart.id))
    if not item:raise HTTPException(404,"ردیف سبد خرید یافت نشد")
    p=db.get(Product,item.product_id)
    if p.product_type=="physical" and body.quantity>p.stock_qty:raise HTTPException(409,"موجودی کافی نیست")
    item.quantity=body.quantity;db.commit();return cart_view(db,user.id)

@router.delete("/cart/items/{item_id}",status_code=204)
def delete_cart_item(item_id:int,user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):
    cart=get_cart(db,user.id);item=db.scalar(select(CartItem).where(CartItem.id==item_id,CartItem.cart_id==cart.id))
    if not item:raise HTTPException(404,"ردیف سبد خرید یافت نشد")
    db.delete(item);db.commit()

@router.get("/vendor/finance")
def vendor_finance(user:User=Depends(require_vendor("can_view_finances")),db:Session=Depends(get_db),_=mod):
    entries=db.scalars(select(LedgerEntry).where(LedgerEntry.vendor_id==user.id).order_by(LedgerEntry.created_at.desc()).limit(200)).all()
    currencies={e.currency for e in entries} or {"IRR"}
    summary={}
    for c in currencies:
        reserved=int(db.scalar(select(func.coalesce(func.sum(PayoutRequest.amount_minor),0)).where(PayoutRequest.vendor_id==user.id,PayoutRequest.currency==c,PayoutRequest.status.in_(["requested","pending_review","approved","processing"]))) or 0)
        paid=int(db.scalar(select(func.coalesce(func.sum(PayoutRequest.amount_minor),0)).where(PayoutRequest.vendor_id==user.id,PayoutRequest.currency==c,PayoutRequest.status=="paid")) or 0)
        earned=int(db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_minor),0)).where(LedgerEntry.vendor_id==user.id,LedgerEntry.currency==c,LedgerEntry.entry_type=="vendor_earning")) or 0)
        refunded=int(db.scalar(select(func.coalesce(func.sum(-LedgerEntry.amount_minor),0)).where(LedgerEntry.vendor_id==user.id,LedgerEntry.currency==c,LedgerEntry.entry_type=="refund")) or 0)
        sales=int(db.scalar(select(func.coalesce(func.sum(VendorOrder.total_minor),0)).where(VendorOrder.vendor_id==user.id,VendorOrder.currency==c,VendorOrder.payment_status=="paid")) or 0)
        summary[c]={"sales_minor":sales,"vendor_earnings_minor":earned,"refund_adjustments_minor":refunded,"reserved_minor":reserved,"paid_minor":paid,"available_minor":vendor_balance(db,user.id,c)}
    return {"summary":summary,"balances":{c:v["available_minor"] for c,v in summary.items()},"entries":[{"type":e.entry_type,"amount_minor":e.amount_minor,"currency":e.currency,"reference":e.reference,"created_at":e.created_at.isoformat()} for e in entries]}

@router.get("/vendor/payout-profile")
def get_payout_profile(user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):
    p=db.scalar(select(PayoutProfile).where(PayoutProfile.vendor_id==user.id))
    if not p:return {"exists":False}
    # Never return encrypted or decrypted bank data in ordinary API responses.
    try:
        from cryptography.fernet import Fernet
        key=os.environ.get("MARKETPLACE_PAYOUT_ENCRYPTION_KEY","").encode()
        raw=Fernet(key).decrypt(p.encrypted_details.encode()).decode() if key and p.encrypted_details else ""
        details=json.loads(raw) if raw else {}
        account=str(details.get("account_details", ""))
        masked=("*"*max(0,len(account)-4))+account[-4:] if account else ""
        holder=str(details.get("holder_name", "")); holder_masked=(holder[:1]+"***") if holder else ""
        bank=str(details.get("bank_name", ""))
    except Exception:
        masked="اطلاعات رمزنگاری‌شده در دسترس نیست"; holder_masked=""; bank=""
    return {"exists":True,"holder_name":holder_masked,"bank_name":bank,"masked_details":masked,
            "payout_method":p.payout_method,"verification_status":p.verification_status}

@router.put("/vendor/payout-profile")
def save_payout_profile(body:PayoutProfileIn,user:User=Depends(require_vendor("can_request_payout")),db:Session=Depends(get_db),request:Request=None):
    from cryptography.fernet import Fernet
    key=os.environ.get("MARKETPLACE_PAYOUT_ENCRYPTION_KEY","").encode()
    if not key:raise HTTPException(503,"کلید رمزنگاری اطلاعات تسویه روی سرور تنظیم نشده است")
    try: cipher=Fernet(key)
    except Exception:raise HTTPException(503,"کلید رمزنگاری اطلاعات تسویه نامعتبر است")
    encrypted=cipher.encrypt(json.dumps({"holder_name":body.holder_name,"bank_name":body.bank_name,"account_details":body.account_details},ensure_ascii=False).encode()).decode()
    p=db.scalar(select(PayoutProfile).where(PayoutProfile.vendor_id==user.id))
    if not p:p=PayoutProfile(vendor_id=user.id);db.add(p)
    p.encrypted_details=encrypted
    p.payout_method=body.payout_method;p.verification_status="pending_review"
    audit(db,user,"marketplace.payout_profile.update",str(user.id),{"holder_name":body.holder_name,"bank_name":body.bank_name,"payout_method":body.payout_method},request)
    db.commit();return {"status":"pending_review","message":"اطلاعات ذخیره شد؛ تا زمان بررسی، درخواست تسویه ممکن نیست"}

@router.post("/vendor/payouts",status_code=201)
def payout_request(body:PayoutIn,user:User=Depends(require_vendor("can_request_payout")),db:Session=Depends(get_db),_=mod):
    limit_action(user,"payout-request",5,86400)
    profile=db.scalar(select(PayoutProfile).where(PayoutProfile.vendor_id==user.id))
    if not profile or profile.verification_status!="verified":raise HTTPException(409,"اطلاعات تسویه هنوز توسط پلتفرم تأیید نشده است")
    row=request_payout(db,user.id,body.amount_minor,body.currency.upper());notify_owner(db,"درخواست تسویه جدید",f"درخواست شماره {row.id} از فروشنده {user.id}");audit(db,user,"marketplace.payout.request",str(row.id),{"amount_minor":body.amount_minor,"currency":body.currency.upper()});db.commit();return {"id":row.id,"status":row.status,"amount_minor":row.amount_minor}

@router.get("/vendor/payouts")
def my_payouts(user:User=Depends(require_vendor("can_request_payout")),db:Session=Depends(get_db),_=mod):
    rows=db.scalars(select(PayoutRequest).where(PayoutRequest.vendor_id==user.id).order_by(PayoutRequest.created_at.desc())).all()
    return [{"id":r.id,"amount_minor":r.amount_minor,"currency":r.currency,"status":r.status,"created_at":r.created_at.isoformat()} for r in rows]

@router.get("/checkout/preview")
def checkout_preview(user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):
    """Server-calculated preview only; creates no order and reserves no stock while payment is unavailable."""
    cart=get_cart(db,user.id)
    rows=db.execute(select(CartItem,Product,Store).join(Product,Product.id==CartItem.product_id).join(Store,Store.id==Product.store_id).where(CartItem.cart_id==cart.id)).all()
    groups={};total=0;currency=None;now=utcnow()
    for ci,p,st in rows:
        if p.status!="published" or st.status!="approved" or not st.is_public:raise HTTPException(409,"یکی از محصولات سبد دیگر در دسترس نیست")
        if currency and currency!=p.currency:raise HTTPException(409,"خرید هم‌زمان چند ارز در یک پرداخت پشتیبانی نمی‌شود")
        currency=p.currency
        if p.product_type=="physical" and ci.quantity>p.stock_qty:raise HTTPException(409,"موجودی یکی از محصولات کافی نیست")
        disc=effective_discount(p,now);unit=p.price_minor-disc;line=unit*ci.quantity;total+=line
        g=groups.setdefault(st.id,{"store_id":st.id,"store_name":st.name,"items":[],"subtotal_minor":0})
        g["items"].append({"product_id":p.id,"name":p.name,"quantity":ci.quantity,"unit_price_minor":p.price_minor,"discount_minor":disc,"line_total_minor":line})
        g["subtotal_minor"]+=line
    return {"currency":currency or "IRR","total_minor":total,"vendor_orders_preview":list(groups.values()),"payment_available":payment_status()["enabled"],"note":"این پیش‌نمایش سفارش نهایی نیست؛ سفارش فقط با ادامه به پرداخت ثبت می‌شود."}

# Owner-only operations: module access alone and admin role never grant financial authority.
@router.post("/admin/store-categories",status_code=201)
def create_store_category(name:str=Query(min_length=2,max_length=100),owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    slug=slugify(name)
    if db.scalar(select(StoreCategory.id).where(or_(StoreCategory.name==name,StoreCategory.slug==slug))):raise HTTPException(409,"دسته‌بندی تکراری است")
    row=StoreCategory(name=name,slug=slug);db.add(row);db.commit();db.refresh(row);return {"id":row.id,"name":row.name,"slug":row.slug}

@router.get("/store-categories")
def store_categories(db:Session=Depends(get_db),_=mod):
    return [{"id":x.id,"name":x.name,"slug":x.slug} for x in db.scalars(select(StoreCategory).where(StoreCategory.is_active.is_(True)).order_by(StoreCategory.name)).all()]

@router.post("/admin/product-categories",status_code=201)
def create_product_category(name:str=Query(min_length=2,max_length=100),owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    slug=slugify(name)
    if db.scalar(select(ProductCategory.id).where(or_(ProductCategory.name==name,ProductCategory.slug==slug))):raise HTTPException(409,"دسته‌بندی تکراری است")
    row=ProductCategory(name=name,slug=slug);db.add(row);db.commit();db.refresh(row);return {"id":row.id,"name":row.name,"slug":row.slug}

@router.get("/categories")
def categories(db:Session=Depends(get_db),_=mod):
    return [{"id":x.id,"name":x.name,"slug":x.slug} for x in db.scalars(select(ProductCategory).where(ProductCategory.is_active.is_(True)).order_by(ProductCategory.name)).all()]

@router.get("/admin/overview")
def admin_overview(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    return {"stores":db.scalar(select(func.count(Store.id))) or 0,"pending_stores":db.scalar(select(func.count(Store.id)).where(Store.status=="pending_review")) or 0,"products":db.scalar(select(func.count(Product.id))) or 0,"published_products":db.scalar(select(func.count(Product.id)).where(Product.status=="published")) or 0,"orders":db.scalar(select(func.count(VendorOrder.id)).where(VendorOrder.payment_status=="paid")) or 0,"pending_payouts":db.scalar(select(func.count(PayoutRequest.id)).where(PayoutRequest.status.in_(["requested","pending_review"]))) or 0,"checkout_enabled":payment_status()["enabled"]}

@router.get("/admin/vendors")
def admin_vendors(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.execute(select(VendorProfile,User).join(User,User.id==VendorProfile.user_id).order_by(VendorProfile.created_at.desc())).all()
    return [{"user_id":p.user_id,"name":u.name,"email":u.email,"status":p.status,"application_note":p.application_note,"permissions":{k:getattr(p,k) for k in ("can_create_store","can_publish_products","can_manage_orders","can_view_finances","can_request_payout")},"max_stores":p.max_stores,"product_publish_limit":p.product_publish_limit,"auto_publish":p.auto_publish,"created_at":p.created_at.isoformat()} for p,u in rows]

@router.put("/admin/vendors/{user_id}")
def admin_grant_vendor(user_id:int,body:VendorGrant,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    if not db.get(User,user_id):raise HTTPException(404,"کاربر یافت نشد")
    p=vendor_profile(db,user_id)
    if not p:p=VendorProfile(user_id=user_id);db.add(p)
    for k,v in body.model_dump().items():setattr(p,k,v)
    p.status="active";p.reviewed_by=owner.id;p.reviewed_at=utcnow()
    audit(db,owner,"marketplace.vendor.grant",str(user_id),body.model_dump(),request);db.commit();return {"status":p.status}

@router.delete("/admin/vendors/{user_id}")
def admin_revoke_vendor(user_id:int,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    p=vendor_profile(db,user_id)
    if not p:raise HTTPException(404,"پروفایل فروشنده یافت نشد")
    p.status="revoked";p.can_create_store=p.can_publish_products=p.can_manage_orders=p.can_view_finances=p.can_request_payout=False
    for s in db.scalars(select(Store).where(Store.vendor_id==user_id,Store.status=="approved")):
        s.status="suspended";s.is_public=False
    audit(db,owner,"marketplace.vendor.revoke",str(user_id),request=request);db.commit();return {"status":p.status}

@router.post("/admin/vendors/{user_id}/suspend")
def suspend_vendor(user_id:int,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    p=vendor_profile(db,user_id)
    if not p:raise HTTPException(404,"پروفایل فروشنده یافت نشد")
    p.status="suspended"
    for s in db.scalars(select(Store).where(Store.vendor_id==user_id,Store.status=="approved")):
        s.status="suspended";s.is_public=False
    audit(db,owner,"marketplace.vendor.suspend",str(user_id),request=request);db.commit();return {"status":p.status}

@router.post("/admin/vendors/{user_id}/restore")
def restore_vendor(user_id:int,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    p=vendor_profile(db,user_id)
    if not p:raise HTTPException(404,"پروفایل فروشنده یافت نشد")
    p.status="active"
    # Stores remain hidden until explicitly re-reviewed by owner.
    audit(db,owner,"marketplace.vendor.restore",str(user_id),request=request);db.commit();return {"status":p.status}

@router.get("/admin/stores")
def admin_stores(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.scalars(select(Store).order_by(Store.created_at.desc()).limit(300)).all()
    return [{**public_store(s),"vendor_id":s.vendor_id,"status":s.status,"is_public":s.is_public} for s in rows]

@router.post("/admin/stores/{store_id}/review")
def review_store(store_id:int,body:ReviewDecision,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    s=db.get(Store,store_id)
    if not s:raise HTTPException(404,"فروشگاه یافت نشد")
    if body.approve:
        vp=vendor_profile(db,s.vendor_id)
        if not vp or vp.status!="active":raise HTTPException(409,"مجوز فروشندگی فعال نیست")
    new_status="approved" if body.approve else "rejected"
    changed=s.status!=new_status
    s.status=new_status;s.is_public=body.approve;s.rejection_reason="" if body.approve else body.reason
    if changed:notify(db,s.vendor_id,"وضعیت فروشگاه تغییر کرد",s.status)
    audit(db,owner,"marketplace.store.review",str(s.id),body.model_dump(),request)
    db.commit()
    return {"status":s.status}

@router.post("/admin/stores/{store_id}/suspend")
def suspend_store(store_id:int,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    s=db.get(Store,store_id)
    if not s:raise HTTPException(404,"فروشگاه یافت نشد")
    s.status="suspended";s.is_public=False;audit(db,owner,"marketplace.store.suspend",str(s.id),request=request);db.commit();return {"status":s.status}

@router.post("/admin/products/{product_id}/feature")
def feature_product(product_id:int,featured:bool=Query(default=True),owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    p=db.get(Product,product_id)
    if not p:raise HTTPException(404,"محصول یافت نشد")
    if featured and p.status!="published":raise HTTPException(409,"فقط محصول منتشرشده قابل ویژه‌شدن است")
    p.is_featured=featured;audit(db,owner,"marketplace.product.feature",str(p.id),{"featured":featured},request);db.commit();return {"is_featured":p.is_featured}

@router.get("/admin/products")
def admin_products(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.execute(select(Product,Store).join(Store,Store.id==Product.store_id).order_by(Product.created_at.desc()).limit(300)).all()
    return [{**public_product(p,s),"status":p.status} for p,s in rows]

@router.post("/admin/products/{product_id}/review")
def review_product(product_id:int,body:ReviewDecision,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    p=db.get(Product,product_id)
    if not p:raise HTTPException(404,"محصول یافت نشد")
    s=db.get(Store,p.store_id)
    if body.approve and (not s or s.status!="approved"):raise HTTPException(409,"فروشگاه تأییدشده نیست")
    new_status="published" if body.approve else "rejected"
    changed=p.status!=new_status;p.status=new_status
    if changed and s:notify(db,s.vendor_id,"وضعیت محصول تغییر کرد",p.name+": "+p.status)
    audit(db,owner,"marketplace.product.review",str(p.id),body.model_dump(),request);db.commit();return {"status":p.status}

@router.post("/admin/commission-rules",status_code=201)
def create_commission(body:CommissionIn,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    if body.scope!="global" and body.scope_id is None:raise HTTPException(422,"scope_id الزامی است")
    if body.scope=="store" and not db.get(Store,body.scope_id):raise HTTPException(404,"فروشگاه یافت نشد")
    if body.scope=="category" and not db.get(ProductCategory,body.scope_id):raise HTTPException(404,"دسته‌بندی یافت نشد")
    data=body.model_dump();data["currency"]=body.currency.upper()
    row=CommissionRule(**data,created_by=owner.id,effective_at=body.effective_at or utcnow());db.add(row)
    audit(db,owner,"marketplace.commission.create",body.scope,body.model_dump(),request);db.commit();db.refresh(row);return {"id":row.id}

@router.post("/admin/vendors/{user_id}/payout-profile/verify")
def verify_payout_profile(user_id:int,body:PayoutVerificationIn,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    p=db.scalar(select(PayoutProfile).where(PayoutProfile.vendor_id==user_id))
    if not p:raise HTTPException(404,"اطلاعات تسویه ثبت نشده است")
    p.verification_status="verified";audit(db,owner,"marketplace.payout_profile.verify",str(user_id),{"verification_reference":body.verification_reference,"verification_method":body.verification_method},request=request);notify(db,user_id,"اطلاعات تسویه تأیید شد","پروفایل تسویه توسط مالک پلتفرم تأیید شد")
    db.commit();return {"verification_status":p.verification_status}

@router.get("/admin/payouts")
def admin_payouts(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.scalars(select(PayoutRequest).order_by(PayoutRequest.created_at.desc()).limit(500)).all()
    return [{"id":r.id,"vendor_id":r.vendor_id,"amount_minor":r.amount_minor,"currency":r.currency,"status":r.status,"reference":r.reference,"transfer_reference":r.transfer_reference} for r in rows]

@router.post("/admin/payouts/{payout_id}/decision")
def payout_decision(payout_id:int,body:PayoutDecision,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    r=db.scalar(select(PayoutRequest).where(PayoutRequest.id==payout_id).with_for_update())
    if not r:raise HTTPException(404,"درخواست تسویه یافت نشد")
    if r.status in ("paid","rejected","failed","cancelled"):raise HTTPException(409,"درخواست در وضعیت نهایی است")
    if body.action=="reject":
        if r.status not in ("requested","pending_review","approved"):raise HTTPException(409,"رد درخواست در این وضعیت مجاز نیست")
        r.status="rejected";ledger_post(db,vendor_id=r.vendor_id,amount_minor=r.amount_minor,currency=r.currency,entry_type="payout_failed",reference=r.reference+":release",description="آزادسازی رزرو تسویه")
    elif body.action=="approve":
        if r.status not in ("requested","pending_review"):raise HTTPException(409,"تأیید درخواست در این وضعیت مجاز نیست")
        r.status="approved"
    elif body.action=="processing":
        if r.status!="approved":raise HTTPException(409,"ابتدا درخواست باید تأیید شود")
        r.status="processing"
    elif body.action=="paid":
        if r.status!="processing":raise HTTPException(409,"ابتدا درخواست باید در حال پردازش باشد")
        if not body.transfer_reference.strip():raise HTTPException(422,"شناسه انتقال الزامی است")
        r.status="paid";r.transfer_reference=body.transfer_reference.strip();r.paid_at=utcnow()
        ledger_post(db,vendor_id=r.vendor_id,amount_minor=0,currency=r.currency,entry_type="payout_completed",reference=r.reference+":completed",description="تسویه دستی تأییدشده")
    elif body.action=="failed":
        if r.status not in ("approved","processing"):raise HTTPException(409,"ناموفق‌کردن درخواست در این وضعیت مجاز نیست")
        r.status="failed";ledger_post(db,vendor_id=r.vendor_id,amount_minor=r.amount_minor,currency=r.currency,entry_type="payout_failed",reference=r.reference+":release",description="آزادسازی رزرو تسویه ناموفق")
    r.reason=body.reason;r.internal_note=body.internal_note;r.reviewed_by=owner.id
    audit(db,owner,"marketplace.payout.decision",str(r.id),body.model_dump(),request);notify(db,r.vendor_id,"به‌روزرسانی تسویه",r.status);db.commit();return {"status":r.status}

@router.get("/admin/refunds")
def admin_refunds(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.scalars(select(Refund).order_by(Refund.created_at.desc()).limit(500)).all()
    return [{"id":r.id,"order_id":r.order_id,"customer_id":r.customer_id,"amount_minor":r.amount_minor,"reason":r.reason,"status":r.status,"provider_ref":r.provider_ref,"created_at":r.created_at.isoformat()} for r in rows]

@router.get("/admin/reports/summary")
def admin_financial_summary(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    currencies=set(db.scalars(select(VendorOrder.currency).where(VendorOrder.payment_status=="paid")).all()) or {"IRR"}
    out={}
    for c in currencies:
        sales=int(db.scalar(select(func.coalesce(func.sum(VendorOrder.total_minor),0)).where(VendorOrder.payment_status=="paid",VendorOrder.currency==c)) or 0)
        commission=int(db.scalar(select(func.coalesce(func.sum(OrderItem.commission_minor),0)).join(VendorOrder,VendorOrder.id==OrderItem.order_id).where(VendorOrder.payment_status=="paid",OrderItem.currency==c)) or 0)
        refunds=int(db.scalar(select(func.coalesce(func.sum(Refund.amount_minor),0)).join(VendorOrder,VendorOrder.id==Refund.order_id).where(Refund.status=="manual_refunded",VendorOrder.currency==c)) or 0)
        reserved=int(db.scalar(select(func.coalesce(func.sum(PayoutRequest.amount_minor),0)).where(PayoutRequest.currency==c,PayoutRequest.status.in_(["requested","pending_review","approved","processing"]))) or 0)
        paid=int(db.scalar(select(func.coalesce(func.sum(PayoutRequest.amount_minor),0)).where(PayoutRequest.currency==c,PayoutRequest.status=="paid")) or 0)
        out[c]={"gross_sales_minor":sales,"platform_commission_minor":commission,"refunds_minor":refunds,"reserved_payouts_minor":reserved,"completed_payouts_minor":paid}
    return out

@router.get("/admin/ledger")
def admin_ledger(owner:User=Depends(require_owner),db:Session=Depends(get_db)):
    rows=db.scalars(select(LedgerEntry).order_by(LedgerEntry.created_at.desc()).limit(1000)).all()
    return [{"id":e.id,"vendor_id":e.vendor_id,"type":e.entry_type,"amount_minor":e.amount_minor,"currency":e.currency,"reference":e.reference,"created_at":e.created_at.isoformat()} for e in rows]

@router.post("/orders/{order_id}/refunds",status_code=201)
def request_refund(order_id:int,body:RefundRequestIn,user:User=Depends(current_user),db:Session=Depends(get_db),_=mod):
    limit_action(user,"refund-request",5,86400)
    o=db.scalar(select(VendorOrder).where(VendorOrder.id==order_id).with_for_update())
    if not o or o.customer_id!=user.id:raise HTTPException(404,"سفارش یافت نشد")
    if o.status not in ("paid","processing","shipped","delivered","completed","partially_refunded"):raise HTTPException(409,"این سفارش قابل درخواست بازپرداخت نیست")
    already=int(db.scalar(select(func.coalesce(func.sum(Refund.amount_minor),0)).where(Refund.order_id==o.id,Refund.status.in_(["requested","manual_refunded"]))) or 0)
    amount=body.amount_minor or (o.total_minor-already)
    if amount<=0 or already+amount>o.total_minor:raise HTTPException(422,"مبلغ بازپرداخت از مبلغ باقی‌مانده سفارش بیشتر است")
    r=Refund(order_id=o.id,customer_id=user.id,amount_minor=amount,reason=body.reason,status="requested");db.add(r)
    notify(db,o.vendor_id,"درخواست بازپرداخت جدید",o.order_number);notify_owner(db,"درخواست بازپرداخت جدید",o.order_number);db.commit();return {"id":r.id,"status":r.status,"amount_minor":r.amount_minor}

@router.post("/admin/refunds/{refund_id}/decision")
def refund_decision(refund_id:int,body:RefundDecisionIn,owner:User=Depends(require_owner),db:Session=Depends(get_db),request:Request=None):
    r=db.scalar(select(Refund).where(Refund.id==refund_id).with_for_update())
    if not r:raise HTTPException(404,"درخواست بازپرداخت یافت نشد")
    if r.status!="requested":raise HTTPException(409,"درخواست قبلاً بررسی شده است")
    o=db.get(VendorOrder,r.order_id)
    if body.action=="reject":
        r.status="rejected"
    else:
        if not body.transfer_reference.strip():raise HTTPException(422,"شناسه مرجع بازپرداخت دستی الزامی است")
        items=db.scalars(select(OrderItem).where(OrderItem.order_id==o.id)).all()
        total_net=sum(max(0,(i.line_total_minor-i.commission_minor)) for i in items)
        vendor_adjustment=(total_net*r.amount_minor)//max(1,o.total_minor)
        ledger_post(db,vendor_id=o.vendor_id,amount_minor=-vendor_adjustment,currency=o.currency,entry_type="refund",reference=f"refund:{r.id}:vendor",description="کسر سهم فروشنده بابت بازپرداخت",order_id=o.id)
        r.status="manual_refunded";r.provider_ref=body.transfer_reference.strip()
        refunded=int(db.scalar(select(func.coalesce(func.sum(Refund.amount_minor),0)).where(Refund.order_id==o.id,Refund.status=="manual_refunded")) or 0)+r.amount_minor
        o.status="refunded" if refunded>=o.total_minor else "partially_refunded"
    r.reviewed_by=owner.id;r.reviewed_at=utcnow()
    notify(db,r.customer_id,"وضعیت بازپرداخت تغییر کرد",r.status);notify(db,o.vendor_id,"وضعیت بازپرداخت تغییر کرد",r.status)
    audit(db,owner,"marketplace.refund.decision",str(r.id),{"action":body.action,"reference":body.transfer_reference,"reason":body.reason},request);db.commit();return {"status":r.status}

@router.patch("/vendor/orders/{order_id}/shipping")
def update_shipping(order_id:int,body:ShippingIn,user:User=Depends(require_vendor("can_manage_orders")),db:Session=Depends(get_db),request:Request=None):
    o=db.scalar(select(VendorOrder).where(VendorOrder.id==order_id,VendorOrder.vendor_id==user.id).with_for_update())
    if not o:raise HTTPException(404,"سفارش یافت نشد")
    if o.payment_status!="paid" or o.status not in ("paid","processing","shipped"):raise HTTPException(409,"این سفارش در وضعیت قابل ارسال نیست")
    row=db.scalar(select(ShippingRecord).where(ShippingRecord.order_id==o.id))
    if not row:row=ShippingRecord(order_id=o.id);db.add(row)
    row.carrier=body.carrier;row.tracking_code=body.tracking_code;row.status=body.status
    if body.status=="shipped":row.shipped_at=utcnow();o.status="shipped"
    if body.status=="delivered":row.delivered_at=utcnow();o.status="delivered"
    notify(db,o.customer_id,"وضعیت ارسال سفارش تغییر کرد",o.order_number+" · "+body.status)
    audit(db,user,"marketplace.shipping.update",str(o.id),{"carrier":body.carrier,"tracking_code":body.tracking_code,"status":body.status},request);db.commit();return {"status":row.status}

from .commerce import router as _commerce_router  # noqa: E402
router.include_router(_commerce_router)
from .wallet import router as _wallet_router  # noqa: E402
router.include_router(_wallet_router)
from .reviews import router as _reviews_router  # noqa: E402
router.include_router(_reviews_router)
