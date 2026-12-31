"""The schedule of a channel that plays its YouTube videos: which video is on at what time."""
import threading, time
from . import sites, store

AHEAD, FRESH = 30 * 3600, 6 * 3600


class Plans:
    def __init__(self, config):
        self.config, self.lock, self.failed = config, threading.RLock(), 0
        self.d = store.read_json("plans.json", {})
        self.busy, self.bad = set(), {}

    def wanted(self, ch):
        return bool(ch["youtube"]) and self.config.usual(ch, "offline") == "videos"

    def refresh(self, ch):
        """Ask YouTube for the newest videos every few hours, and keep the schedule filled a day ahead."""
        cid, now = ch["id"], time.time()
        with self.lock:
            p = self.d.get(cid)
            if not p or p["yt"] != ch["youtube"]:
                p = self.d[cid] = {"yt": ch["youtube"], "got": 0, "tried": 0, "list": [], "items": [], "done": []}
            ask = now - p["got"] > FRESH and now - p.get("tried", 0) > 600 and cid not in self.busy
            if ask:
                self.busy.add(cid)
                p["tried"] = now
        if ask:
            try:
                new = sites.videos(ch["youtube"])
                with self.lock:
                    known = {v["id"] for v in p["list"]}
                    if known and any(v["id"] not in known for v in new):  # new uploads go on next, not a day from now
                        p["items"] = [i for i in p["items"] if i["start"] < now + 900]
                    if new:
                        p["list"] = new
                    p["got"] = now
            except Exception as e:
                print("videos:", ch["name"], str(e)[:200], flush=True)
            finally:
                self.busy.discard(cid)
        with self.lock:
            changed = self._fill(p, now)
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
            items.append({"start": t, "id": v["id"], "title": v["title"], "secs": v["secs"]})
            p["done"] = done + [v["id"]]
            t += v["secs"]
            changed = True
        p["items"] = items
        return changed

    def items(self, ch):
        with self.lock:
            return list(self.d.get(ch["id"], {}).get("items", []))

    def now(self, ch):
        self.failed = 0
        if not self.items(ch):
            self.refresh(ch)
        t = time.time()
        with self.lock:
            if ch["id"] in self.d:
                self._fill(self.d[ch["id"]], t)
        return next((i for i in self.items(ch) if i["start"] <= t < i["start"] + i["secs"]), None)

    def after(self, ch, item):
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
