"""Keeps track of who is live, tells Plex and sends phone alerts."""
import json, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from . import guide, plex, sites, store

EVERY = {"twitch": 60, "kick": 60, "youtube": 150}
BACK = 600  # someone who drops out and returns within ten minutes isn't "live again"
PAGE = {"twitch": "https://www.twitch.tv/%s", "kick": "https://kick.com/%s", "youtube": "https://www.youtube.com/channel/%s/live"}


class Watch:
    def __init__(self, config, plans):
        self.config, self.plans = config, plans
        self.lock = threading.RLock()
        old = store.read_json("live.json", {})
        self.seen = old.get("seen", {})    # channel -> when it was last live, so a restart doesn't send alerts again
        self.idle = old.get("idle", [])    # channels that were offline at some point, so an alert means they really just started
        self.s = {}                         # channel -> site -> {"live", "at", "err", "tries"}
        self.pool = ThreadPoolExecutor(6)
        self.changed = threading.Event()
        self.last_push, self.sent = 0, None

    def state(self, cid):
        """{site: live info or None} for one channel"""
        with self.lock:
            return {k: v["live"] for k, v in self.s.get(cid, {}).items()}

    def problems(self, cid):
        with self.lock:
            return {k: v["err"] for k, v in self.s.get(cid, {}).items() if v.get("tries", 0) > 2}

    def known(self, cid):
        with self.lock:
            return bool(self.s.get(cid))

    def _set(self, c, site, live=None, err=""):
        now = time.time()
        with self.lock:
            e = self.s.setdefault(c["id"], {}).setdefault(site, {"live": None, "at": 0, "err": "", "tries": 0, "ref": ""})
            if e["ref"] != c[site]:
                e.update(live=None, tries=0, ref=c[site])
            was = e["live"]
            e["at"] = now
            if err:
                e["err"], e["tries"] = err, e["tries"] + 1
                if e["tries"] > 5:
                    e["live"] = None  # don't trust an old answer for long
            else:
                e.update(live=live, err="", tries=0)
            if (was or {}).get("title") != (e["live"] or {}).get("title") or bool(was) != bool(e["live"]):
                self.changed.set()
            return bool(live) and not was

    def _ask(self, c, site):
        try:
            if site == "twitch":
                r = sites.twitch([c["twitch"]]).get(c["twitch"])
                if not r:
                    raise sites.NotFound
            else:
                r = getattr(sites, site)(c[site])
            self.badge(c, r.get("verified"))
            return self._set(c, site, r["live"])
        except sites.NotFound:
            self._set(c, site, err="No such channel there anymore")
        except Exception as e:
            self._set(c, site, err=type(e).__name__ + ": " + str(e)[:120])
        return False

    def badge(self, c, yes):
        """Remember that a site says this is the real one."""
        if yes and not c.get("verified"):
            c["verified"] = True
            with store.LOCK:
                l = self.config.get()["channels"]
                for x in l:
                    if x["id"] == c["id"]:
                        x["verified"] = True
                self.config.update(channels=l)

    def _twitch(self, chans):
        try:
            r = sites.twitch([c["twitch"] for c in chans])
        except Exception as e:
            for c in chans:
                self._set(c, "twitch", err=type(e).__name__ + ": " + str(e)[:120])
            return
        for c in chans:
            u = r.get(c["twitch"])
            if not u:
                self._set(c, "twitch", err="No such channel there anymore")
            else:
                self.badge(c, u.get("verified"))
                if self._set(c, "twitch", u["live"]):
                    self.check_now(c["id"], skip="twitch")

    def check_now(self, cid, skip="", age=15):
        """Ask every site about one channel right away, unless that just happened."""
        c = self.config.channel(cid)
        if not c:
            return
        with self.lock:
            at = {k: v["at"] for k, v in self.s.get(cid, {}).items()}
        jobs = [self.pool.submit(self._ask, c, s) for s in store.SITES if c[s] and s != skip and time.time() - at.get(s, 0) > age]
        for j in jobs:
            try:
                j.result(12)
            except Exception:
                pass

    def _one(self, c, site):
        if self._ask(c, site):
            self.check_now(c["id"], skip=site)  # they often start on all sites at once

    def tick(self):
        now, chans = time.time(), [c for c in self.config.get()["channels"] if c["on"]]
        with self.lock:
            self.s = {k: v for k, v in self.s.items() if k in {c["id"] for c in chans}}
            due = lambda c, s: c[s] and (now - self.s.get(c["id"], {}).get(s, {}).get("at", 0) > EVERY[s] * (1 + min(4, self.s.get(c["id"], {}).get(s, {}).get("tries", 0))) or self.s.get(c["id"], {}).get(s, {}).get("ref") != c[s])
            tw = [c for c in chans if due(c, "twitch")]
            rest = [(c, s) for c in chans for s in ("kick", "youtube") if due(c, s)]
        if tw:
            self._twitch(tw)
        for j in [threading.Thread(target=self._one, args=x, daemon=True) for x in rest[:6]]:
            j.start()
            j.join(20)
        self.alerts(chans)
        for c in chans:
            if self.plans.wanted(c):
                self.plans.refresh(c)
        self.plans.prune({c["id"] for c in chans})
        if self.changed.is_set() and time.time() - self.last_push > 60:
            self.push()

    def push(self):
        """Tell Plex to read the guide again."""
        self.changed.clear()
        c = self.config.get()
        if c["plex"]["token"] and c["plex"]["url"]:
            self.last_push = time.time()
            try:
                ok = plex.sync(c, guide.places(self.config)) is not None
                self.sent = {"ok": ok, "at": time.time(), "err": "" if ok else "Streamer TV isn't added in Plex yet"}
                if ok and c["plex_stale"]:
                    self.config.update(plex_stale=False)
            except Exception as e:
                self.sent = {"ok": False, "at": time.time(), "err": str(e)[:200]}
                print("plex:", str(e)[:200], flush=True)

    def alerts(self, chans):
        now, news = time.time(), []
        with self.lock:
            for c in chans:
                on = {s: v for s, v in self.state(c["id"]).items() if v}
                if not on:
                    if c["id"] not in self.idle and all(self.s.get(c["id"], {}).get(s, {}).get("at") and not self.s[c["id"]][s]["err"] for s in store.SITES if c[s]):
                        self.idle.append(c["id"])
                    continue
                last = self.seen.get(c["id"], 0)
                self.seen[c["id"]] = now
                began = min((v["start"] for v in on.values() if v["start"]), default=0)
                if now - last > BACK and (c["id"] in self.idle or began and now - began < BACK) and (not began or now - began < 3 * 3600) and c["notify"]:
                    news.append((c, on))
            ids = {c["id"] for c in chans}
            self.seen = {k: v for k, v in self.seen.items() if k in ids}
            self.idle = [k for k in self.idle if k in ids]
            store.write_json("live.json", {"seen": self.seen, "idle": self.idle})
        conf = self.config.get()
        for c, on in news:
            if conf["ntfy"]["on"] and conf["ntfy"]["url"]:
                try:
                    self.tell(conf, c, on)
                except Exception as e:
                    print("ntfy:", str(e)[:200], flush=True)

    def tell(self, conf, c, on):
        best = [s for s in self.config.usual(c, "order") if s in on] or list(on)
        v = on[best[0]]
        names = [store.NAMES[s] for s in best]
        where = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        send(conf, c["name"] + " is live on " + where, v["title"] + ("\n" + (v["game"] or next((x["game"] for x in on.values() if x["game"]), "")) if any(x["game"] for x in on.values()) else ""), PAGE[best[0]] % c[best[0]], c["image"])

    def run(self):
        while True:
            t = time.time()
            try:
                self.tick()
            except Exception as e:
                print("watch:", repr(e)[:300], flush=True)
            time.sleep(max(2, 10 - (time.time() - t)))


def send(conf, title, text, click="", icon=""):
    m = re.fullmatch(r"(https?://[^/]+(?:/.*)?)/([\w-]{1,64})/?", conf["ntfy"]["url"].strip())
    if not m:
        raise ValueError("The ntfy address needs a topic at the end, like https://ntfy.sh/my-streamers")
    body = {"topic": m.group(2), "title": title, "message": text, "tags": ["red_circle"]}
    if click:
        body["click"] = click
    if icon.startswith("https://"):
        body["icon"] = icon
    h = {"Authorization": "Bearer " + conf["ntfy"]["token"]} if conf["ntfy"]["token"] else {}
    r = sites.web().post(m.group(1), data=json.dumps(body), headers=h, timeout=10)
    if r.status_code in (401, 403):
        raise ValueError("ntfy didn't accept that access token" if h else "ntfy wants an access token for that topic")
    r.raise_for_status()
