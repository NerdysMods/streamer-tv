"""A stand-in for Plex and plex.tv: signing in, the list of tuners, switching channels on and reading the guide."""
import json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit


class Plex:
    def __init__(self, device="ABCD1234", key="the-key"):
        self.device, self.key, self.approved, self.on, self.calls, self.added = device, key, False, {}, [], True
        self.tuners, self.offers, self.looks = 3, 3, True  # streams it knows of, and would find if it looked again
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def out(self, code, j=None):
                b = json.dumps(j).encode() if j is not None else b""
                self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def any(self):
                u = urlsplit(self.path); q = dict(parse_qsl(u.query))
                me.calls.append((self.command, u.path))
                if u.path == "/pins" and self.command == "POST":
                    return self.out(201, {"id": 77, "code": "abc", "authToken": None})
                if u.path == "/pins/77":
                    return self.out(200, {"id": 77, "authToken": me.key if me.approved else None})
                if u.path == "/identity":
                    return self.out(200, {"MediaContainer": {"machineIdentifier": "abcdefabcdef"}})
                if self.headers.get("X-Plex-Token") != me.key:
                    return self.out(401)
                if u.path == "/livetv/dvrs":
                    d = {"key": "1", "deviceId": me.device, "uuid": "device://tv.plex.grabbers.hdhomerun/" + me.device, "tuners": str(me.tuners), "ChannelMapping": [{"channelKey": k, "deviceIdentifier": n, "enabled": "1", "lineupIdentifier": n} for n, k in me.on.items()]}
                    other = {"key": "9", "deviceId": "FFFF0000", "uuid": "device://x/FFFF0000", "ChannelMapping": []}
                    return self.out(200, {"MediaContainer": {"Dvr": [{"key": "5", "Device": [other]}] + ([{"key": "2", "Device": [d]}] if me.added else [])}})
                if u.path == "/media/grabbers/devices/discover" and self.command == "POST":
                    me.tuners = me.offers
                    return self.out(200 if me.looks else 500, {})
                if u.path == "/media/grabbers/devices/1/channelmap" and self.command == "PUT":
                    on = [n for n in q.get("channelsEnabled", "").split(",") if n]
                    me.on = {n: q["channelMappingByKey[%s]" % n] for n in on if q.get("channelMapping[%s]" % n) == n and "channelMappingByKey[%s]" % n in q}
                    return self.out(200)
                if u.path == "/livetv/dvrs/2/reloadGuide" and self.command == "POST":
                    return self.out(200)
                self.out(404)
            do_GET = do_POST = do_PUT = any
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown(); self.server.server_close()

    def count(self, method, end):
        return sum(m == method and p.endswith(end) for m, p in self.calls)
