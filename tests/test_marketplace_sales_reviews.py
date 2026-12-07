"""تخفیف زمان‌دار + نظرات و امتیاز فروشگاه."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import SessionLocal, utcnow
from app.modules.impl.marketplace.models import OrderItem, Product
from tests.test_marketplace import create_product, create_store, approve_store, grant_vendor
from tests.test_marketplace_commerce import M, SHIP, follow, pay, publish, sandbox, setup_shop  # noqa: F401

PRICE = 12500  # create_product: تخفیف عادی ۲۵۰۰، موجودی ۵


def iso(dt):
    return dt.replace(microsecond=0).isoformat() + "Z"


def set_sale(pid, *, sale=5000, starts=None, ends=None):
    db = SessionLocal()
    try:
        p = db.get(Product, pid)
        p.sale_discount_minor, p.sale_starts_at, p.sale_ends_at = sale, starts, ends
        db.commit()
    finally:
        db.close()


def product_body(vendor, pid, **over):
    body = vendor.get(f'{M}/products/{pid}/mine').json()
    body.update(over)
    return body


def pub(client, pid):
    return client.get(f'{M}/products/{pid}').json()


# ───────────────────────── تخفیف زمان‌دار ─────────────────────────

def test_active_sale_beats_regular_discount_and_expires(owner, user_a, user_b):
    _, _, pid = setup_shop(owner, user_a)
    assert pub(user_b, pid)['final_price_minor'] == PRICE - 2500 and not pub(user_b, pid)['on_sale']
    set_sale(pid, sale=5000, ends=utcnow() + timedelta(hours=1))
    p = pub(user_b, pid)
    assert p['on_sale'] and p['discount_minor'] == 5000 and p['final_price_minor'] == PRICE - 5000
    assert p['sale_ends_at'].endswith('Z')
    assert user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 2}).json()['subtotal_minor'] == (PRICE - 5000) * 2
    # پایان تخفیف: بدون هیچ job، قیمت به حالت عادی برمی‌گردد
    set_sale(pid, sale=5000, ends=utcnow() - timedelta(seconds=1))
    p = pub(user_b, pid)
    assert not p['on_sale'] and p['final_price_minor'] == PRICE - 2500
    assert user_b.get(f'{M}/cart').json()['subtotal_minor'] == (PRICE - 2500) * 2


def test_sale_does_not_stack_and_smaller_sale_is_ignored(owner, user_a, user_b):
    _, _, pid = setup_shop(owner, user_a)
    set_sale(pid, sale=1000, ends=utcnow() + timedelta(hours=1))  # کمتر از تخفیف عادی ۲۵۰۰
    p = pub(user_b, pid)
    assert p['discount_minor'] == 2500 and not p['on_sale'] and p['sale_ends_at'] is None


def test_scheduled_sale_is_not_active_yet(owner, user_a, user_b):
    _, _, pid = setup_shop(owner, user_a)
    set_sale(pid, sale=5000, starts=utcnow() + timedelta(hours=1), ends=utcnow() + timedelta(hours=2))
    p = pub(user_b, pid)
    assert not p['on_sale'] and p['final_price_minor'] == PRICE - 2500 and p['upcoming_sale']['discount_minor'] == 5000


def test_sale_validation(owner, user_a):
    uid = grant_vendor(owner, user_a)
    sid = create_store(user_a); approve_store(owner, sid)
    pid = create_product(user_a, sid)
    now = utcnow()
    ok = dict(sale_discount_minor=4000, sale_ends_at=iso(now + timedelta(days=1)))
    bad = [dict(sale_discount_minor=PRICE + 1, sale_ends_at=iso(now + timedelta(days=1))),   # بیشتر از قیمت
           dict(sale_discount_minor=4000),                                                   # بدون پایان
           dict(sale_discount_minor=4000, sale_ends_at=iso(now - timedelta(hours=1))),       # پایان در گذشته
           dict(sale_discount_minor=4000, sale_starts_at=iso(now + timedelta(days=2)), sale_ends_at=iso(now + timedelta(days=1))),
           dict(sale_discount_minor=4000, sale_ends_at=iso(now + timedelta(days=400)))]      # بیش از یک سال
    for extra in bad:
        r = user_a.patch(f'{M}/products/{pid}', json=product_body(user_a, pid, **extra))
        assert r.status_code == 422, extra
    assert user_a.patch(f'{M}/products/{pid}', json=product_body(user_a, pid, **ok)).status_code == 200
    d = user_a.get(f'{M}/products/{pid}/mine').json()
    assert d['sale_discount_minor'] == 4000 and d['sale_state'] == 'active'
    # ایجاد محصول جدید با فروش ویژه هم همین قواعد را دارد
    body = dict(name='محصول ویژه', price_minor=9000, stock_qty=3, product_type='physical', **ok)
    assert user_a.post(f'{M}/stores/{sid}/products', json=body).status_code == 201
    body['sale_ends_at'] = iso(now - timedelta(hours=1))
    assert user_a.post(f'{M}/stores/{sid}/products', json=body).status_code == 422


def test_patch_without_sale_fields_keeps_sale_but_explicit_zero_clears(owner, user_a, user_b):
    _, _, pid = setup_shop(owner, user_a)
    set_sale(pid, sale=5000, ends=utcnow() + timedelta(hours=1))
    # کلاینت قدیمی که فیلدهای فروش ویژه را نمی‌فرستد
    legacy = dict(name='محصول آزمایشی', price_minor=PRICE, discount_minor=2500, stock_qty=5, product_type='physical')
    assert user_a.patch(f'{M}/products/{pid}', json=legacy).status_code == 200
    assert pub(user_b, pid)['on_sale']
    assert user_a.patch(f'{M}/products/{pid}', json={**legacy, 'sale_discount_minor': 0}).status_code == 200
    assert not pub(user_b, pid)['on_sale']
    assert user_a.get(f'{M}/products/{pid}/mine').json()['sale_ends_at'] is None


def test_listing_filters_and_sort_use_effective_price(owner, user_a, user_b):
    uid = grant_vendor(owner, user_a)
    sid = create_store(user_a); approve_store(owner, sid)
    cheap = create_product(user_a, sid, 'ارزان', 10000)    # نهایی ۷۵۰۰
    pricey = create_product(user_a, sid, 'گران', 20000)    # نهایی ۱۷۵۰۰
    publish(owner, cheap); publish(owner, pricey)
    set_sale(pricey, sale=15000, ends=utcnow() + timedelta(hours=1))  # نهایی ۵۰۰۰ → ارزان‌ترین
    names = lambda qs: [p['name'] for p in user_b.get(f'{M}/products?{qs}').json()]
    assert names('sort=price_asc') == ['گران', 'ارزان']
    assert names('on_sale=true') == ['گران']
    assert names('max_price=6000') == ['گران']
    assert names('min_price=6000') == ['ارزان']
    assert names('sort=discount')[0] == 'گران'


def test_checkout_snapshots_effective_discount(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    set_sale(pid, sale=5000, ends=utcnow() + timedelta(hours=1))
    info = pay(user_b, qty=2, pid=pid)
    assert info['amount_minor'] == (PRICE - 5000) * 2
    assert follow(user_b, info['redirect_url']).status_code == 303
    set_sale(pid, sale=5000, ends=utcnow() - timedelta(minutes=1))  # بعد از خرید تمام می‌شود؛ سفارش ثابت می‌ماند
    o = user_b.get(f'{M}/orders/mine').json()[0]
    assert o['total_minor'] == (PRICE - 5000) * 2
    db = SessionLocal()
    try:
        it = db.scalar(select(OrderItem).where(OrderItem.product_id == pid))
        assert it.unit_price_minor == PRICE and it.discount_minor == 5000 and it.line_total_minor == (PRICE - 5000) * 2
    finally:
        db.close()
    st = user_a.get(f'{M}/vendor/stats?days=30').json()
    assert st['discount_minor'] == 10000 and st['gross_minor'] == 15000


def test_checkout_after_sale_expiry_charges_regular_price(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    set_sale(pid, sale=5000, ends=utcnow() + timedelta(hours=1))
    assert user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 1}).status_code == 201
    set_sale(pid, sale=5000, ends=utcnow() - timedelta(seconds=1))  # بین سبد و پرداخت تمام شد
    r = user_b.post(f'{M}/checkout', json={"shipping": SHIP}).json()
    assert r['amount_minor'] == PRICE - 2500
    assert user_b.get(f'{M}/checkout/preview').json()['total_minor'] == PRICE - 2500


# ───────────────────────── نظرات و امتیاز ─────────────────────────

def buy(owner, vendor, buyer, ship=True):
    """خرید کامل یک محصول؛ ship=True یعنی فروشنده سفارش را ارسال می‌کند."""
    _, _, pid = setup_shop(owner, vendor)
    info = pay(buyer, qty=1, pid=pid)
    assert follow(buyer, info['redirect_url']).status_code == 303
    if ship:
        oid = vendor.get(f'{M}/vendor/orders').json()[0]['id']
        assert vendor.patch(f'{M}/vendor/orders/{oid}/status?status=processing').status_code == 200
        assert vendor.patch(f'{M}/vendor/orders/{oid}/shipping', json={"carrier": "پست", "tracking_code": "1", "status": "shipped"}).status_code == 200
    return pid


def rate(client, pid, rating=5, body='عالی بود'):
    return client.put(f'{M}/products/{pid}/reviews/mine', json={"rating": rating, "body": body})


def test_only_verified_buyers_can_review(owner, user_a, user_b, new_client, sandbox):
    pid = buy(owner, user_a, user_b, ship=False)
    d = user_b.get(f'{M}/products/{pid}/reviews').json()
    assert not d['can_review'] and 'ارسال' in d['cannot_review_reason']       # کالای فیزیکی تا ارسال نشده
    assert rate(user_b, pid).status_code == 403
    stranger = new_client(); assert stranger.register('c@example.com').status_code == 201
    assert rate(stranger, pid).status_code == 403
    assert 'خریداران' in stranger.get(f'{M}/products/{pid}/reviews').json()['cannot_review_reason']
    oid = user_a.get(f'{M}/vendor/orders').json()[0]['id']
    user_a.patch(f'{M}/vendor/orders/{oid}/status?status=processing')
    user_a.patch(f'{M}/vendor/orders/{oid}/shipping', json={"carrier": "پست", "tracking_code": "1", "status": "shipped"})
    assert user_b.get(f'{M}/products/{pid}/reviews').json()['can_review']
    assert rate(user_b, pid).status_code == 200


def test_unpaid_or_cancelled_order_cannot_review(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    info = pay(user_b, qty=1, pid=pid)                       # پرداخت‌نشده
    assert rate(user_b, pid).status_code == 403
    assert user_b.post(f"{M}/checkout/{info['checkout_id']}/cancel").status_code == 200
    assert rate(user_b, pid).status_code == 403


def test_rating_aggregate_upsert_and_validation(owner, user_a, user_b, sandbox):
    pid = buy(owner, user_a, user_b)
    assert pub(user_b, pid)['rating_avg'] is None and pub(user_b, pid)['rating_count'] == 0
    for bad in (0, 6, -1):
        assert rate(user_b, pid, bad).status_code == 422
    r = rate(user_b, pid, 4, '  خوب بود  ')
    assert r.status_code == 200 and r.json()['created'] and r.json()['rating_avg'] == 4.0
    assert rate(user_b, pid, 2, 'نظرم عوض شد').json()['created'] is False   # ویرایش، نه نظر دوم
    d = user_b.get(f'{M}/products/{pid}/reviews').json()
    assert d['summary']['count'] == 1 and d['summary']['avg'] == 2.0 and d['summary']['distribution']['2'] == 1
    assert d['items'][0]['mine'] and d['my_review']['body'] == 'نظرم عوض شد'
    assert pub(user_b, pid)['rating_avg'] == 2.0 and pub(user_b, pid)['rating_count'] == 1
    assert user_b.delete(f'{M}/products/{pid}/reviews/mine').status_code == 200
    assert pub(user_b, pid)['rating_count'] == 0
    assert user_b.delete(f'{M}/products/{pid}/reviews/mine').status_code == 404


def test_listing_sort_and_filter_by_rating(owner, user_a, user_b, sandbox):
    pid = buy(owner, user_a, user_b)
    sid = user_a.get(f'{M}/stores/mine').json()[0]['id']
    other = create_product(user_a, sid, 'بدون امتیاز', 5000); publish(owner, other)
    rate(user_b, pid, 5)
    assert [p['id'] for p in user_b.get(f'{M}/products?sort=rating').json()][0] == pid
    assert [p['id'] for p in user_b.get(f'{M}/products?min_rating=4').json()] == [pid]


def test_review_xss_is_stored_as_plain_text_and_length_capped(owner, user_a, user_b, sandbox):
    pid = buy(owner, user_a, user_b)
    assert rate(user_b, pid, 5, 'x' * 2001).status_code == 422
    assert rate(user_b, pid, 5, '<script>alert(1)</script>').status_code == 200
    assert user_b.get(f'{M}/products/{pid}/reviews').json()['items'][0]['body'] == '<script>alert(1)</script>'  # نمایش با textContent


def test_vendor_reply_permissions(owner, user_a, user_b, new_client, sandbox):
    pid = buy(owner, user_a, user_b)
    rate(user_b, pid, 3, 'متوسط')
    rid = user_a.get(f'{M}/vendor/reviews').json()[0]['id']
    other = new_client(); assert other.register('d@example.com').status_code == 201
    grant_vendor(owner, other)
    assert other.post(f'{M}/reviews/{rid}/reply', json={"text": "پاسخ غیرمجاز"}).status_code == 404   # فروشندهٔ دیگر
    assert other.get(f'{M}/vendor/reviews').json() == []
    assert user_b.post(f'{M}/reviews/{rid}/reply', json={"text": "من خریدارم"}).status_code == 403     # بدون مجوز فروشندگی
    assert user_a.post(f'{M}/reviews/{rid}/reply', json={"text": "ممنون از نظر شما"}).status_code == 200
    assert user_a.get(f'{M}/vendor/reviews?unanswered=true').json() == []
    assert user_b.get(f'{M}/products/{pid}/reviews').json()['items'][0]['vendor_reply'] == 'ممنون از نظر شما'
    assert user_a.delete(f'{M}/reviews/{rid}/reply').status_code == 200
    assert user_b.get(f'{M}/products/{pid}/reviews').json()['items'][0]['vendor_reply'] == ''


def test_owner_moderation_updates_aggregate_and_is_owner_only(owner, user_a, user_b, sandbox):
    pid = buy(owner, user_a, user_b)
    rate(user_b, pid, 1, 'توهین‌آمیز')
    rid = owner.get(f'{M}/admin/reviews').json()[0]['id']
    assert user_a.get(f'{M}/admin/reviews').status_code == 403
    assert user_a.post(f'{M}/admin/reviews/{rid}/moderate', json={"action": "hide"}).status_code == 403
    assert owner.post(f'{M}/admin/reviews/{rid}/moderate', json={"action": "hide", "reason": "نقض قوانین"}).status_code == 200
    d = user_b.get(f'{M}/products/{pid}/reviews').json()
    assert d['items'] == [] and d['summary']['count'] == 0 and pub(user_b, pid)['rating_count'] == 0
    assert d['my_review']['status'] == 'hidden'
    # ویرایش توسط نویسنده، نظر مخفی را دوباره منتشر نمی‌کند
    assert rate(user_b, pid, 5, 'اصلاح شد').status_code == 200
    assert pub(user_b, pid)['rating_count'] == 0
    assert owner.post(f'{M}/admin/reviews/{rid}/moderate', json={"action": "publish"}).status_code == 200
    assert pub(user_b, pid)['rating_count'] == 1 and pub(user_b, pid)['rating_avg'] == 5.0


def test_reviews_hidden_for_unpublished_product(owner, user_a, user_b, sandbox):
    pid = buy(owner, user_a, user_b)
    db = SessionLocal()
    try:
        db.get(Product, pid).status = 'archived'; db.commit()
    finally:
        db.close()
    assert user_b.get(f'{M}/products/{pid}/reviews').status_code == 404
    assert rate(user_b, pid).status_code == 404
