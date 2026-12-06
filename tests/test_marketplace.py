from sqlalchemy import select
from app.core.db import SessionLocal
from app.users.models import User
from app.modules.impl.marketplace.models import Store, Product, LedgerEntry


def grant_vendor(owner, client, **overrides):
    uid=client.get('/api/auth/me').json()['user']['id']
    body={"can_create_store":True,"can_publish_products":True,"can_manage_orders":True,
          "can_view_finances":True,"can_request_payout":True,"max_stores":2,"product_publish_limit":100}
    body.update(overrides)
    r=owner.put(f'/api/m/marketplace/admin/vendors/{uid}',json=body)
    assert r.status_code==200,r.text
    return uid


def create_store(client,name='فروشگاه آزمایشی'):
    r=client.post('/api/m/marketplace/stores',json={"name":name,"short_description":"توضیح","description":"شرح کامل"})
    assert r.status_code==201,r.text
    return r.json()['id']


def approve_store(owner,sid):
    r=owner.post(f'/api/m/marketplace/admin/stores/{sid}/review',json={"approve":True,"reason":""})
    assert r.status_code==200,r.text


def create_product(client,sid,name='محصول آزمایشی',price=12500):
    r=client.post(f'/api/m/marketplace/stores/{sid}/products',json={"name":name,"price_minor":price,"discount_minor":max(0,min(2500,price-1)),"stock_qty":5,"product_type":"physical","currency":"IRR"})
    assert r.status_code==201,r.text
    return r.json()['id']


def test_unauthorized_cannot_create_store(user_a):
    r=user_a.post('/api/m/marketplace/stores',json={"name":"بدون مجوز"})
    assert r.status_code==403


def test_vendor_store_requires_owner_approval_and_publication(owner,user_a):
    grant_vendor(owner,user_a)
    sid=create_store(user_a)
    assert user_a.get('/api/m/marketplace/stores').json()==[]
    approve_store(owner,sid)
    rows=user_a.get('/api/m/marketplace/stores').json()
    assert any(x['id']==sid for x in rows)


def test_vendor_a_cannot_edit_vendor_b_product(owner,user_a,user_b):
    grant_vendor(owner,user_a);grant_vendor(owner,user_b)
    sid_a=create_store(user_a,'فروشگاه الف');sid_b=create_store(user_b,'فروشگاه ب')
    approve_store(owner,sid_a);approve_store(owner,sid_b)
    pid=create_product(user_b,sid_b)
    r=user_a.patch(f'/api/m/marketplace/products/{pid}',json={"name":"دستکاری","price_minor":100,"discount_minor":0,"stock_qty":1,"product_type":"physical"})
    assert r.status_code==404


def test_cart_server_prices_and_checkout_fail_closed(owner,user_a):
    grant_vendor(owner,user_a)
    sid=create_store(user_a);approve_store(owner,sid)
    pid=create_product(user_a,sid,price=12500)
    approve=owner.post(f'/api/m/marketplace/admin/products/{pid}/review',json={"approve":True,"reason":""})
    assert approve.status_code==200
    r=user_b if False else user_a
    add=r.post('/api/m/marketplace/cart/items',json={"product_id":pid,"quantity":2})
    assert add.status_code==201,add.text
    assert add.json()['subtotal_minor']==20000
    preview=r.get('/api/m/marketplace/checkout/preview').json()
    assert preview['total_minor']==20000 and len(preview['vendor_orders_preview'])==1
    checkout=r.post('/api/m/marketplace/checkout',json={})
    assert checkout.status_code==503


def test_owner_only_financial_admin(owner,user_a):
    assert user_a.get('/api/m/marketplace/admin/overview').status_code==403
    assert owner.get('/api/m/marketplace/admin/overview').status_code==200


def test_payout_cannot_exceed_ledger_balance(owner,user_a):
    grant_vendor(owner,user_a)
    r=user_a.post('/api/m/marketplace/vendor/payouts',json={"amount_minor":1,"currency":"IRR"})
    assert r.status_code==409  # profile not verified / no positive ledger balance


