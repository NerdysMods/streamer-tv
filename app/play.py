"""Plays a channel for as long as someone watches it. Nothing here runs until Plex asks for a channel."""
import json, os, queue, re, shutil, signal, subprocess, threading, time
from . import screens, sites, store, ts

LEAD = 5            # seconds of video to stay ahead, so a short hiccup doesn't show
OFFLINE_MAX = 3 * 3600


class Gone(Exception):
    """The viewer left."""


class Source:
    """One or two programs whose video comes out as MPEG-TS on a pipe."""

    def __init__(self, first, feeder=None):
        self.q, self.procs, self.note, self.ended, self.watch = queue.Queue(64), [], "", False, False
        self.log = []
        if feeder:
            f = self._run(feeder, None, subprocess.PIPE)
            m = self._run(first, f.stdout, subprocess.PIPE)
            f.stdout.close()
        else:
            m = self._run(first, subprocess.DEVNULL, subprocess.PIPE)
        self.main = m
        threading.Thread(target=self._read, daemon=True).start()

    def _run(self, cmd, stdin, stdout):
        p = subprocess.Popen(cmd, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, start_new_session=True)
        self.procs.append(p)
        threading.Thread(target=self._listen, args=(p,), daemon=True).start()
        return p

    def _listen(self, p):
        for line in p.stderr:
            t = line.decode("utf-8", "replace").strip()
            if t:
                self.log = (self.log + [t])[-12:]
                if re.search(r"\bads?\b|advertis", t, re.I):
                    self.note = "ad"

    def _read(self):
        try:
            while True:
                b = self.main.stdout.read1(65536)
                if not b:
                    break
                while not self.ended:
                    try:
                        self.q.put(b, timeout=1)
                        break
                    except queue.Full:
                        pass
                if self.ended:
                    return
        except (OSError, ValueError):
            pass
        while not self.ended:
            try:
                self.q.put(b"", timeout=1)
                return
            except queue.Full:
                pass

    def get(self, wait):
        """Bytes, b"" when it's over, or None if nothing came in time."""
        try:
            return self.q.get(timeout=wait)
        except queue.Empty:
            return None

    def close(self):
        self.ended = True
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
        for p in self.procs:
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                pass
            for f in (p.stdout, p.stderr):
                try:
                    f and f.close()
                except (OSError, ValueError):
                    pass


COPY = ["ffmpeg", "-hide_banner", "-v", "error", "-fflags", "+genpts+discardcorrupt", "-probesize", "3M", "-analyzeduration", "3M", "-f", "mpegts", "-i", "pipe:0",
        "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-flush_packets", "1", *screens.OUT, "pipe:1"]


def live_source(site, ref, quality):
    url = {"twitch": "https://www.twitch.tv/", "kick": "https://kick.com/", "youtube": "https://www.youtube.com/watch?v="}[site] + ref
    return Source(COPY, ["streamlink", "--loglevel", "info", "-O", "--stream-timeout", "300", "--stream-segment-attempts", "4", "--retry-open", "2",
                         "--stream-sorting-excludes", ">" + quality, url, "best"])


def video_urls(video, quality):
    h, fps = re.match(r"(\d+)p(\d*)", quality).groups()
    pick = "bv*[vcodec^=avc1][height<=%s]%s+ba[acodec^=mp4a]/b[vcodec^=avc1]" % (h, "[fps<=30]" if fps == "30" else "")
    p = subprocess.run(["yt-dlp", "--no-warnings", "--no-playlist", "-f", pick, "--print", "%(duration)s", "--print", "urls", "https://www.youtube.com/watch?v=" + video], capture_output=True, text=True, timeout=60)
    lines = p.stdout.split()
    if p.returncode or len(lines) < 2:
        raise RuntimeError((p.stderr.strip().splitlines() or ["yt-dlp gave nothing"])[-1][:200])
    return float(lines[0]) if re.fullmatch(r"[\d.]+", lines[0]) else 0, lines[1:3]


def video_source(urls, a, b):
    cmd = ["ffmpeg", "-hide_banner", "-v", "error"]
    for u in urls:
        cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5", "-readrate", "1", "-readrate_initial_burst", "12", "-ss", "%.2f" % a, "-i", u]
    cmd += ["-map", "0:v:0", "-map", "%d:a:0" % (len(urls) - 1), "-t", "%.2f" % (b - a), "-c", "copy", "-bsf:v", "h264_mp4toannexb", "-flush_packets", "1", *screens.OUT, "pipe:1"]
    return Source(cmd)


