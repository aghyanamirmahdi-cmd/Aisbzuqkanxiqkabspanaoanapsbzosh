"""ساخت سند اجرای ایزولهٔ بازی‌ها + SDK مشترک چرخهٔ عمر (کانال games-v1).

SDK درون iframe (sandbox بدون allow-same-origin) اجرا می‌شود و فقط با postMessage
و nonce با والد صحبت می‌کند. چرخهٔ عمر: init ← (pause ⇄ resume) ← finish | destroy.
«Restart» در سطح پلتفرم یعنی ترک Session فعلی و شروع Session جدید (iframe تازه)؛
بنابراین آمار هر دور جداگانه و درست ثبت می‌شود.
"""
from __future__ import annotations

import html
import json
import secrets
from fastapi.responses import HTMLResponse
from .registry import GameEngine

SDK_SCRIPT = r"""
(() => {
  const cfg = (() => { try { return JSON.parse(document.body.dataset.config || '{}'); } catch (e) { return {}; } })();
  let nonce = null, impl = null, state = 'idle';
  const send = (type, extra = {}) => {
    if (!nonce) return;
    parent.postMessage({channel: 'games-v1', nonce, type, ...extra}, '*');
  };
  const fail = (err) => send('game:error', {message: String((err && err.message) || err).slice(0, 200)});
  const call = (name, ...args) => { try { if (impl && typeof impl[name] === 'function') impl[name](...args); } catch (err) { fail(err); } };
  window.GameSDK = Object.freeze({
    config: cfg,
    register(next) { if (!impl && next && typeof next === 'object') impl = next; },
    ready() { send('game:ready'); },
    finish(report) {
      if (state !== 'running') return;
      state = 'finished';
      send('game:finish', {report: report && typeof report === 'object' ? report : null});
    },
    error: fail,
    get state() { return state; },
  });
  addEventListener('message', event => {
    if (event.source !== parent || !event.data || event.data.channel !== 'games-v1') return;
    const data = event.data;
    if (!nonce) {
      if (data.type === 'game:init' && typeof data.nonce === 'string' && data.nonce.length >= 16) {
        nonce = data.nonce; state = 'running'; call('init', cfg);
      }
      return;
    }
    if (data.nonce !== nonce) return;
    if (data.type === 'game:pause' && state === 'running') {
      state = 'paused'; document.documentElement.dataset.paused = '1'; call('pause');
    } else if (data.type === 'game:resume' && state === 'paused') {
      state = 'running'; delete document.documentElement.dataset.paused; call('resume');
    } else if (data.type === 'game:destroy' && state !== 'destroyed') {
      state = 'destroyed'; call('destroy');
    }
  });
})();
"""

BASE_CSS = """
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;font-family:system-ui,sans-serif;background:#101827;color:#fff}
body{display:grid;place-items:center;padding:12px}
html[data-paused] body::after{content:'متوقف شد';position:fixed;inset:0;display:grid;place-items:center;background:rgba(0,0,0,.72);font-size:28px;font-weight:700;z-index:10}
"""


def render_runtime(engine: GameEngine, config: dict) -> HTMLResponse:
    nonce = secrets.token_urlsafe(18)
    # فقط بازی‌های دارای تصویر سفارشی اجازهٔ بارگذاری تصویر از همین سرور (آدرس امضاشده) را دارند.
    img_src = "img-src data: 'self'" if engine.asset_slots else "img-src data:"
    cfg = html.escape(json.dumps(config, ensure_ascii=False, separators=(",", ":")), quote=True)
    page = f"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>اجرای بازی</title><style nonce="{nonce}">{BASE_CSS}{engine.runtime_css}</style></head>
<body data-config="{cfg}">{engine.runtime_body}
<script nonce="{nonce}">{SDK_SCRIPT}</script>
<script nonce="{nonce}">{engine.runtime_script}</script></body></html>"""
    return HTMLResponse(page, headers={
        "Content-Security-Policy": (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                                    f"{img_src}; connect-src 'none'; frame-ancestors 'self'; "
                                    "base-uri 'none'; form-action 'none'"),
        "X-Frame-Options": "SAMEORIGIN", "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store", "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    })
