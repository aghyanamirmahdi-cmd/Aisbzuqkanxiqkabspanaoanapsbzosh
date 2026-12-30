"""پاسخ سلامت برای سرویس وب (Render) و پینگ بیدارنگه‌دارنده. هیچ داده‌ای برنمی‌گرداند."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Health(BaseHTTPRequestHandler):
    timeout = 10

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()

    def do_GET(self):
        self.do_HEAD()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def health_server(port) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", port), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