def shape(sample):
    """Size, frame rate and sound rate of some video, so a still picture can match it."""
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,avg_frame_rate,r_frame_rate,sample_rate", "-of", "json", "-f", "mpegts", "pipe:0"], input=sample, capture_output=True, timeout=20)
    v, a = {}, {}
    for s in json.loads(p.stdout or b"{}").get("streams", []):
        if s.get("codec_type") == "video" and not v:
            v = s
        elif s.get("codec_type") == "audio" and not a:
            a = s
    if not v.get("width"):
        return None
    n, _, d = (v.get("r_frame_rate") or "30/1").partition("/")
    fps = round(float(n) / float(d or 1)) if float(d or 1) else 30
    return v["width"], v["height"], min((25, 30, 50, 60), key=lambda x: abs(x - fps)), int(a.get("sample_rate") or 48000)


class Session:
    def __init__(self, player, channel, write, who=""):
        self.player, self.ch, self.who = player, channel, who
        self.id, self.t0 = os.urandom(4).hex(), time.time()
        self.playing, self.what, self.title, self.stop = "", "", "", False
        self.raw = write
        self.join = ts.Joiner(self.write)
        self.shape, self.source, self.bad = None, None, {}

    def write(self, b):
        if self.stop:
            raise Gone
        try:
            self.raw(b)
        except OSError:
            raise Gone from None

    @property
    def lead(self):
        return self.join.secs - (time.time() - self.t0)

    def still(self, line, until):
        """Show a picture until until() is true. until() may take a moment to answer, but not more than LEAD."""
        w, h, fps, rate = self.shape or (1280, 720, 30, 48000)
        pieces = screens.clip(self.ch["name"], line, screens.picture(self.ch["image"]), w, h, fps, rate)
        self.playing = line
        i = len(pieces)
        while True:
            if i >= len(pieces):
                i = 0
                self.join.begin()
            self.join.feed(pieces[i][1])
            i += 1
            while True:
                if self.stop:
                    raise Gone
                if until():
                    return
                if self.lead < LEAD:
                    break

    def play(self, src, label, grace=6):
        """Pass a source on until it ends. True if it played anything."""
        self.source, fresh, got, sample, started = src, True, False, bytearray(), time.time()
        looked = started
        self.join.begin()
        try:
            while True:
                b = src.get(.25)
                if self.stop:
                    raise Gone
                if src.watch and time.time() - looked > 3:  # a video gives way as soon as the streamer goes live
                    looked = time.time()
                    if self.choices():
                        return got
                if b:
                    if fresh:
                        fresh, src.note = False, ""
                    self.join.feed(b)
                    if self.join.delta is not None:
                        got, self.playing = True, label
                    if self.shape is None or sample is not None:
                        sample = self.measure(sample, b)
                elif b == b"":
                    return got
                elif self.lead < .7 and time.time() - started > grace:
                    ready = []
                    line = "Ad break. Back in a moment" if src.note == "ad" else "Getting the stream" if not got else "The stream stopped for a moment"

                    def back():
                        x = src.get(.1)
                        if x is not None:
                            ready.append(x)
                        return bool(ready)
                    self.still(line, back)
                    if ready[0] == b"":
                        return got
                    self.join.begin()
                    fresh = True
                    self.join.feed(ready[0])
        finally:
            self.source = None
            src.close()
            if not got and src.log:
                print("stream:", self.ch["name"], label, "|", " | ".join(src.log[-3:])[:400], flush=True)

    def measure(self, sample, b):
        """Look at the first part of each source once, in the background."""
        if sample is None:
            return None
        sample += b
        if len(sample) < 1_500_000:
            return sample
        data = bytes(sample)

        def job():
            try:
                self.shape = shape(data) or self.shape
                screens.clip(self.ch["name"], "Ad break. Back in a moment", screens.picture(self.ch["image"]), *(self.shape or ()))  # ready before it's needed
            except Exception as e:
                print("shape:", repr(e)[:200], flush=True)
        threading.Thread(target=job, daemon=True).start()
        return None

    # What to play, most wanted first

    def choices(self):
        p, now = self.player, time.time()
        state = p.watch.state(self.ch["id"])
        return [(s, state[s]) for s in p.config.usual(self.ch, "order") if state.get(s) and self.bad.get(s, 0) < now]

    def run(self):
        fresh = True
        while True:
            self.ch = self.player.config.channel(self.ch["id"]) or self.ch
            pick = self.choices()
            if not pick and fresh:
                self.player.watch.check_now(self.ch["id"])  # maybe they just went live
                pick = self.choices()
            fresh = False
            if pick:
                site, info = pick[0]
                self.title, self.what = info["title"], site
                t = time.time()
                src = live_source(site, info["video"] if site == "youtube" else self.ch[site], self.player.config.usual(self.ch, "quality"))
                ok = self.play(src, "Live on " + store.NAMES[site])
                if not ok or time.time() - t < 30:
                    self.bad[site] = time.time() + 45  # didn't work, so give the next site a turn
                self.player.watch.check_now(self.ch["id"])
                continue
            self.what = ""
            if self.player.config.usual(self.ch, "offline") == "videos" and self.ch["youtube"] and self.bad.get("videos", 0) < time.time():
                if self.videos():
                    continue
                self.bad["videos"] = time.time() + 300
            self.title, was = "", time.time()
            if self.lead < -20:
                self.t0 = time.time() - self.join.secs  # don't race to catch up
            seen = [0]

            def back():
                if time.time() - was > OFFLINE_MAX:
                    self.stop = True
                time.sleep(.1)
                if time.time() - seen[0] > 2:
                    seen[0] = time.time()
                    return bool(self.choices())
                return False
            waiting = any(self.player.watch.state(self.ch["id"]).get(s) for s in store.SITES)
            self.still("Can't open the stream. Trying again" if waiting else "Offline right now", back)

    def videos(self):
        """Play the channel's videos on the same schedule the guide shows. Returns when the streamer goes live."""
        plan, played = self.player.plans, False
        item, at = plan.now(self.ch), None
        while item:
            at = max(0, time.time() - item["start"]) if at is None else 0
            if at > item["secs"] - 15:
                item, at = plan.after(self.ch, item), 0
                if not item:
                    break
            self.title, self.what = item["title"], "video"
            ahead = plan.after(self.ch, item)
            try:
                secs, urls = self.player.urls(item["id"], self.player.config.usual(self.ch, "quality"), self)
            except Exception as e:
                print("video:", self.ch["name"], item["id"], str(e)[:200], flush=True)
                plan.skip(item["id"])
                item, at = ahead, 0
                if not item or not played and plan.failed > 4:
                    break
                continue
            end, cuts = secs or item["secs"], []
            if self.player.config.d["sponsors"]:
                try:
                    cuts = sites.sponsors(item["id"])
                except Exception:
                    pass
            if ahead:
                self.player.fetch(ahead["id"], self.player.config.usual(self.ch, "quality"))
            for a, b in parts(at, end, cuts):
                src = video_source(urls, a, b)
                src.watch = True
                if self.play(src, "Video", 10):
                    played = True
                if self.choices():
                    return True
            item = ahead
        return played


