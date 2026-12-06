from pathlib import Path

STATIC = Path(__file__).parent.parent / "app" / "static"


def test_manifest_is_installable(new_client):
    c = new_client().c
    r = c.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    assert m["display"] == "standalone" and m["start_url"] == "/" and m["lang"] == "fa" and m["dir"] == "rtl"
    sizes = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= sizes and any(i["purpose"] == "maskable" for i in m["icons"])
    for icon in m["icons"]:
        assert c.get(icon["src"]).status_code == 200


def test_service_worker_scope_and_safety(new_client):
    r = new_client().c.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["service-worker-allowed"] == "/" and "no-cache" in r.headers["cache-control"]
    body = r.text
    assert "/api" not in body.replace("هیچ درخواست /api", "")  # هیچ مسیر API کش نمی‌شود
    assert "req.method !== 'GET'" in body


def test_index_links_manifest_and_registers_sw(new_client):
    html = new_client().c.get("/").text
    assert 'rel="manifest"' in html and "/static/pwa.js" in html and 'name="theme-color"' in html
    assert "register('/sw.js'" in (STATIC / "pwa.js").read_text(encoding="utf-8")
