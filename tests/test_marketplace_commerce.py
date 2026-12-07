from urllib.parse import urlparse
import pytest
from sqlalchemy import select
from app.core.db import SessionLocal
from app.modules.impl.marketplace.models import Product, LedgerEntry
from tests.test_marketplace import grant_vendor, create_store, approve_store, create_product

M = '/api/m/marketplace'


@pytest.fixture()
def sandbox(monkeypatch):
    monkeypatch.setenv('MARKETPLACE_PAYMENT_PROVIDER', 'sandbox_test')


def publish(owner, pid):
    assert owner.post(f'{M}/admin/products/{pid}/review', json={"approve": True, "reason": ""}).status_code == 200


def setup_shop(owner, vendor, price=12500):
    uid = grant_vendor(owner, vendor)
    sid = create_store(vendor); approve_store(owner, sid)
    pid = create_product(vendor, sid, price=price); publish(owner, pid)
    return uid, sid, pid


SHIP = {"full_name": "خریدار", "phone": "09120000000", "city": "تهران", "address": "خیابان آزمایش"}


def pay(buyer, qty=2, pid=None):
    assert buyer.post(f'{M}/cart/items', json={"product_id": pid, "quantity": qty}).status_code == 201
    r = buyer.post(f'{M}/checkout', json={"shipping": SHIP})
    assert r.status_code == 200, r.text
    return r.json()


def follow(buyer, redirect_url):
    u = urlparse(redirect_url)
    return buyer.c.get(u.path + '?' + u.query, follow_redirects=False)


def stock(pid):
    db = SessionLocal()
    try: return db.get(Product, pid).stock_qty
    finally: db.close()


def test_checkout_closed_without_provider(owner, user_a, user_b):
    _, _, pid = setup_shop(owner, user_a)
    user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 1})
    assert user_b.post(f'{M}/checkout', json={}).status_code == 503
    assert stock(pid) == 5


def test_full_sale_flow_stats_and_ledger(owner, user_a, user_b, sandbox):
    uid, sid, pid = setup_shop(owner, user_a)
    owner.post(f'{M}/admin/commission-rules', json={"scope": "global", "rate_bps": 1000, "fixed_fee_minor": 0})
    info = pay(user_b, qty=2, pid=pid)
    assert stock(pid) == 3  # reserved
    r = follow(user_b, info['redirect_url'])
    assert r.status_code == 303
    orders = user_b.get(f'{M}/orders/mine').json()
    assert orders[0]['status'] == 'paid' and orders[0]['total_minor'] == 20000
    assert user_b.get(f'{M}/cart').json()['items'] == []
    # vendor stats
    st = user_a.get(f'{M}/vendor/stats?days=30').json()
    assert st['units'] == 2 and st['gross_minor'] == 20000 and st['commission_minor'] == 2000 and st['net_minor'] == 18000
    prod = user_a.get(f'{M}/vendor/stats/products').json()
    assert prod[0]['product_id'] == pid and prod[0]['units'] == 2 and prod[0]['customers'] == 1 and prod[0]['discount_minor'] == 5000
    assert user_a.get(f'{M}/vendor/finance').json()['balances']['IRR'] == 18000
    # replay of callback must not double count
    follow(user_b, info['redirect_url'])
    assert user_a.get(f'{M}/vendor/finance').json()['balances']['IRR'] == 18000
    assert user_a.get(f'{M}/vendor/stats').json()['units'] == 2
    # admin sees it
    adm = owner.get(f'{M}/admin/stats').json()
    assert adm['units'] == 2 and adm['vendors'][0]['vendor_id'] == uid
    assert owner.get(f'{M}/admin/stats/products?vendor_id={uid}').json()[0]['units'] == 2
    assert 'product_id' in owner.get(f'{M}/admin/stats/products.csv').text
    # vendor order flow
    vo = user_a.get(f'{M}/vendor/orders').json()
    assert vo[0]['status'] == 'paid'
    oid = vo[0]['id']
    assert user_a.patch(f'{M}/vendor/orders/{oid}/status?status=processing').status_code == 200
    assert user_a.patch(f'{M}/vendor/orders/{oid}/shipping', json={"carrier": "پست", "tracking_code": "123", "status": "shipped"}).status_code == 200
    assert user_a.patch(f'{M}/vendor/orders/{oid}/status?status=delivered').status_code == 200