def parts(at, end, cuts):
    """The pieces of a video to play, without the parts to skip."""
    out = []
    for a, b in cuts:
        if a - at > 2:
            out.append((at, min(a, end)))
        at = max(at, b)
    if end - at > 2:
        out.append((at, end))
    return out


class Player:
    def __init__(self, config, watch, plans):
        self.config, self.watch, self.plans = config, watch, plans
        self.lock, self.sessions, self.cache = threading.Lock(), {}, {}

    def open(self, channel, write, who=""):
        """A new session, or None if as many as allowed are running."""
        with self.lock:
            if len(self.sessions) >= self.config.d["max"]:
                return None
            s = Session(self, channel, write, who)
            self.sessions[s.id] = s
            return s

    def close(self, s):
        s.stop = True
        with self.lock:
            self.sessions.pop(s.id, None)

    def stop(self, sid):
        s = self.sessions.get(sid)
        if s:
            s.stop = True
        return bool(s)

    def list(self):
        return [{"id": s.id, "channel": s.ch["id"], "name": s.ch["name"], "playing": s.playing or "Starting", "site": s.what, "title": s.title, "secs": int(time.time() - s.t0), "mbps": round(s.join.sent * 8e-6 / max(1, time.time() - s.t0), 1),
                 "size": "%dp%d" % s.shape[1:3] if s.shape else "", "who": s.who} for s in list(self.sessions.values())]

    # YouTube takes a few seconds to say where a video is, so the next one is asked for early

    def fetch(self, video, quality):
        threading.Thread(target=lambda: self._ask(video, quality), daemon=True).start()

    def _ask(self, video, quality):
        k, now = (video, quality), time.time()
        with self.lock:
            self.cache = {a: b for a, b in self.cache.items() if b["t"] > now - 4 * 3600}
            e = self.cache.get(k)
            mine = e is None
            if mine:
                e = self.cache[k] = {"t": now, "ev": threading.Event(), "v": None, "err": None}
        if mine:
            try:
                e["v"] = video_urls(video, quality)
            except Exception as x:
                e["err"] = x
                with self.lock:
                    self.cache.pop(k, None)
            e["ev"].set()
        return e

    def urls(self, video, quality, session):
        box = []
        t = threading.Thread(target=lambda: box.append(self._ask(video, quality)), daemon=True)
        t.start()
        t.join(.05)
        done = lambda: bool(box) and box[0]["ev"].is_set()
        until = time.time() + 5
        while not done() and time.time() < until and session.lead > .7 or not done() and session.join.start is None and time.time() < until:
            time.sleep(.1)
        if not done():
            session.still("Getting the next video", lambda: time.sleep(.1) or done())
        if box[0]["err"]:
            raise box[0]["err"]
        return box[0]["v"]


def tools():
    return [t for t in ("ffmpeg", "streamlink", "yt-dlp") if not shutil.which(t)]
