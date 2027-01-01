"""The web server: what Plex talks to, and the page where you add streamers."""
import json, os, re, secrets, threading, time
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from . import __version__, auth, guide, play, plex, screens, sites, store, watch

HERE = os.path.join(os.path.dirname(__file__), "static")
TYPES = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8", "svg": "image/svg+xml"}
CSP = "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"


class Bad(Exception):
    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


def address(v, what):
    v = str(v or "").strip().rstrip("/")[:300]
    if v and not re.match(r"https?://", v):
        v = "http://" + v
    if v and not re.fullmatch(r"https?://[\w.\-\[\]:]+(/[\w.\-/~%]*)?", v):
        raise Bad("That %s doesn't look right" % what)
    return v


def site_order(v):
    if not isinstance(v, list) or any(x not in store.SITES for x in v) or len(set(v)) != len(v):
        raise Bad("That site order doesn't look right")
    return v


def chat_look(v):
    """Where the chat sits and how it looks, kept inside the screen."""
    if not isinstance(v, dict):
        raise Bad("That chat layout doesn't look right")
    out = {**store.LOOK, **{k: v[k] for k in store.LOOK if k in v}}
    for k, (low, high) in {"mx": (0, 98), "my": (0, 98), "ms": (2, 20), "mo": (10, 100), "w": (10, 100), "h": (10, 100), "x": (0, 90), "y": (0, 90), "size": (50, 250), "back": (0, 100), "nudge": (-20, 30), "solid": (10, 100), "stay": (0, 600)}.items():
        if isinstance(out[k], bool) or not isinstance(out[k], (int, float)) or not low <= out[k] <= high:
            raise Bad("That chat layout doesn't look right")
        out[k] = round(out[k], 1)
    if out["from"] not in ("same", "all"):
        raise Bad("That chat layout doesn't look right")
    out["clean"] = out["clean"] is True
    out["x"], out["y"] = min(out["x"], 100 - out["w"]), min(out["y"], 100 - out["h"])
    return out


def shots(pic):
    """The addresses to try for a picture from guide.shows(), best first. YouTube doesn't have the big one for every video."""
    if isinstance(pic, tuple):
        return ["https://i.ytimg.com/vi/%s/%s%s.jpg" % (pic[1], size, "_live" if pic[0] == "live" else "") for size in ("maxresdefault", "mqdefault")]
    return [pic] if pic else []


