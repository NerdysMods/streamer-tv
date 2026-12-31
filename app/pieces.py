"""YouTube sends a video at a crawl if you ask for all of it, and right away if you ask for a few megabytes at a time. ffmpeg can only do
the first, so it asks here, and this asks YouTube for one piece after another. Only this machine can reach it."""
import re, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import requests

FIRST, MOST = 700_000, 4_000_000   # bytes; YouTube slows down anything over 10 million
PATIENCE = 12                      # YouTube says no (403) for the first few seconds after it gave out an address
known, lock, state = {}, threading.Lock(), {}


def fits(url):
    return urlsplit(url).scheme == "https" and (urlsplit(url).hostname or "").endswith(".googlevideo.com")


def local(url):
    """The address ffmpeg should use for this video."""
    if not fits(url):
        return url
    with lock:
        if "port" not in state:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), Pieces)
            srv.daemon_threads = True
            state["web"] = requests.Session()
            state["web"].mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=20))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            state["port"] = srv.server_address[1]
        key = secrets.token_urlsafe(12)
        known[key] = url
        while len(known) > 200:
            known.pop(next(iter(known)))
    return "http://127.0.0.1:%d/%s" % (state["port"], key)


class Pieces(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, code, **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()

    def piece(self, url, at, size, begun):
        """(bytes, size of the whole video), or the code YouTube keeps giving."""
        stop, tries, code = time.time() + PATIENCE, 0, 502
        while True:
            try:
                r = state["web"].get(url, headers={"Range": "bytes=%d-%d" % (at, at + size - 1)}, timeout=10)
                code = r.status_code
                if code == 206:
                    return r.content, int(r.headers["Content-Range"].split("/")[1])
                if code not in (403, 429) and code < 500 or begun and code == 403:
                    return None, code
            except requests.RequestException:
                code = 502
            tries += 1
            if time.time() > stop or code != 403 and tries > 4:
                return None, code
            time.sleep(.4 if code == 403 else tries)

    def do_GET(self):
        url = known.get(self.path[1:])
        if not url:
            self.close_connection = True
            return self.answer(404, Content_Length=0)
        m = re.match(r"bytes=(\d+)-", self.headers.get("Range") or "")
        at, size, begun = int(m.group(1)) if m else 0, FIRST, False
        try:
            while True:
                b, total = self.piece(url, at, size, begun)
                if not b:
                    self.close_connection = True
                    if not begun:
                        if total == 200:  # it doesn't do pieces after all
                            return self.answer(302, Location=url, Content_Length=0)
                        self.answer(total if total and total >= 400 else 502, Content_Length=0)
                    return
                if not begun:
                    begun = True
                    self.answer(206, Content_Type="video/mp4", Accept_Ranges="bytes", Content_Length=total - at, Content_Range="bytes %d-%d/%d" % (at, total - 1, total))
                self.wfile.write(b)
                at, size = at + len(b), min(size * 2, MOST)
                if at >= total:
                    return
        except OSError:
            self.close_connection = True
