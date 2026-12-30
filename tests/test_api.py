import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from swmc import api, catalog, db, premium


class ApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conn = db.connect(os.path.join(tmp.name, "a.db"))
        self.addCleanup(self.conn.close)
        db.migrate(self.conn)
        folder = catalog.add_folder(self.conn, 1, "داخلی")
        self.rid = catalog.add_resource(self.conn, 1, folder, "قلب", "h.pdf")
        catalog.set_rights(self.conn, 1, self.rid, "open_license")
        catalog.set_publish(self.conn, 1, self.rid, "published")
        with self.conn:
            self.conn.execute("INSERT INTO users(user_id) VALUES(5)")
            self.conn.execute("INSERT INTO archive_objects(resource_id,role,chat_id,message_id,status) "
                              "VALUES(?,'primary',-1,9,'verified')", (self.rid,))
        self.uid = self.conn.execute("SELECT uuid FROM resources").fetchone()[0]
        self.sent = []
        self.api = api.Api(self.conn, lambda *a: self.sent.append(a))
        self.reader = "Bearer " + api.add_client(self.conn, 1, "r")[1]
        self.cid, key = api.add_client(self.conn, 1, "d", ("read", "deliver"))
        self.sender = "Bearer " + key

    def deliver(self, auth, user=5):
        return self.api.handle("POST", f"/api/v1/resources/{self.uid}/deliveries", auth,
                               json.dumps({"user_id": user}).encode())[0]

    def test_auth_scope_and_entitlement(self):
        self.assertEqual(self.api.handle("GET", "/api/v1/resources", "Bearer x")[0], 401)
        self.assertEqual(self.deliver(self.reader), 403)
        self.assertEqual(self.deliver(self.sender, user=6), 409)
        catalog.set_premium(self.conn, 1, self.rid, True)
        self.assertEqual(self.deliver(self.sender), 403)
        self.assertEqual(self.sent, [])
        premium.grant(self.conn, 1, 5, 1)
        self.assertEqual(self.deliver(self.sender), 200)
        self.assertEqual(self.sent, [(5, -1, 9, "قلب")])
        api.revoke(self.conn, 1, self.cid)
        self.assertEqual(self.deliver(self.sender), 401)

    def test_search_and_hidden_resources(self):
        code, data = self.api.handle("GET", "/api/v1/resources?q=%D9%82%D9%84%D8%A8&kind=pdf", self.reader)
        self.assertEqual((code, data["items"][0]["id"], data["has_more"]), (200, self.uid, False))
        self.assertEqual(self.api.handle("GET", "/api/v1/resources?page=-1", self.reader)[0], 400)
        catalog.set_publish(self.conn, 1, self.rid, "withdrawn")
        self.assertEqual(self.api.handle("GET", "/api/v1/resources", self.reader)[1]["items"], [])
        self.assertEqual(self.api.handle("GET", f"/api/v1/resources/{self.uid}", self.reader)[0], 404)
        self.assertEqual(self.deliver(self.sender), 404)

    def test_over_real_http(self):
        httpd = api.server(self.api, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f"http://127.0.0.1:{httpd.server_port}/api/v1"
        request = urllib.request.Request(base + "/catalog/folders", headers={"Authorization": self.reader})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request) as response:
            self.assertEqual(json.load(response)["items"][0]["title"], "داخلی")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(base + "/resources")
        self.assertEqual(caught.exception.code, 401)