def test_payout_profile_is_encrypted_and_settlement_is_idempotent(owner,user_a,monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv('MARKETPLACE_PAYOUT_ENCRYPTION_KEY',Fernet.generate_key().decode())
    uid=grant_vendor(owner,user_a)
    saved=user_a.put('/api/m/marketplace/vendor/payout-profile',json={"holder_name":"کاربر آزمایشی","bank_name":"بانک نمونه","account_details":"DE89370400440532013000","payout_method":"bank_transfer"})
    assert saved.status_code==200,saved.text
    shown=user_a.get('/api/m/marketplace/vendor/payout-profile')
    assert shown.status_code==200 and 'DE89370400440532013000' not in shown.text
    assert shown.json()['masked_details'].endswith('3000')
    verified=owner.post(f'/api/m/marketplace/admin/vendors/{uid}/payout-profile/verify',json={"verification_reference":"manual-check-2026","verification_method":"document-review"})
    assert verified.status_code==200,verified.text
    db=SessionLocal()
    try:
        db.add(LedgerEntry(vendor_id=uid,amount_minor=1000,currency='IRR',entry_type='vendor_earning',reference='test:earning:1000'))
        db.commit()
    finally:db.close()
    req=user_a.post('/api/m/marketplace/vendor/payouts',json={"amount_minor":600,"currency":"IRR"})
    assert req.status_code==201,req.text
    pid=req.json()['id']
    assert user_a.get('/api/m/marketplace/vendor/finance').json()['balances']['IRR']==400
    for action,payload in [('approve',{}),('processing',{}),('paid',{'transfer_reference':'bank-transfer-unique-001'})]:
        r=owner.post(f'/api/m/marketplace/admin/payouts/{pid}/decision',json={"action":action,**payload})
        assert r.status_code==200,r.text
    assert user_a.get('/api/m/marketplace/vendor/finance').json()['balances']['IRR']==400
    again=owner.post(f'/api/m/marketplace/admin/payouts/{pid}/decision',json={"action":"paid","transfer_reference":"bank-transfer-unique-001"})
    assert again.status_code==409


def test_multi_vendor_cart_preview_splits_by_store(owner,user_a,user_b):
    grant_vendor(owner,user_a);grant_vendor(owner,user_b)
    sid_a=create_store(user_a,'متجر اول');sid_b=create_store(user_b,'متجر دوم')
    approve_store(owner,sid_a);approve_store(owner,sid_b)
    pid_a=create_product(user_a,sid_a,'محصول اول',10000)
    pid_b=create_product(user_b,sid_b,'محصول دوم',20000)
    for pid in (pid_a,pid_b):
        assert owner.post(f'/api/m/marketplace/admin/products/{pid}/review',json={"approve":True,"reason":""}).status_code==200
    user_a.post('/api/m/marketplace/cart/items',json={"product_id":pid_a,"quantity":1})
    user_a.post('/api/m/marketplace/cart/items',json={"product_id":pid_b,"quantity":2})
    preview=user_a.get('/api/m/marketplace/checkout/preview')
    assert preview.status_code==200
    assert preview.json()['total_minor']==42500
    assert len(preview.json()['vendor_orders_preview'])==2


def test_owner_does_not_get_vendor_privileges_implicitly(owner):
    r=owner.post('/api/m/marketplace/stores',json={"name":"فروشگاه مالک"})
    assert r.status_code==403


def test_image_upload_is_public_only_after_product_approval(owner,user_a):
    import base64
    grant_vendor(owner,user_a)
    sid=create_store(user_a);approve_store(owner,sid)
    png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII=')
    upload=user_a.post(f'/api/m/marketplace/stores/{sid}/images',files={'file':('tiny.png',png,'image/png')})
    assert upload.status_code==201,upload.text
    key=upload.json()['file_key']
    pid=create_product(user_a,sid,'تصویر دار',10000)
    db=SessionLocal()
    try:
        p=db.get(Product,pid);p.main_image_key=key;db.commit()
    finally:db.close()
    filename=key.split('/')[-1]
    assert user_a.get('/api/m/marketplace/media/'+filename).status_code==404
    assert owner.post(f'/api/m/marketplace/admin/products/{pid}/review',json={"approve":True,"reason":""}).status_code==200
    media=user_a.get('/api/m/marketplace/media/'+filename)
    assert media.status_code==200 and media.headers['content-type']=='image/png'


def test_commission_precedence_store_then_category_then_global(owner,user_a):
    from app.modules.impl.marketplace.models import CommissionRule, ProductCategory
    from app.modules.impl.marketplace.service import commission_for
    from app.core.db import utcnow
    grant_vendor(owner,user_a)
    sid=create_store(user_a);approve_store(owner,sid)
    db=SessionLocal()
    try:
        store=db.get(Store,sid)
        cat=ProductCategory(name='آزمایشی',slug='test-category');db.add(cat);db.flush()
        prod=Product(store_id=sid,category_id=cat.id,name='x',slug='x',price_minor=1000,discount_minor=0,currency='IRR',stock_qty=1,product_type='physical',status='published')
        db.add(prod);db.flush()
        db.add_all([CommissionRule(scope='global',rate_bps=1000,fixed_fee_minor=0,currency='IRR',effective_at=utcnow(),created_by=1),
                    CommissionRule(scope='category',scope_id=cat.id,rate_bps=700,fixed_fee_minor=0,currency='IRR',effective_at=utcnow(),created_by=1),
                    CommissionRule(scope='store',scope_id=sid,rate_bps=500,fixed_fee_minor=0,currency='IRR',effective_at=utcnow(),created_by=1)])
        db.commit()
        assert commission_for(db,store,prod)==(500,0)
    finally:db.close()


def test_manual_partial_refund_posts_compensating_ledger(owner,user_a,user_b):
    from app.modules.impl.marketplace.models import Checkout, VendorOrder, OrderItem, Refund
    grant_vendor(owner,user_b)
    store_id=create_store(user_b,'فروشگاه بازپرداخت');approve_store(owner,store_id)
    product_id=create_product(user_b,store_id,'محصول بازپرداخت',1000)
    customer_id=user_a.get('/api/auth/me').json()['user']['id']
    vendor_id=user_b.get('/api/auth/me').json()['user']['id']
    db=SessionLocal()
    try:
        checkout=Checkout(public_id='test-refund-checkout',customer_id=customer_id,amount_minor=1000,currency='IRR',status='paid')
        db.add(checkout);db.flush()
        order=VendorOrder(order_number='TEST-REFUND-ORDER',checkout_id=checkout.id,vendor_id=vendor_id,customer_id=customer_id,total_minor=1000,currency='IRR',payment_status='paid',status='paid')
        db.add(order);db.flush()
        db.add(OrderItem(order_id=order.id,product_id=product_id,product_name='snapshot',quantity=1,unit_price_minor=1000,discount_minor=0,commission_bps=1000,commission_minor=100,line_total_minor=1000,currency='IRR'))
        db.add(LedgerEntry(vendor_id=vendor_id,amount_minor=900,currency='IRR',entry_type='vendor_earning',reference='test:refund:earning'))
        db.commit();order_id=order.id
    finally:db.close()
    request=user_a.post(f'/api/m/marketplace/orders/{order_id}/refunds',json={"amount_minor":500,"reason":"کالای ناقص"})
    assert request.status_code==201,request.text
    rid=request.json()['id']
    decision=owner.post(f'/api/m/marketplace/admin/refunds/{rid}/decision',json={"action":"manual_refunded","transfer_reference":"manual-refund-001","reason":"بازپرداخت دستی ثبت شد"})
    assert decision.status_code==200,decision.text
    finance=user_b.get('/api/m/marketplace/vendor/finance')
    assert finance.status_code==200 and finance.json()['balances']['IRR']==450


def test_failed_payout_releases_reserved_balance(owner,user_a,monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv('MARKETPLACE_PAYOUT_ENCRYPTION_KEY',Fernet.generate_key().decode())
    uid=grant_vendor(owner,user_a)
    user_a.put('/api/m/marketplace/vendor/payout-profile',json={"holder_name":"کاربر","bank_name":"بانک","account_details":"1234567890123456","payout_method":"bank_transfer"})
    owner.post(f'/api/m/marketplace/admin/vendors/{uid}/payout-profile/verify',json={"verification_reference":"check-ref-02","verification_method":"manual"})
    db=SessionLocal()
    try:
        db.add(LedgerEntry(vendor_id=uid,amount_minor=1000,currency='IRR',entry_type='vendor_earning',reference='test:payout:release:earning'));db.commit()
    finally:db.close()
    req=user_a.post('/api/m/marketplace/vendor/payouts',json={"amount_minor":700,"currency":"IRR"});assert req.status_code==201
    pid=req.json()['id']
    assert user_a.get('/api/m/marketplace/vendor/finance').json()['balances']['IRR']==300
    assert owner.post(f'/api/m/marketplace/admin/payouts/{pid}/decision',json={"action":"approve"}).status_code==200
    failed=owner.post(f'/api/m/marketplace/admin/payouts/{pid}/decision',json={"action":"failed","reason":"انتقال ناموفق"})
    assert failed.status_code==200
    assert user_a.get('/api/m/marketplace/vendor/finance').json()['balances']['IRR']==1000


def test_marketplace_route_and_static_assets_are_registered(user_a):
    page=user_a.c.get('/m/marketplace',follow_redirects=False)
    assert page.status_code==307 and page.headers['location']=='/#m:marketplace'
    asset=user_a.c.get('/static/marketplace/marketplace.js')
    assert asset.status_code==200 and 'export function mount' in asset.text


PNG_1PX='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lS8AAAAASUVORK5CYII='


def upload_png(client,sid):
    import base64
    r=client.post(f'/api/m/marketplace/stores/{sid}/images',files={'file':('t.png',base64.b64decode(PNG_1PX),'image/png')})
    assert r.status_code==201,r.text
    return r.json()['file_key']


def product_body(key=''):
    return {"name":"محصول تصویردار","price_minor":1000,"discount_minor":0,"stock_qty":1,"product_type":"physical","currency":"IRR","main_image_key":key}


def test_store_review_persists_even_when_status_unchanged(owner,user_a):
    grant_vendor(owner,user_a)
    sid=create_store(user_a)
    first=owner.post(f'/api/m/marketplace/admin/stores/{sid}/review',json={"approve":False,"reason":"دلیل اول"})
    assert first.status_code==200 and first.json()['status']=='rejected'
    second=owner.post(f'/api/m/marketplace/admin/stores/{sid}/review',json={"approve":False,"reason":"دلیل دوم"})
    assert second.status_code==200 and second.json() is not None and second.json()['status']=='rejected'
    db=SessionLocal()
    try:assert db.get(Store,sid).rejection_reason=="دلیل دوم"
    finally:db.close()


def test_product_cannot_use_another_stores_image(owner,user_a,user_b):
    grant_vendor(owner,user_a);grant_vendor(owner,user_b)
    sid_a=create_store(user_a,'فروشگاه الف');sid_b=create_store(user_b,'فروشگاه ب')
    approve_store(owner,sid_a);approve_store(owner,sid_b)
    key_a=upload_png(user_a,sid_a)
    stolen=user_b.post(f'/api/m/marketplace/stores/{sid_b}/products',json=product_body(key_a))
    assert stolen.status_code==422
    fake=user_b.post(f'/api/m/marketplace/stores/{sid_b}/products',json=product_body('marketplace/products/never-uploaded.png'))
    assert fake.status_code==422
    own=user_a.post(f'/api/m/marketplace/stores/{sid_a}/products',json=product_body(key_a))
    assert own.status_code==201,own.text


def test_vendor_can_preview_own_unapproved_image_but_others_cannot(owner,user_a,user_b):
    grant_vendor(owner,user_a);grant_vendor(owner,user_b)
    sid=create_store(user_a);approve_store(owner,sid)
    name=upload_png(user_a,sid).split('/')[-1]
    url='/api/m/marketplace/media/'+name
    mine=user_a.get(url)
    assert mine.status_code==200 and mine.headers['content-type']=='image/png'
    assert 'no-store' in mine.headers['cache-control']
    assert owner.get(url).status_code==200
    assert user_b.get(url).status_code==404


def test_suspended_store_cannot_resubmit_itself(owner,user_a):
    grant_vendor(owner,user_a)
    sid=create_store(user_a);approve_store(owner,sid)
    assert owner.post(f'/api/m/marketplace/admin/stores/{sid}/suspend').status_code==200
    assert user_a.post(f'/api/m/marketplace/stores/{sid}/submit').status_code==409