class App:
    def __init__(self, config, live, plans, player, sessions):
        self.config, self.watch, self.plans, self.player, self.sessions = config, live, plans, player, sessions
        self.files = {n: (open(os.path.join(HERE, n), "rb").read(), TYPES[n.rsplit(".", 1)[-1]]) for n in os.listdir(HERE) if n.rsplit(".", 1)[-1] in TYPES}
        self.seen_plex, self.pin, self.soon = 0, None, None

    def data(self):
        c, chans = self.config.get(), []
        for x in sorted(c["channels"], key=lambda x: x["num"]):
            now = [s for s in guide.shows(self.config, self.watch, self.plans, x) if s[0] <= time.time() < s[1]] if x["on"] else []
            on = self.watch.state(x["id"])
            order = self.config.usual(x, "order")
            mine = self.plans.items(x) if x["on"] and self.plans.wanted(x) else []
            chans.append({**x, "live": {s: v for s, v in on.items() if v}, "best": next((s for s in order if on.get(s)), ""), "checked": self.watch.known(x["id"]),
                          "now": now[0][2] if now else "", "shots": shots(now[0][6]) if now else [], "waits": next((i["waits"] for i in mine if "waits" in i), None), "old": bool(mine and mine[0].get("old")), "picked": self.plans.picked(x), "problems": self.watch.problems(x["id"])})
        return {"version": __version__, "now": time.time(), "channels": chans, "watching": self.player.list(), "seen_plex": self.seen_plex, "missing": play.tools(), "pushed": self.watch.sent, "stale": c["plex_stale"],
                "settings": {"order": c["order"], "quality": c["quality"], "offline": c["offline"], "sponsors": c["sponsors"], "posters": c["posters"], "resume": c["resume"], "parts": c["parts"], "max": c["max"], "chat": c["chat"], "mark": c["mark"], "look": c["look"], "plex": {"url": plex.base(c), "set": bool(c["plex"]["token"])},
                             "ntfy": {"on": c["ntfy"]["on"], "url": c["ntfy"]["url"], "set": bool(c["ntfy"]["token"])}}}

    def find(self, text):
        """Looks a name up on every site. A link gives exactly that channel, plus likely matches on the other sites."""
        try:
            site, ref = sites.read_link(str(text or "")[:300])
        except ValueError as e:
            raise Bad(str(e)) from None
        out, sure = {s: [] for s in store.SITES}, None
        if site:
            try:
                sure = sites.look(site, ref)
            except sites.NotFound:
                raise Bad("There's no such channel on " + store.NAMES[site]) from None
            except Exception as e:
                print("find:", site, ref, repr(e)[:200], flush=True)
                raise Bad("%s didn't answer. Try again in a minute" % store.NAMES[site], 502) from None
            out[site] = [{**sure, "same": True}]
            ref = sure["handle"].lstrip("@") or sure["name"] if site == "youtube" else sure["name"]
        failed = []

        def ask(s):
            try:
                l = sites.search(s, ref)
                if sure and sites.plain(sure["name"]) != sites.plain(ref) and not any(x["same"] for x in l):
                    l = sites.search(s, sure["name"]) or l
                return s, l
            except Exception as e:
                print("find:", s, repr(e)[:200], flush=True)
                failed.append(s)
                return s, []
        with ThreadPoolExecutor(3) as pool:
            out.update(dict(pool.map(ask, [s for s in store.SITES if s != site])))
        if not any(out.values()):
            raise Bad("Nobody like that on Twitch, Kick or YouTube. Check the spelling, or paste a link" if not failed else "Some sites didn't answer. Try again in a minute")
        # what to tick to begin with: the best one on each site, if the name is the same and it isn't somebody's empty copy
        pick = {}
        for s, l in out.items():
            best = next((x for x in l if x["same"]), None)
            if best and (s == site or best["verified"] or best["fans"] >= 1000):
                pick[s] = best["id"]
        if not pick:
            s, x = max(((s, l[0]) for s, l in out.items() if l), key=lambda v: (v[1]["verified"], v[1]["fans"]))
            pick[s] = x["id"]
        return {"found": out, "pick": pick, "sure": site or "", "failed": [store.NAMES[s] for s in failed]}

    def save_channel(self, b):
        c = self.config.get()
        old = next((x for x in c["channels"] if x["id"] == b.get("id")), None)
        if b.get("id") and not old:
            raise Bad("That streamer isn't in the list anymore")
        if not old and len(c["channels"]) >= 200:
            raise Bad("That's a lot of streamers. 200 is the most")
        n = {**store.CHANNEL, **(old or {"id": secrets.token_hex(4)})}
        for k in store.CHANNEL:
            if k in b and k not in ("id", "slot"):
                n[k] = b[k]
        n["name"] = re.sub(r"\s+", " ", str(n["name"])).strip()[:60]
        if not n["name"]:
            raise Bad("Give it a name")
        for k, want in (("youtube", r"(UC[\w-]{22})?"), ("extra", r"(UC[\w-]{22})?"), ("handle", r"(@[^\s/<>\"]{1,60})?"), ("extra_handle", r"(@[^\s/<>\"]{1,60})?"), ("twitch", r"\w{0,40}"), ("kick", r"[\w-]{0,40}"), ("image", r"(https://[^\s\"<>]{1,500})?")):
            if not isinstance(n[k], str) or not re.fullmatch(want, n[k]):
                raise Bad("That %s doesn't look right" % ("picture" if k == "image" else store.NAMES.get(k, "YouTube") + " channel"))
        if not (n["youtube"] or n["twitch"] or n["kick"]):
            raise Bad("Pick at least one site")
        used = {x["num"] for x in c["channels"] if x["id"] != n["id"]}
        if not n["num"]:
            n["num"] = next(i for i in range(101, 9999) if i not in used)
        if not isinstance(n["num"], int) or not 1 <= n["num"] <= 9999:
            raise Bad("The channel number has to be from 1 to 9999")
        if n["num"] in used:
            raise Bad("Channel %d is already taken" % n["num"])
        if n["order"] is not None:
            site_order(n["order"])
        if n["quality"] is not None and n["quality"] not in store.QUALITY or n["offline"] not in (None, "smart", "auto", "first", "screen", "streams", "videos", "extra"):
            raise Bad("That setting doesn't look right")
        n["look"] = None if n["look"] is None else chat_look(n["look"])
        n["extra_name"] = str(n["extra_name"])[:60]
        if n["offline"] == "extra" and not n["extra"]:
            raise Bad("Pick the other channel to play while they're offline")
        for k in ("chat", "mark", "resume", "parts"):
            n[k] = n[k] if n[k] is None or k == "resume" and n[k] == "random" else n[k] is True
        n["verified"] = n["verified"] is True
        n["notify"], n["on"] = bool(n["notify"]), bool(n["on"])
        n["slot"] = n["slot"] or n["id"]
        c["channels"] = [n if x["id"] == n["id"] else x for x in c["channels"]] + ([] if old else [n])
        self.config.update(channels=c["channels"])
        if not old or any(old[k] != n[k] for k in ("num", "on", "name", "image")):
            self.tell_plex_soon()
        threading.Thread(target=self._after, args=(n,), daemon=True).start()
        return n["id"]

    def arrange(self, ids):
        """Put the streamers in this order. The numbers stay, and so does what Plex knows about each number."""
        with store.LOCK:
            l = {x["id"]: x for x in self.config.get()["channels"]}
            if not isinstance(ids, list) or len(ids) != len(l) or not all(isinstance(i, str) for i in ids) or set(ids) != set(l):
                raise Bad("The list changed in the meantime. Try again")
            places = sorted((x["num"], x["slot"]) for x in l.values())
            self.config.update(channels=[{**l[i], "num": n, "slot": s} for i, (n, s) in zip(ids, places)])
        return self.tell_plex()

    def meet(self, ip):
        c = self.config.get()
        c["plex"]["url"], c["plex_at"] = "", ip
        if plex.find(c):
            self.config.update(plex_at=ip)

    def tell_plex(self):
        """Channels were added, moved or removed. Update Plex right away if it's connected, or remember that it has to be done."""
        self.config.update(plex_stale=True)
        c = self.config.get()
        if not c["plex"]["token"]:
            return {"done": False, "link": plex.find(c)}
        self.watch.push()
        sent = self.watch.sent or {"ok": False, "err": "Connect Plex again"}
        return {"done": sent["ok"], "err": sent["err"], "link": ""}

    def tell_plex_soon(self):
        """The same, a few seconds after the last change."""
        self.config.update(plex_stale=True)
        if self.soon:
            self.soon.cancel()
        self.soon = threading.Timer(4, self.tell_plex)
        self.soon.daemon = True
        self.soon.start()

    def plex_connect(self, b):
        c = self.config.get()
        c["plex"]["url"] = address(b.get("url"), "Plex address") or plex.base(c)
        if not c["plex"]["url"]:
            raise Bad("Type your Plex address first, like http://192.168.1.20:32400")
        if not plex.find({**c, "plex_at": ""}):
            raise Bad("Can't find Plex at %s" % c["plex"]["url"])
        try:
            pin, code, url = plex.start(c)
        except ValueError as e:
            raise Bad(str(e)) from None
        self.pin = (pin, code, c["plex"]["url"])
        return {"url": url}

    def plex_check(self):
        if not self.pin:
            raise Bad("Press Connect Plex again")
        c, (pin, code, url) = self.config.get(), self.pin
        try:
            token = plex.claimed(c, pin, code)
            if not token:
                return {"state": "waiting"}
            self.pin, c["plex"] = None, {"url": url, "token": token}
            plex.ask(c, "GET", "/livetv/dvrs")
        except ValueError as e:
            self.pin = None
            raise Bad(str(e)) from None
        self.config.update(plex=c["plex"])
        return {"state": "done", **self.tell_plex()}

    def _after(self, n):
        self.watch.check_now(n["id"], age=0 if not self.watch.known(n["id"]) else 15)
        if self.plans.wanted(n):
            self.plans.refresh(n)
        screens.picture(n["image"])
        self.watch.changed.set()

    def save_settings(self, b):
        c, new = self.config.get(), {}
        if "order" in b:
            new["order"] = site_order(b["order"])
            if len(new["order"]) != len(store.SITES):
                raise Bad("That site order doesn't look right")
        if "quality" in b:
            if b["quality"] not in store.QUALITY:
                raise Bad("Pick a quality from the list")
            new["quality"] = b["quality"]
        if "offline" in b:
            if b["offline"] not in ("smart", "auto", "first", "screen", "streams", "videos"):
                raise Bad("Pick one from the list")
            new["offline"] = b["offline"]
        if "sponsors" in b:
            new["sponsors"] = b["sponsors"] is True
        if "posters" in b:
            new["posters"] = b["posters"] is True
            if new["posters"] != c["posters"]:
                self.watch.changed.set()
        for k in ("chat", "mark", "resume", "parts"):
            if k in b:
                new[k] = "random" if k == "resume" and b[k] == "random" else b[k] is True
        if "look" in b:
            new["look"] = chat_look(b["look"])
        if "max" in b:
            if not isinstance(b["max"], int) or not 1 <= b["max"] <= 20:
                raise Bad("Pick a number from 1 to 20")
            new["max"] = b["max"]
        for k in ("plex", "ntfy"):
            if isinstance(b.get(k), dict):
                v = {**c[k], "url": address(b[k].get("url", c[k]["url"]), "Plex address" if k == "plex" else "ntfy address")}
                if b[k].get("token"):
                    v["token"] = str(b[k]["token"]).strip()[:200]
                if b[k].get("forget") or not v["url"]:
                    v["token"] = ""
                if k == "ntfy":
                    v["on"] = bool(b[k].get("on", v["on"])) and bool(v["url"])
                elif v["token"]:
                    try:
                        plex.ask({**c, "plex": v}, "GET", "/livetv/dvrs")
                    except ValueError as e:
                        raise Bad(str(e)) from None
                new[k] = v
        self.config.update(**new)
        self.watch.changed.set()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "StreamerTV", ""
    timeout = 60

    @property
    def app(self):
        return self.server.app

    def log_message(self, *a):
        pass

    def base(self):
        h = self.headers.get("Host", "")
        return "http://" + (h if re.fullmatch(r"[\w.\-\[\]:]+", h) else "%s:%d" % self.connection.getsockname()[:2])

    def token(self):
        try:
            m = SimpleCookie(self.headers.get("Cookie", "")).get("stv")
            return m.value if m else ""
        except Exception:
            return ""

    def signed_in(self):
        return self.app.sessions.ok(self.token())

    def reply(self, status, body, ctype="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store" if ctype == "application/json" else "no-cache"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", CSP), *extra):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def cookie(self, value, age):
        safe = "; Secure" if self.headers.get("X-Forwarded-Proto", "") == "https" else ""
        return [("Set-Cookie", "stv=%s; Path=/%s; HttpOnly; SameSite=Lax%s" % (value, "" if age is None else "; Max-Age=%d" % age, safe))]

    def renewed(self):
        t = self.token()
        return self.cookie(t, self.app.sessions.age("always")) if self.app.sessions.renew(t) else ()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        p, a = urlsplit(self.path).path, self.app
        try:
            if p == "/healthz":
                return self.reply(200, {"ok": True})
            if p in ("/", "/index.html"):
                return self.reply(200, *a.files["index.html"])
            if p.startswith("/static/") and p[8:] in a.files:
                return self.reply(200, *a.files[p[8:]])
            # For Plex. These are open, because Plex can't sign in
            if p in ("/discover.json", "/lineup.json", "/guide.xml") or p.startswith("/watch/"):
                self.from_plex()
            if p == "/discover.json":
                a.seen_plex = time.time()
                b = self.base()
                return self.reply(200, {"FriendlyName": "Streamer TV", "Manufacturer": "Silicondust", "ModelNumber": "HDTC-2US", "FirmwareName": "hdhomeruntc_atsc", "FirmwareVersion": "20150826", "DeviceID": a.config.d["device"],
                                        "DeviceAuth": "", "TunerCount": a.config.d["max"], "BaseURL": b, "LineupURL": b + "/lineup.json"})
            if p == "/lineup_status.json":
                return self.reply(200, {"ScanInProgress": 0, "ScanPossible": 1, "Source": "Cable", "SourceList": ["Cable"]})
            if p == "/lineup.json":
                a.seen_plex = time.time()
                return self.reply(200, guide.lineup(a.config, self.base()))
            if p == "/device.xml":
                return self.reply(200, ('<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><URLBase>%s</URLBase><specVersion><major>1</major><minor>0</minor></specVersion><device><deviceType>urn:schemas-upnp-org:device:MediaServer:1</deviceType>'
                                        '<friendlyName>Streamer TV</friendlyName><manufacturer>Silicondust</manufacturer><modelName>HDTC-2US</modelName><modelNumber>HDTC-2US</modelNumber><serialNumber>%s</serialNumber><UDN>uuid:%s</UDN></device></root>' % (self.base(), a.config.d["device"], a.config.d["device"])).encode(), "application/xml")
            if p == "/guide.xml":
                return self.reply(200, guide.xmltv(a.config, a.watch, a.plans, self.base()), "application/xml")
            m = re.fullmatch(r"/img/(\w+)\.jpg", p)
            if m:
                c = a.config.channel(m.group(1))
                b = c and screens.picture(c["image"])
                return self.reply(200, b, "image/jpeg") if b else self.reply(404, {"error": "No picture"})
            m = re.fullmatch(r"/watch/(\w+)", p)
            if m:
                return self.stream(m.group(1))
            if p == "/api/state":
                return self.reply(200, {"setup": bool(a.config.d["password"]), "in": self.signed_in()}, extra=self.renewed())
            if p.startswith("/api/"):
                if not self.signed_in():
                    return self.reply(401, {"error": "Please sign in"})
                if p == "/api/data":
                    return self.reply(200, a.data(), extra=self.renewed())
                if p == "/api/plex/where":
                    return self.reply(200, {"link": plex.find(a.config.get())})
                if p == "/api/devices":
                    return self.reply(200, {"count": a.sessions.count(), **a.sessions.get(self.token())})
            return self.reply(404, {"error": "Not found"})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            print("web:", p, repr(e)[:300], flush=True)
            self.close_connection = True
            try:
                self.reply(500, {"error": "Something went wrong (%s)" % type(e).__name__})
            except OSError:
                pass

    def from_plex(self):
        """Something read the channel list. If it's a Plex server, remember where it is."""
        ip = self.client_address[0]
        if "Mozilla" not in self.headers.get("User-Agent", "") and ip not in ("127.0.0.1", "::1", self.app.config.d["plex_at"]):
            threading.Thread(target=self.app.meet, args=(ip,), daemon=True).start()

    def stream(self, slot):
        a, c = self.app, self.app.config.place(slot)
        if not c or not c["on"]:
            return self.reply(404, {"error": "No such channel"})
        self.close_connection = True
        go = self.command != "HEAD"
        s = a.player.open(c, self.wfile.write, self.client_address[0]) if go else None
        if go and not s:
            return self.reply(503, {"error": "All streams are in use"}, extra=[("X-HDHomeRun-Error", "805 All Tuners In Use")])
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if go:
                self.wfile.flush()
                self.connection.settimeout(45)  # Plex pauses reading for a while sometimes
                print("start:", c["name"], "for", self.client_address[0], flush=True)
                s.run()
        except (play.Gone, OSError):
            pass
        finally:
            if s:
                a.player.close(s)
                print("stop:", c["name"], "after %d s" % (time.time() - s.t0), flush=True)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200_000:
            self.close_connection = True
            raise Bad("That's too much", 413)
        try:
            b = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            raise Bad("That request didn't make sense") from None
        if not isinstance(b, dict):
            raise Bad("That request didn't make sense")
        return b

    @staticmethod
    def new_password(v):
        if not isinstance(v, str) or len(v) < 8:
            raise Bad("Use at least 8 characters")
        if len(v) > 200:
            raise Bad("That's too long")
        return v

    def do_POST(self):
        p, a, ip = urlsplit(self.path).path, self.app, self.client_address[0]
        try:
            b = {} if p == "/lineup.post" else self.body()
            if p == "/lineup.post":  # Plex presses "scan" here, and there's nothing to scan
                self.close_connection = True
                return self.reply(200, {})
            if self.headers.get("X-Dash") != "1":  # other websites can't add this header, so they can't press our buttons
                raise Bad("That request didn't come from this page", 403)
            if p == "/api/setup":
                if a.config.d["password"]:
                    raise Bad("There's already a password", 403)
                a.config.update(password=auth.make_hash(self.new_password(b.get("password"))))
                return self.reply(200, {"ok": True}, extra=self.cookie(*a.sessions.new(b.get("keep"))))
            if p == "/api/login":
                if a.sessions.locked(ip):
                    raise Bad("Too many tries. Wait five minutes and try again", 429)
                if not auth.check_hash(str(b.get("password", ""))[:200], a.config.d["password"]):
                    a.sessions.failed(ip)
                    raise Bad("That password isn't right", 401)
                return self.reply(200, {"ok": True}, extra=self.cookie(*a.sessions.new(b.get("keep"))))
            if not self.signed_in():
                raise Bad("Please sign in", 401)
            if p == "/api/logout":
                a.sessions.drop(None if b.get("all") is True else self.token())
                return self.reply(200, {"ok": True}, extra=self.cookie("", 0))
            if p == "/api/password":
                if not auth.check_hash(str(b.get("old", ""))[:200], a.config.d["password"]):
                    raise Bad("Your current password isn't right")
                a.config.update(password=auth.make_hash(self.new_password(b.get("password"))))
                keep = (a.sessions.get(self.token()) or {}).get("keep")
                a.sessions.drop()
                return self.reply(200, {"ok": True}, extra=self.cookie(*a.sessions.new(keep)))
            if p == "/api/find":
                return self.reply(200, a.find(b.get("text")))
            if p == "/api/channel":
                return self.reply(200, {"id": a.save_channel(b)})
            if p == "/api/plex/connect":
                return self.reply(200, a.plex_connect(b))
            if p == "/api/plex/check":
                return self.reply(200, a.plex_check())
            if p == "/api/plex/did":
                a.config.update(plex_stale=False)
                return self.reply(200, {"ok": True})
            if p == "/api/arrange":
                return self.reply(200, a.arrange(b.get("ids")))
            if p == "/api/remove":
                a.config.update(channels=[c for c in a.config.get()["channels"] if c["id"] != b.get("id")])
                a.tell_plex_soon()
                a.watch.changed.set()
                return self.reply(200, {"ok": True})
            if p == "/api/settings":
                a.save_settings(b)
                return self.reply(200, {"ok": True})
            if p == "/api/stop":
                a.player.stop(str(b.get("id")))
                return self.reply(200, {"ok": True})
            if p == "/api/ntfy/test":
                c = a.config.get()
                if not c["ntfy"]["url"]:
                    raise Bad("Save an ntfy address first")
                try:
                    watch.send(c, "Test from Streamer TV", "Alerts are working. This is only a test.")
                except ValueError as e:
                    raise Bad(str(e)) from None
                except Exception:
                    raise Bad("Can't reach ntfy at that address") from None
                return self.reply(200, {"ok": True})
            if p == "/api/plex/reload":
                if not a.config.d["plex"]["token"]:
                    raise Bad("Connect Plex first")
                r = a.tell_plex()
                if not r["done"]:
                    raise Bad(r["err"] or "That didn't work")
                return self.reply(200, r)
            return self.reply(404, {"error": "Not found"})
        except Bad as e:
            self.reply(e.status, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            print("web:", p, repr(e)[:300], flush=True)
            self.reply(500, {"error": "Something went wrong (%s)" % type(e).__name__})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client):  # somebody hung up, which happens all day and is not worth a page of log
        pass


def serve(app, port):
    s = Server(("", port), Handler)
    s.app = app
    return s
