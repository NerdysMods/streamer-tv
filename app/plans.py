"""The schedule of a channel that plays old streams or videos while the streamer is offline: what is on at what time.

Two ways: a clock that keeps going like real TV, or a queue that waits for you. The queue plays the newest one you
haven't seen, remembers where you stopped, and lets you finish that before anything newer comes on."""
import hashlib, os, threading, time
from . import sites, store

AHEAD, FRESH, SOON = 30 * 3600, 3600, 600
MANY = 400  # how far back random goes


class Plans:
    def __init__(self, config):
        self.config, self.lock, self.failed = config, threading.RLock(), 0
        self.d = store.read_json("plans.json", {})
        self.busy, self.bad = set(), {}
        self.seen, self.saved = {}, 0     # channel -> when somebody last watched its queue
        self.changed = lambda: None

    def wanted(self, ch):
        return {"auto": True, "streams": True, "videos": bool(ch["youtube"]), "extra": bool(ch["extra"])}.get(self.config.usual(ch, "offline"), False)

    def source(self, ch):
        """Changes whenever the schedule has to be made again."""
        return repr([self.config.usual(ch, "offline"), self.config.usual(ch, "order"), ch["youtube"], ch["twitch"], ch["kick"], ch["extra"]] + (["random"] if self.mixed(ch) else []))

    def mixed(self, ch):
        return self.config.usual(ch, "resume") == "random"

    def ask(self, ch):
        how, more = self.config.usual(ch, "offline"), {"count": MANY} if self.mixed(ch) else {}
        if how in ("videos", "extra"):
            return sites.videos(ch["youtube" if how == "videos" else "extra"], **more)
        err = None
        if how == "auto" and ch["youtube"]:
            try:
                l = sites.videos(ch["youtube"], **more)
                if l:
                    return l
            except Exception as e:
                err = e
        for s in self.config.usual(ch, "order"):
            try:
                l = sites.streams(s, ch[s], **({"count": 60} if more else {}))
                if l:
                    return [{**v, "old": True} for v in l]
            except Exception as e:
                err = e
        if err:
            raise err
        return []

    def queue(self, ch):
        return bool(self.config.usual(ch, "resume"))

    def refresh(self, ch, age=FRESH):
        """Ask YouTube for the newest videos every few hours, and keep the schedule filled a day ahead."""
        cid, now = ch["id"], time.time()
        if self.mixed(ch):
            age = max(age, 6 * 3600)  # a long list, and new ones don't go first anyway
        with self.lock:
            p = self.d.get(cid)
            src = self.source(ch)
            if not p or p.get("src") != src:
                p = self.d[cid] = {"src": src, "got": 0, "tried": 0, "list": [], "items": [], "done": (p or {}).get("done", []), "seen": (p or {}).get("seen", []), "at": (p or {}).get("at"), "mix": os.urandom(4).hex() if self.mixed(ch) else ""}
            ask = now - p["got"] > age and now - p.get("tried", 0) > min(age, 300) and cid not in self.busy
            if ask:
                self.busy.add(cid)
                p["tried"] = now
        if ask:
            try:
                new = self.ask(ch)
                with self.lock:
                    known = {v["id"] for v in p["list"]}
                    if known and any(v["id"] not in known for v in new):  # new uploads go on next, not a day from now
                        p["items"] = [i for i in p["items"] if i["start"] < now + 900]
                    p["list"] = new
                    p["got"] = now
            except Exception as e:
                print("videos:", ch["name"], str(e)[:200], flush=True)
            finally:
                self.busy.discard(cid)
        with self.lock:
            changed = False if self.queue(ch) else self._fill(p, now)
            if ask or changed:
                store.write_json("plans.json", self.d)

    def _fill(self, p, now):
        items = [i for i in p["items"] if i["start"] + i["secs"] > now - 3600]
        if items and items[-1]["start"] + items[-1]["secs"] < now:
            items = []
        changed = len(items) != len(p["items"])
        good = [v for v in p["list"] if v["id"] not in self.bad]
        t = items[-1]["start"] + items[-1]["secs"] if items else now
        while good and t < now + AHEAD:
            coming = {i["id"] for i in items}
            done = [x for x in p["done"] if x in {v["id"] for v in good}]
            v = next((v for v in good if v["id"] not in done and v["id"] not in coming), None)
            if v is None:  # everything was shown, start over
                p["done"] = done = []
                v = next((v for v in good if v["id"] not in {i["id"] for i in items[-(len(good) - 1):]} or len(good) == 1), good[0])
            items.append({"start": t, **v})
            p["done"] = done + [v["id"]]
            t += v["secs"]
            changed = True
        p["items"] = items
        return changed

    # The queue

    @staticmethod
    def _line(p):
        """All videos in the order they'd play: newest first, or shuffled in a way that stays the same until all were seen."""
        return sorted(p["list"], key=lambda v: hashlib.sha1((p["mix"] + v["id"]).encode()).digest()) if p.get("mix") else p["list"]

    def _next(self, p, but=()):
        """The first one that wasn't watched yet. Once everything was, it starts over."""
        good = [v for v in self._line(p) if v["id"] not in self.bad and v["id"] not in but]
        seen = set(p.get("seen", []))
        return next((v for v in good if v["id"] not in seen), good[0] if good else None)

    def _current(self, ch):
        """(video, seconds in), or None"""
        p = self.d.get(ch["id"])
        if not p or p.get("src") != self.source(ch):
            return None
        at = p.get("at")
        if at and at["src"] == p["src"] and at["item"]["id"] not in self.bad:
            return at["item"], at["pos"]
        v = self._next(p)
        return (v, 0) if v else None

    def mark(self, ch, item, pos, last=False):
        """Remember how far someone got."""
        now = time.time()
        with self.lock:
            p = self.d.get(ch["id"])
            if not p or not self.queue(ch):
                return
            old = p.get("at")
            p["at"] = {"src": p["src"], "item": {k: v for k, v in item.items() if k != "start"}, "pos": max(0, round(pos, 1))}
            fresh = ch["id"] not in self.seen or not old or old["item"]["id"] != item["id"]
            self.seen[ch["id"]] = now
            if last:
                self.seen.pop(ch["id"], None)
            if last or fresh or now - self.saved > 15:
                self.saved = now
                store.write_json("plans.json", self.d)
        if last or fresh:
            self.changed()

    def finish(self, ch, item):
        with self.lock:
            p = self.d.get(ch["id"])
            if p and self.queue(ch):
                seen = [i for i in p.get("seen", []) if i != item["id"]] + [item["id"]]
                ids = {v["id"] for v in p["list"]}
                if ids and ids <= set(seen):  # that was all of them, so start over
                    seen = [item["id"]] if p.get("mix") and len(ids) > 1 else []
                    p["mix"] = os.urandom(4).hex() if p.get("mix") else ""
                p["seen"] = seen[-500:]
                p["at"] = None
                store.write_json("plans.json", self.d)

    def _upcoming(self, ch):
        """The queue as the guide shows it."""
        now, cur = time.time(), self._current(ch)
        if not cur:
            return []
        (v, pos), p = cur, self.d[ch["id"]]
        if now - self.seen.get(ch["id"], 0) > 60:  # nobody's watching, so it waits
            return [{"start": now - 7200, **v, "secs": AHEAD + 7200, "waits": pos}]
        out, t, but = [], now - pos, []
        while v and t < now + AHEAD and len(out) < 60:
            out.append({"start": t, **v})
            t += v["secs"]
            but.append(v["id"])
            rest = [x for x in self._line(p) if x["id"] not in self.bad and x["id"] not in but]
            v = next((x for x in rest if x["id"] not in p.get("seen", [])), rest[0] if rest else None)
        return out

    def items(self, ch):
        with self.lock:
            if self.queue(ch):
                return self._upcoming(ch)
            p = self.d.get(ch["id"], {})
            return list(p.get("items", [])) if p.get("src") == self.source(ch) else []

    def now(self, ch):
        self.failed = 0
        if not self.items(ch):
            self.refresh(ch, SOON)
        t = time.time()
        if self.queue(ch):
            threading.Thread(target=self.refresh, args=(ch, SOON), daemon=True).start()  # anything new goes next
            with self.lock:
                cur = self._current(ch)
            return {"start": t - cur[1], **cur[0]} if cur else None
        with self.lock:
            if self.items(ch):
                self._fill(self.d[ch["id"]], t)
        return next((i for i in self.items(ch) if i["start"] <= t < i["start"] + i["secs"]), None)

    def after(self, ch, item):
        if self.queue(ch):
            with self.lock:
                p = self.d.get(ch["id"])
                v = self._next(p, (item["id"],)) if p else None
            return {"start": time.time(), **v} if v else None
        l = [i for i in self.items(ch) if i["start"] > item["start"]]
        return l[0] if l else self.now(ch)

    def skip(self, video):
        """This one won't play, so leave it out from now on."""
        self.failed += 1
        self.bad[video] = time.time()

    def prune(self, ids):
        with self.lock:
            for k in [k for k in self.d if k not in ids]:
                del self.d[k]