def test_failed_payment_releases_stock(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    info = pay(user_b, qty=3, pid=pid)
    assert stock(pid) == 2
    r = follow(user_b, info['redirect_url'].replace('Status=OK', 'Status=NOK'))
    assert r.status_code == 303
    assert stock(pid) == 5
    assert user_b.get(f'{M}/orders/mine').json()[0]['status'] == 'cancelled'
    assert user_a.get(f'{M}/vendor/stats').json()['units'] == 0


def test_cancel_pending_checkout_releases_stock(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    info = pay(user_b, qty=1, pid=pid)
    assert user_b.post(f"{M}/checkout/{info['checkout_id']}/cancel").status_code == 200
    assert stock(pid) == 5
    assert user_b.post(f"{M}/checkout/{info['checkout_id']}/cancel").status_code == 409


def test_cannot_buy_more_than_stock_or_own_product(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    assert user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 9}).status_code == 409
    user_a.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 1})
    assert user_a.post(f'{M}/checkout', json={"shipping": SHIP}).status_code == 409


def test_physical_requires_address(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 1})
    assert user_b.post(f'{M}/checkout', json={}).status_code == 422
    assert stock(pid) == 5


def test_other_vendor_sees_no_stats_and_non_owner_blocked(owner, user_a, user_b, sandbox):
    _, _, pid = setup_shop(owner, user_a)
    grant_vendor(owner, user_b)
    assert user_b.get(f'{M}/vendor/stats').json()['units'] == 0
    assert user_b.get(f'{M}/admin/stats').status_code == 403
    assert user_a.get(f'{M}/admin/orders').status_code == 403
    assert user_b.get(f'{M}/vendor/stats/products/{pid}').status_code == 404


def test_auto_publish_and_price_edit_keeps_published(owner, user_a):
    grant_vendor(owner, user_a, auto_publish=True)
    sid = create_store(user_a); approve_store(owner, sid)
    pid = create_product(user_a, sid)
    assert user_a.get(f'{M}/products/{pid}/mine').json()['status'] == 'published'
    body = user_a.get(f'{M}/products/{pid}/mine').json()
    body.update(price_minor=20000, discount_minor=0, stock_qty=9)
    assert user_a.patch(f'{M}/products/{pid}', json=body).json()['status'] == 'published'


def test_price_edit_without_auto_publish_keeps_status_but_content_edit_rereviews(owner, user_a):
    _, _, pid = setup_shop(owner, user_a)
    body = user_a.get(f'{M}/products/{pid}/mine').json()
    body.update(price_minor=15000, discount_minor=1000)
    assert user_a.patch(f'{M}/products/{pid}', json=body).json()['status'] == 'published'
    body['description'] = 'متن جدید'
    assert user_a.patch(f'{M}/products/{pid}', json=body).json()['status'] == 'pending_review'


def test_digital_delivery_info_only_after_payment(owner, user_a, user_b, sandbox):
    grant_vendor(owner, user_a)
    sid = create_store(user_a); approve_store(owner, sid)
    r = user_a.post(f'{M}/stores/{sid}/products', json={"name": "دوره آموزشی", "price_minor": 50000, "discount_minor": 0, "stock_qty": 0, "product_type": "digital", "currency": "IRR", "delivery_info": "https://example.com/secret"})
    pid = r.json()['id']; publish(owner, pid)
    assert 'secret' not in str(user_b.get(f'{M}/products/{pid}').json())
    user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 1})
    info = user_b.post(f'{M}/checkout', json={}).json()
    oid = user_b.get(f'{M}/orders/mine').json()[0]['id']
    assert 'secret' not in user_b.get(f'{M}/orders/{oid}').text
    follow(user_b, info['redirect_url'])
    assert 'secret' in user_b.get(f'{M}/orders/{oid}').text


