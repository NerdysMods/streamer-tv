"""Plays a channel for as long as someone watches it. Nothing here runs until Plex asks for a channel."""
import json, os, queue, re, shutil, signal, subprocess, threading, time
from . import chat, pieces, screens, sites, store, ts

LEAD = 5            # seconds of video to stay ahead, so a short hiccup doesn't show
OFFLINE_MAX = 3 * 3600
GOOD, RENEW = 4 * 3600, 3 * 3600  # seconds that the address of a video is used, and when to ask for a new one


class Gone(Exception):
    """The viewer left."""


class Source:
    """One or two programs whose video comes out as MPEG-TS on a pipe."""

    def __init__(self, first, feeder=None, fds=()):
        self.q, self.procs, self.note, self.ended, self.watch = queue.Queue(64), [], "", False, False
        self.log = []
        if feeder:
            f = self._run(feeder, None, subprocess.PIPE)
            m = self._run(first, f.stdout, subprocess.PIPE)
            f.stdout.close()
        else:
            m = self._run(first, subprocess.DEVNULL, subprocess.PIPE, fds)
        self.main = m
        threading.Thread(target=self._read, daemon=True).start()

    def _run(self, cmd, stdin, stdout, fds=()):
        p = subprocess.Popen(cmd, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, start_new_session=True, pass_fds=fds)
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
            for f in (p.stdin, p.stdout, p.stderr):
                try:
                    f and f.close()
                except (OSError, ValueError):
                    pass


COPY = ["ffmpeg", "-hide_banner", "-v", "error", "-fflags", "+genpts+discardcorrupt", "-probesize", "3M", "-analyzeduration", "3M", "-f", "mpegts", "-i", "pipe:0",
        "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-flush_packets", "1", *screens.OUT, "pipe:1"]
NEW = object()   # in a source's queue: what follows starts over, because what's drawn over the video changed
CHAT_FPS = 8


def drawn(look, size, fd, first):
    """Extra inputs and filters that lay the chat and the site's name over the video. This redoes the whole video, so it needs real CPU."""
    vw, vh, fps, _ = size
    ins, chain, last, n = [], [], "[0:v:0]", first
    if fd is not None:
        x, y, w, h = box(look, vw, vh)
        ins += ["-thread_queue_size", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "%dx%d" % (w, h), "-r", str(CHAT_FPS), "-i", "pipe:%d" % fd]
        chain.append("%s[%d:v]overlay=%d:%d:eof_action=pass:format=yuv420[c]" % (last, n, x, y))
        last, n = "[c]", n + 1
    if look["mark"]:
        path, w, h = chat.mark(store.NAMES[look["mark"]], chat.DOT[look["mark"]], look, vh)
        x, y = min(int(vw * look["mx"] / 100), max(0, vw - w)), min(int(vh * look["my"] / 100), max(0, vh - h))
        ins += ["-i", path]
        chain.append("%s[%d:v]overlay=%d:%d:eof_action=repeat:format=yuv420[m]" % (last, n, x, y))
        last = "[m]"
    return ins, ["-filter_complex", ";".join(chain), "-map", last], ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "10M", "-bufsize", "16M", "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(fps * 2)]


def with_look(look, size, fd):
    ins, pick, code = drawn(look, size, fd, 1)
    return ["ffmpeg", "-hide_banner", "-v", "error", "-fflags", "+genpts+discardcorrupt", "-probesize", "3M", "-analyzeduration", "3M", "-thread_queue_size", "256", "-f", "mpegts", "-i", "pipe:0",
            *ins, *pick, "-map", "0:a:0", "-c:a", "copy", *code, "-flush_packets", "1", *screens.OUT, "pipe:1"]