# ───────── کیف پول ─────────
CARD = {"enabled": True, "card_number": "6037-9911-2233-4455", "holder": "فروشگاه", "bank": "ملی", "note": "", "min_minor": 10000, "max_minor": 100000000}


def test_topup_requires_admin_approval_and_is_idempotent(owner, user_a):
    assert user_a.post(f'{M}/wallet/topups', json={"amount_minor": 50000, "tracking_ref": "123456"}).status_code == 409  # card not configured
    assert user_a.put(f'{M}/admin/wallet/settings', json=CARD).status_code == 403
    assert owner.put(f'{M}/admin/wallet/settings', json=CARD).status_code == 200
    w = user_a.get(f'{M}/wallet').json()
    assert w['card']['card_number'] == '6037991122334455' and w['balance_minor'] == 0
    assert user_a.post(f'{M}/wallet/topups', json={"amount_minor": 5, "tracking_ref": "123456"}).status_code == 422  # below min
    r = user_a.post(f'{M}/wallet/topups', json={"amount_minor": 50000, "tracking_ref": "123456", "payer_last4": "1234"})
    assert r.status_code == 201
    tid = r.json()['id']
    assert user_a.post(f'{M}/wallet/topups', json={"amount_minor": 50000, "tracking_ref": "123456"}).status_code == 409  # duplicate ref
    assert user_a.get(f'{M}/wallet').json()['balance_minor'] == 0  # not credited yet
    assert user_a.post(f'{M}/admin/wallet/topups/{tid}/decision', json={"action": "approve"}).status_code == 403
    assert owner.post(f'{M}/admin/wallet/topups/{tid}/decision', json={"action": "approve", "amount_minor": 45000}).status_code == 200
    assert user_a.get(f'{M}/wallet').json()['balance_minor'] == 45000
    assert owner.post(f'{M}/admin/wallet/topups/{tid}/decision', json={"action": "approve"}).status_code == 409
    assert user_a.get(f'{M}/wallet').json()['balance_minor'] == 45000


def test_rejected_topup_adds_nothing(owner, user_a):
    owner.put(f'{M}/admin/wallet/settings', json=CARD)
    tid = user_a.post(f'{M}/wallet/topups', json={"amount_minor": 20000, "tracking_ref": "999999"}).json()['id']
    assert owner.post(f'{M}/admin/wallet/topups/{tid}/decision', json={"action": "reject", "reason": "واریز نشده"}).status_code == 200
    assert user_a.get(f'{M}/wallet').json()['balance_minor'] == 0


def test_pay_order_from_wallet_without_gateway(owner, user_a, user_b):
    _, _, pid = setup_shop(owner, user_a)  # final price 10000
    user_b.post(f'{M}/cart/items', json={"product_id": pid, "quantity": 2})
    # insufficient balance -> nothing reserved
    assert user_b.post(f'{M}/checkout', json={"shipping": SHIP, "method": "wallet"}).status_code == 409
    assert stock(pid) == 5
    uid_b = user_b.get('/api/auth/me').json()['user']['id']
    assert owner.post(f'{M}/admin/wallet/adjust', json={"user_id": uid_b, "amount_minor": 30000, "reason": "تست"}).status_code == 200
    r = user_b.post(f'{M}/checkout', json={"shipping": SHIP, "method": "wallet"})
    assert r.status_code == 200 and r.json()['paid'] is True
    assert user_b.get(f'{M}/wallet').json()['balance_minor'] == 10000
    assert stock(pid) == 3
    assert user_b.get(f'{M}/orders/mine').json()[0]['status'] == 'paid'
    assert user_a.get(f'{M}/vendor/stats').json()['units'] == 2


def test_adjust_cannot_overdraw(owner, user_a):
    uid = user_a.get('/api/auth/me').json()['user']['id']
    assert owner.post(f'{M}/admin/wallet/adjust', json={"user_id": uid, "amount_minor": -1, "reason": "کسر"}).status_code == 409