def box(look, vw, vh):
    even = lambda v: max(2, int(v) // 2 * 2)
    w, h = even(vw * look["w"] / 100), even(vh * look["h"] / 100)
    return min(int(vw * look["x"] / 100) // 2 * 2, vw - w), min(int(vh * look["y"] / 100) // 2 * 2, vh - h), w, h


def chat_clock(last, newest):
    """The next picture's time: an eighth of a second on, but never past what's new, and never more than a lump behind."""
    return min(newest, max(last + 1 / CHAT_FPS, newest - 8))


class Live(Source):
    """A live stream. look() says what to draw over it right now, or None for nothing. It can change while playing."""

    def __init__(self, feeder, look=lambda: None, room=None):
        self.q, self.procs, self.note, self.ended, self.watch, self.log = queue.Queue(64), [], "", False, False, []
        self.look, self.room, self.stage, self.size = look, room, None, None
        self.behind = 8.0  # how old the video is, less what's normal for someone watching on the site itself
        if feeder[0] == "streamlink":
            threading.Thread(target=self._clock, args=(feeder,), daemon=True).start()
        self.feeder = self._run(feeder, subprocess.DEVNULL, subprocess.PIPE)
        threading.Thread(target=self._pump, daemon=True).start()

    def _clock(self, feeder):
        """Live playlists say when each piece was filmed. That tells how far behind the video is, so chat can wait just as long."""
        try:
            cut = feeder.index("--stream-sorting-excludes")
            while not self.ended and not (self.look() or {}).get("chat"):
                time.sleep(1)
            if self.ended:
                return
            p = subprocess.run(["streamlink", "--stream-url", *feeder[cut:]], capture_output=True, text=True, timeout=40)
            url, seen = p.stdout.strip().splitlines()[-1], []
            while not self.ended:
                r = sites.web().get(url, timeout=10)
                r.raise_for_status()
                age = age_of(r.text)
                if age is not None:
                    seen = (seen + [age])[-9:]
                    self.behind = min(60, max(0, sorted(seen)[len(seen) // 2] - 4))
                for _ in range(3 if len(seen) < 5 else 20):
                    if self.ended:
                        return
                    time.sleep(1)
        except Exception as e:
            print("clock:", repr(e)[:160], flush=True)

    def _put(self, x):
        while not self.ended:
            try:
                return self.q.put(x, timeout=1)
            except queue.Full:
                pass

    def _start(self, look):
        r = w = None
        talk = bool(look and look["chat"])
        if talk:
            r, w = os.pipe()
        cmd = with_look(look, self.size, r) if look else COPY
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True, pass_fds=[r] if talk else [])
        self.procs.append(p)
        threading.Thread(target=self._listen, args=(p,), daemon=True).start()
        if talk:
            os.close(r)
            _, _, cw, ch = box(look, *self.size[:2])
            threading.Thread(target=self._chat, args=(p, w, chat.View(self.room, look, cw, ch, self.size[1])), daemon=True).start()
        p.done = threading.Event()
        threading.Thread(target=self._out, args=(p,), daemon=True).start()
        return p

    def _chat(self, p, fd, view):
        """ffmpeg takes one picture for each eighth of a second of video. Live video comes in lumps of a few seconds, so the
        chat's clock counts along with the pictures. Otherwise every lump would show its messages all at once."""
        at = 0
        try:
            while p.poll() is None and not self.ended:
                at = chat_clock(at, time.time() - max(0, self.behind + view.look["nudge"]))
                b = memoryview(view.frame(at))
                while b:
                    b = b[os.write(fd, b):]
        except OSError:
            pass
        except Exception as e:
            print("chat picture:", repr(e)[:200], flush=True)
        finally:
            os.close(fd)

    def _out(self, p):
        try:
            while p is self.stage or self.stage is None or not p.done.is_set():
                b = p.stdout.read1(65536)
                if not b:
                    break
                if p.done.is_set():
                    break
                self._put(b)
        except (OSError, ValueError):
            pass
        p.done.set()

    def _swap(self, look):
        old = self.stage
        if old:
            old.done.set()
            try:
                os.killpg(old.pid, signal.SIGKILL)
            except OSError:
                pass
            old.wait()
            self._put(NEW)
        self.stage = self._start(look)

    def _pump(self):
        try:
            look, held, tries, started = self.look(), bytearray(), 0, False
            while not self.ended:
                b = self.feeder.stdout.read1(262144)
                if not b:
                    break
                if not started or (look and not self.size):
                    held += b
                    if self.look() and not self.size and len(held) < 1_200_000:
                        continue
                    if self.look():
                        self.size = self.size or shape(bytes(held))
                    look = self.look() if self.size else None
                    self._swap(look)
                    started, b, held = True, bytes(held), bytearray()
                now = self.look()
                if now != look:
                    if now and not self.size:  # chat was turned on while playing: look at the video first
                        look = now
                        held += b
                        continue
                    look = now
                    self._swap(look)
                try:
                    self.stage.stdin.write(b)
                    self.stage.stdin.flush()
                except (OSError, ValueError):
                    tries += 1
                    if self.ended or tries > 3:
                        break
                    self._swap(look)
        except Exception as e:
            print("live:", repr(e)[:300], flush=True)
        if self.stage and not self.ended:
            try:
                self.stage.stdin.close()
            except OSError:
                pass
            self.stage.done.wait(15)
        self._put(b"")


def age_of(playlist):
    """How many seconds ago the newest part of a live playlist was filmed, or None if it doesn't say."""
    at, end, last = None, None, 0
    for line in playlist.splitlines():
        if line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            at = sites.when(line.split(":", 1)[1].strip()) or None
        elif line.startswith("#EXTINF:"):
            last = float(re.match(r"[\d.]+", line[8:]).group())
            if at is not None:
                at += last
                end = at
    return None if end is None else time.time() - end + last / 2


def live_source(site, ref, quality, look=lambda: None, room=None):
    url = {"twitch": "https://www.twitch.tv/", "kick": "https://kick.com/", "youtube": "https://www.youtube.com/watch?v="}[site] + ref
    return Live(["streamlink", "--loglevel", "info", "-O", "--stream-timeout", "300", "--stream-segment-attempts", "4", "--retry-open", "2",
                 "--stream-sorting-excludes", ">" + quality, url, "best"], look, room)


def video_urls(page, quality):
    """Where a video really is: (seconds, (width, height, fps, sound rate), [addresses])"""
    h, fps = re.match(r"(\d+)p(\d*)", quality).groups()
    top = "[height<=%s]%s" % (h, "[fps<=?31]" if fps == "30" else "")
    pick = "bv*[vcodec^=avc1]%s+ba[acodec^=mp4a]/b%s/b[height<=%s]/b" % (top, top, h) if "youtube.com" in page else "b%s/b[height<=%s]/b" % (top, h)
    p = subprocess.run(["yt-dlp", "--no-warnings", "--no-playlist", "-f", pick, "--print", "%(duration)s %(width)s %(height)s %(fps)s", "--print", "urls", page], capture_output=True, text=True, timeout=60)
    lines = p.stdout.split()
    if p.returncode or len(lines) < 5:
        raise RuntimeError((p.stderr.strip().splitlines() or ["yt-dlp gave nothing"])[-1][:200])
    d, w, h, fps = (float(x) if re.fullmatch(r"[\d.]+", x) else 0 for x in lines[:4])
    return d, (int(w), int(h), min((25, 30, 50, 60), key=lambda x: abs(x - (fps or 30))), 44100) if w and h else None, lines[4:6]


def video_source(urls, a, b, look=None, size=None, item=None):
    """item: an old stream whose saved chat goes over the video."""
    look = look if look and size and (look["mark"] or look["chat"] and item) else None
    talk, r, w = bool(look and look["chat"] and item), None, None
    if talk:
        r, w = os.pipe()
    cmd = ["ffmpeg", "-hide_banner", "-v", "error"]
    for u in urls:
        cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5", "-readrate", "1", "-readrate_initial_burst", "12", "-ss", "%.2f" % a, "-i", pieces.local(u)]
    ins, pick, code = drawn(look, size, r, len(urls)) if look else ([], ["-map", "0:v:0"], ["-c:v", "copy", "-bsf:v", "h264_mp4toannexb"])
    cmd += ins + pick + ["-map", "%d:a:0" % (len(urls) - 1), "-t", "%.2f" % (b - a), *code, "-c:a", "copy", "-flush_packets", "1", *screens.OUT, "pipe:1"]
    if not talk:
        return Source(cmd)
    src = Source(cmd, fds=[r])
    os.close(r)
    threading.Thread(target=old_chat, args=(src, w, look, size, item, a), daemon=True).start()
    return src


def old_chat(src, fd, look, size, item, a):
    """ffmpeg takes one picture for each eighth of a second of video, so counting them says exactly where it is."""
    room, n, patience = chat.Replay(item, a), 0, 4.0
    try:
        _, _, cw, ch = box(look, *size[:2])
        view = chat.View(room, look, cw, ch, size[1])
        while src.main.poll() is None and not src.ended:
            at = a + n / CHAT_FPS
            room.need = at
            if patience > 0 and room.have < at:
                t = time.time()
                room.wait(at, patience)
                patience -= time.time() - t
            b = memoryview(view.frame(at))
            while b:
                b = b[os.write(fd, b):]
            n += 1
    except OSError:
        pass
    except Exception as e:
        print("old chat picture:", repr(e)[:200], flush=True)
    finally:
        room.close()
        os.close(fd)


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
    return v["width"], v["height"], min((25, 30, 50, 60), key=lambda x: abs(x - fps)), int(a.get("sample_rate") or 0) or 48000


class Session:
    def __init__(self, player, channel, write, who=""):
        self.player, self.ch, self.who = player, channel, who
        self.id, self.t0 = os.urandom(4).hex(), time.time()
        self.playing, self.what, self.title, self.stop = "", "", "", False
        self.raw = write
        self.join = ts.Joiner(self.write)
        self.shape, self.source, self.bad = None, None, {}
        self.room, self.asked, self.site = None, 0, ""
        self.media = 0           # seconds of the current source that were sent
        self.tick = None         # called now and then while a source plays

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
        try:
            pieces = screens.clip(self.ch["name"], line, screens.picture(self.ch["image"]), w, h, fps, rate)
        except Exception as e:
            print("picture:", w, h, fps, rate, repr(e)[:160], flush=True)
            pieces = screens.clip(self.ch["name"], line, None, 1280, 720, 30, 48000)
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
        self.media = 0
        self.join.begin()
        try:
            while True:
                b = src.get(.25)
                if self.stop:
                    raise Gone
                if src.watch and time.time() - looked > 3:  # a video gives way as soon as the streamer goes live
                    looked = time.time()
                    if self.tick:
                        self.tick()
                    if self.choices():
                        return got
                if b is NEW:
                    self.join.begin()
                    sample = bytearray()
                elif b:
                    if fresh:
                        fresh, src.note = False, ""
                        if self.lead < 0:  # the viewer has been waiting, not racing ahead, so count from here
                            self.t0 = time.time() - self.join.secs
                    was = self.join.secs
                    self.join.feed(b)
                    self.media += self.join.secs - was
                    if self.join.delta is not None:
                        got, self.playing = True, label
                    if self.shape is None or sample is not None:
                        sample = self.measure(sample, b)
                elif b == b"":
                    return got
                elif self.lead < .7 and time.time() - started > grace:
                    ready, give_up = [], time.time() + (240 if src.note == "ad" else 60)
                    line = "Ad break. Back in a moment" if src.note == "ad" else "Getting the stream" if not got else "The stream stopped for a moment"

                    def back():
                        x = src.get(.1)
                        if x is not None:
                            ready.append(x)
                        elif time.time() > give_up:  # it's stuck, so start it again
                            ready.append(b"")
                        return bool(ready)
                    self.still(line, back)
                    if ready[0] == b"":
                        return got
                    self.join.begin()
                    fresh = True
                    if ready[0] is not NEW:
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

    def look(self):
        """What to draw over the video right now, or None for nothing. Asked many times a second, so it only looks every second."""
        now = time.time()
        if now - self.asked > 1:
            self.asked = now
            c = self.player.config
            ch = c.channel(self.ch["id"]) or self.ch
            self.now_look = self.picture(ch, c.usual(ch, "chat"), self.site)
            state = self.player.watch.state(ch["id"])
            want = {}
            if self.now_look and self.now_look["chat"]:
                self.room = self.room or chat.Room()
                for s, v in state.items():
                    if v and ch[s] and (s == self.site or self.now_look["from"] == "all"):
                        want[s] = v["video"] if s == "youtube" else ch[s]
            if self.room:
                self.room.want(want)
        return self.now_look

    def picture(self, ch, talk, site):
        c = self.player.config
        mark = site if c.usual(ch, "mark") else ""
        return {**store.LOOK, **c.usual(ch, "look"), "chat": bool(talk), "mark": mark} if talk or mark else None

    def room_(self):
        self.look()
        self.room = self.room or chat.Room()
        return self.room

    def end(self):
        if self.room:
            self.room.close()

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
                self.title, self.what, self.site, self.asked = info["title"], site, site, 0
                t = time.time()
                src = live_source(site, info["video"] if site == "youtube" else self.ch[site], self.player.config.usual(self.ch, "quality"), self.look, self.room_())
                ok = self.play(src, "Live on " + store.NAMES[site])
                if not ok or time.time() - t < 30:
                    self.bad[site] = time.time() + 45  # didn't work, so give the next site a turn
                self.player.watch.check_now(self.ch["id"])
                continue
            self.what = ""
            if self.player.plans.wanted(self.ch) and self.bad.get("videos", 0) < time.time():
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
        """Play old streams or videos, in the order the guide shows. Returns when the streamer goes live."""
        c, plan, played, broke = self.player.config, self.player.plans, False, 0
        item = plan.now(self.ch)
        at = max(0, time.time() - item["start"]) if item else 0
        while item:
            if at > item["secs"] - 15:
                plan.finish(self.ch, item)
                item, at = plan.after(self.ch, item), 0
                continue
            self.title, self.what, self.tick = item["title"], "video", None
            quality = c.usual(self.ch, "quality")
            try:
                secs, size, urls = self.player.urls(item["url"], quality, self)
            except Exception as e:
                print("video:", self.ch["name"], item["id"], str(e)[:200], flush=True)
                plan.skip(item["id"])
                item, at = plan.after(self.ch, item), 0
                if plan.failed > 4:
                    break
                continue
            end, cuts = secs or item["secs"], []
            if c.d["sponsors"] and item["site"] == "youtube":
                try:
                    cuts = sites.sponsors(item["id"])
                except Exception:
                    pass
            ahead = plan.after(self.ch, item)
            if ahead:
                self.player.fetch(ahead["url"], quality)
            item["secs"], here, self.media = int(end), [at], 0

            def spot():
                """What the viewer has seen: what was sent, minus what is still waiting in front of them, minus a moment to get back into it"""
                return min(end, max(at, here[0] + self.media - max(0, self.lead) - 3))
            self.tick = lambda: plan.mark(self.ch, item, spot())
            plan.mark(self.ch, item, at)
            left = parts(at, end, cuts)
            try:
                for a, b in left:
                    here[0], self.media = a, 0
                    src = video_source(urls, a, b, self.picture(self.ch, item.get("old") and c.usual(self.ch, "chat"), item["site"]), size, item)
                    src.watch = True
                    ok = self.play(src, "Old stream" if item.get("old") else "Video", 10)
                    played = played or ok
                    if self.choices():
                        plan.mark(self.ch, item, spot(), True)
                        return True
                    if not ok or b - a > 60 and self.media < b - a - 45:
                        break
                else:
                    left = []
            except Gone:
                plan.mark(self.ch, item, spot(), True)
                raise
            self.tick = None
            if left:  # it broke off somewhere
                broke += 1
                self.player.forget(item["url"], quality)
                if broke < 4:
                    at = spot()
                    continue
                plan.skip(item["id"])
                if plan.failed > 4:
                    break
            else:
                plan.finish(self.ch, item)
            item, at, broke = plan.after(self.ch, item), 0, 0  # asked again, because something new may have come out by now
        self.tick = None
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
        s.end()
        with self.lock:
            self.sessions.pop(s.id, None)

    def stop(self, sid):
        s = self.sessions.get(sid)
        if s:
            s.stop = True
        return bool(s)

    def list(self):
        return [{"id": s.id, "channel": s.ch["id"], "name": s.ch["name"], "playing": s.playing or "Starting", "site": s.what, "title": s.title, "chat": round(max(0, s.source.behind + s.now_look["nudge"])) if isinstance(s.source, Live) and getattr(s, "now_look", None) and s.now_look["chat"] else None, "secs": int(time.time() - s.t0), "mbps": round(s.join.sent * 8e-6 / max(1, time.time() - s.t0), 1),
                 "size": "%dp%d" % s.shape[1:3] if s.shape else "", "who": s.who} for s in list(self.sessions.values())]

    # YouTube takes 5 to 10 seconds to say where a video is, and then keeps it shut for a few more. So this asks early: for what
    # comes next while something plays, and for what each channel would start with, so that it's there when someone clicks on it

    def ready(self):
        """Keep the first video of every channel ready. Runs forever."""
        time.sleep(15)
        failed, wait = {}, 20
        while True:
            try:
                job = self._missing(failed)
                if job:
                    try:
                        self._renew(*job)
                    except Exception as e:
                        failed[job] = time.time()
                        print("ready:", job[0], str(e)[:160], flush=True)
                    if sum(t > time.time() - 600 for t in failed.values()) > 5:
                        wait = 900  # YouTube may have had enough for now
                time.sleep(wait if not job or wait > 20 else 3)
                wait = 20
            except Exception as e:
                print("ready:", repr(e)[:200], flush=True)
                time.sleep(60)

    def _missing(self, failed):
        now = time.time()
        for ch in self.config.get()["channels"]:
            if not ch["on"] or not self.plans.wanted(ch) or any(self.watch.state(ch["id"]).values()):
                continue
            item = next((i for i in self.plans.items(ch) if i["start"] <= now < i["start"] + i["secs"]), None)
            if item:
                k = (item["url"], self.config.usual(ch, "quality"))
                e = self.cache.get(k)
                if (not e or e["ev"].is_set() and e["t"] < now - RENEW) and failed.get(k, 0) < now - 1800:
                    return k
        return None

    def _renew(self, video, quality):
        """Like _ask(), but what was known stays in use until the new answer is there."""
        if (video, quality) not in self.cache:
            e = self._ask(video, quality)
            if e["err"]:
                raise e["err"]
            return
        now, v = time.time(), video_urls(video, quality)
        ev = threading.Event()
        ev.set()
        with self.lock:
            self.cache[video, quality] = {"t": now, "ev": ev, "v": v, "err": None}

    def fetch(self, video, quality):
        threading.Thread(target=lambda: self._ask(video, quality), daemon=True).start()

    def forget(self, video, quality):
        with self.lock:
            self.cache.pop((video, quality), None)

    def _ask(self, video, quality):
        k, now = (video, quality), time.time()
        with self.lock:
            self.cache = {a: b for a, b in self.cache.items() if b["t"] > now - GOOD}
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
        until = time.time() + 9
        while not done() and time.time() < until and session.lead > .7 or not done() and session.join.start is None and time.time() < until:
            time.sleep(.1)
        if not done():
            session.still("Getting the next video", lambda: time.sleep(.1) or done())
        if box[0]["err"]:
            raise box[0]["err"]
        return box[0]["v"]


def tools():
    return [t for t in ("ffmpeg", "streamlink", "yt-dlp") if not shutil.which(t)]
