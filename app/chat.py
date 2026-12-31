"""Reads live chat from Twitch, Kick and YouTube (no account needed) and draws it as a see-through picture."""
import io, json, os, re, socket, ssl, tempfile, threading, time, uuid
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from . import sites

BOTS = {"nightbot", "streamelements", "streamlabs", "moobot", "fossabot", "wizebot", "botrix", "botrixoficial", "kickbot", "sery_bot", "soundalerts", "pokemoncommunitygame", "own3d", "streamstickers"}
COLORS = ("#ff7f7f", "#7fb8ff", "#7fe08a", "#ffc04d", "#d59bff", "#5fd9d9", "#ff9bd2", "#c8d64b")
DOT = {"twitch": "#a970ff", "kick": "#53fc18", "youtube": "#ff4040"}
FONTS = "/usr/share/fonts/"
pool = ThreadPoolExecutor(6)


def color(name, given=""):
    """A name's own color, made light enough to read on video."""
    c = given if re.fullmatch(r"#[0-9a-fA-F]{6}", given or "") else COLORS[sum(name.encode()) % len(COLORS)]
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    while .3 * r + .59 * g + .11 * b < 120:
        r, g, b = (int(v + (255 - v) * .25) for v in (r, g, b))
    return r, g, b


class Room:
    """Collects messages from one or more sites until it's closed."""

    def __init__(self):
        self.lock, self.msgs, self.on, self.closed = threading.Lock(), deque(maxlen=300), {}, False
        self.words = {}   # emotes that are written as plain words: 7TV, BetterTTV, FrankerFaceZ
        self.n = 0

    def want(self, refs):
        """refs: {site: channel or video}. Starts and stops readers to match."""
        for s in [s for s in self.on if refs.get(s) != self.on[s][0]]:
            self.on.pop(s)[1].set()
        for s, ref in refs.items():
            if s not in self.on and ref and not self.closed:
                off = threading.Event()
                self.on[s] = (ref, off)
                threading.Thread(target=self._keep, args=(s, ref, off), daemon=True).start()

    def close(self):
        self.closed = True
        self.want({})

    def _keep(self, site, ref, off):
        wait = 2
        while not off.is_set():
            t = time.time()
            try:
                getattr(self, "_" + site)(ref, off)
            except Exception as e:
                if not off.is_set():
                    print("chat:", site, ref, repr(e)[:160], flush=True)
            wait = 2 if time.time() - t > 60 else min(60, wait * 2)
            off.wait(wait)

    def add(self, site, name, parts, col="", special=False, t=None):
        parts = [p for p in parts if p[1]]
        if not name or not parts:
            return
        out = []
        for kind, v in parts:
            if kind == "text":
                v = re.sub(r"[\x00-\x1f\u200b-\u200f\u2028-\u202e\u2060-\u206f\U000e0000-\U000e007f]", " ", v)
                for w in re.split(r"(\s+)", v[:500]):
                    if w and not w.isspace():
                        out.append(("img", self.words[w], w) if w in self.words else ("text", w))
            else:
                out.append(("img", v, ""))
        if out:
            with self.lock:
                self.n += 1
                self.msgs.append({"n": self.n, "t": time.time() if t is None else t, "site": site, "name": name.strip()[:40], "color": color(name, col), "parts": out[:80], "special": special})

    def recent(self, before, after):
        with self.lock:
            return [m for m in self.msgs if after < m["t"] <= before]

    def _more(self, urls):
        """Emote packs, asked for in the background. Gives back what to wait for."""
        def one(url):
            try:
                r = sites.web().get(url, timeout=12)
                if r.ok:
                    self.words.update(packs(url, r.json()))
            except Exception:
                pass
        return [pool.submit(one, u) for u in urls]

    def _twitch(self, login, off):
        s = ssl.create_default_context().wrap_socket(socket.create_connection(("irc.chat.twitch.tv", 6697), 10), server_hostname="irc.chat.twitch.tv")
        try:
            s.sendall(("CAP REQ :twitch.tv/tags twitch.tv/commands\r\nNICK justinfan%d\r\nJOIN #%s\r\n" % (int(time.time()) % 80000 + 1000, login)).encode())
            s.settimeout(1)
            buf, last, packs_asked = b"", time.time(), False
            while not off.is_set():
                try:
                    d = s.recv(65536)
                    if not d:
                        return
                    buf, last = buf + d, time.time()
                except (TimeoutError, ssl.SSLWantReadError):
                    if time.time() - last > 330:
                        return
                    continue
                *lines, buf = buf.split(b"\r\n")
                for line in lines:
                    line = line.decode("utf-8", "replace")
                    if line.startswith("PING"):
                        s.sendall(b"PONG :tmi.twitch.tv\r\n")
                        continue
                    tags = dict(x.partition("=")[::2] for x in line[1:].split(" ", 1)[0].split(";")) if line.startswith("@") else {}
                    if tags.get("room-id") and not packs_asked:
                        packs_asked, i = True, tags["room-id"]
                        self._more(["https://7tv.io/v3/emote-sets/global", "https://7tv.io/v3/users/twitch/" + i, "https://api.betterttv.net/3/cached/emotes/global", "https://api.betterttv.net/3/cached/users/twitch/" + i, "https://api.frankerfacez.com/v1/room/id/" + i])
                    m = re.search(r" (PRIVMSG|USERNOTICE) #\S+ :(.*)$", line)
                    if m:
                        self.add("twitch", tags.get("display-name") or tags.get("login") or line.split("!", 1)[0].rsplit(":", 1)[-1], twitch_parts(m.group(2), tags.get("emotes", "")), tags.get("color", ""), m.group(1) == "USERNOTICE" or bool(tags.get("bits")))
        finally:
            s.close()

    def _kick(self, slug, off):
        import websocket
        j = sites.web().get("https://kick.com/api/v2/channels/" + slug, timeout=12).json()
        room = j["chatroom"]["id"]
        self._more(["https://7tv.io/v3/emote-sets/global", "https://7tv.io/v3/users/kick/%s" % j["user_id"]])
        room, token = "chatrooms.%s.v2" % room, ""
        how, where = kick_door()
        if how == "centrifugo":
            token = kick_ask("auth/connection", {"client_id": KICK_ME})["token"]
            w = websocket.create_connection(where, timeout=10, header=["Origin: https://kick.com"])
        else:
            w = websocket.create_connection("wss://ws-%s.pusher.com/app/%s?protocol=7&client=js&version=8.4.0&flash=false" % where, timeout=10)
        try:
            if token:
                w.send(json.dumps({"id": 1, "connect": {"token": token, "name": "js"}}))
                w.recv()
                w.send(json.dumps({"id": 2, "subscribe": {"channel": room}}))
            else:
                w.send(json.dumps({"event": "pusher:subscribe", "data": {"auth": "", "channel": room}}))
            w.settimeout(1)
            last = time.time()
            while not off.is_set():
                try:
                    d = w.recv()
                    if not d:
                        return
                    last = time.time()
                except websocket.WebSocketTimeoutException:
                    if time.time() - last > 100:
                        if token:  # that server says hello every 25 seconds, so it's gone
                            return
                        w.send(json.dumps({"event": "pusher:ping", "data": {}}))
                        last = time.time() - 40
                    continue
                for line in d.splitlines():
                    e = json.loads(line)
                    if not e:
                        w.send("{}")
                        continue
                    e = e.get("push", {}).get("pub", {}).get("data", {}) if token else e
                    if e.get("event") == "pusher:ping":
                        w.send(json.dumps({"event": "pusher:pong", "data": {}}))
                    elif e.get("event") == "pusher:error":
                        raise ValueError("Kick's chat said no: " + str(e.get("data"))[:120])
                    elif e.get("event", "").endswith("ChatMessageEvent"):
                        m = json.loads(e["data"]) if isinstance(e["data"], str) else e["data"]
                        who = m.get("sender") or {}
                        self.add("kick", who.get("username", ""), kick_parts(m.get("content") or ""), (who.get("identity") or {}).get("color", ""))
        finally:
            w.close()

    def _youtube(self, video, off):
        r = sites.web().get("https://www.youtube.com/live_chat?is_popout=1&v=" + video, timeout=15)
        ver = re.search(r'"INNERTUBE_CONTEXT_CLIENT_VERSION":"([^"]+)"', r.text) or re.search(r'"clientVersion":"([^"]+)"', r.text)
        m = re.search(r'(?:window\["ytInitialData"\]|ytInitialData)\s*=\s*(\{.+?\});\s*</script>', r.text, re.S)
        if not m or not ver:
            raise ValueError("no chat on this stream")
        view = json.loads(m.group(1)).get("contents", {}).get("liveChatRenderer")
        if not view:
            raise ValueError("chat is turned off")
        try:  # "Live chat" shows everything, "Top chat" leaves things out
            items = view["header"]["liveChatHeaderRenderer"]["viewSelector"]["sortFilterSubMenuRenderer"]["subMenuItems"]
            cont = items[-1]["continuation"]["reloadContinuationData"]["continuation"]
        except (KeyError, IndexError):
            cont = next(iter(view["continuations"][0].values()))["continuation"]
        first = True
        while not off.is_set():
            r = sites.web().post("https://www.youtube.com/youtubei/v1/live_chat/get_live_chat?prettyPrint=false", json={"context": {"client": {"clientName": "WEB", "clientVersion": ver.group(1), "hl": "en"}}, "continuation": cont}, timeout=15)
            r.raise_for_status()
            c = r.json().get("continuationContents", {}).get("liveChatContinuation")
            if not c:
                return
            got = [youtube_message(a["addChatItemAction"]["item"]) for a in c.get("actions", []) if "addChatItemAction" in a]
            got = [g for g in got if g][-15 if first else 0:]
            nxt = next(iter(c["continuations"][0].values()))
            cont, wait = nxt["continuation"], min(8, max(1, nxt.get("timeoutMs", 3000) / 1000))
            first = False
            for g in got:  # they arrive in lumps, so spread them out
                self.add("youtube", *g)
                if off.wait(wait / (len(got) + 1)):
                    return
            off.wait(wait / (len(got) + 1))


class Replay(Room):
    """The chat a site saved with an old stream. Times here are seconds into the video, and it stays a bit ahead of the viewer."""

    def __init__(self, item, at):
        super().__init__()
        self.msgs, self.item = deque(), item
        self.need, self.have, self.news = at, -1, threading.Condition()
        threading.Thread(target=self._load, daemon=True).start()

    def close(self):
        self.closed = True
        with self.news:
            self.news.notify_all()

    def wait(self, at, most):
        """Wait until everything up to this second is here. False if that takes too long."""
        with self.news:
            return self.news.wait_for(lambda: self.closed or self.have >= at, most)

    def _load(self):
        tries = 0
        while tries < 5 and not self.closed:
            start = max(0, self.need - 45, self.have)
            try:
                for upto, new in getattr(self, "_" + self.item["site"])(start):
                    for t, *m in new:
                        if t > start - 1:
                            self.add(self.item["site"], *m, t=t)
                    with self.lock:
                        while self.msgs and self.msgs[0]["t"] < self.need - 300:
                            self.msgs.popleft()
                    with self.news:
                        self.have = max(self.have, upto)
                        self.news.notify_all()
                        while not self.closed and self.have >= self.need + 90:
                            self.news.wait(.3)
                    if self.closed:
                        return
                    if self.have < self.need - 120:
                        break  # fell far behind, so jump ahead
                else:
                    self.have = float("inf")
                    return
                tries = 0
            except Exception as e:
                tries += 1
                print("old chat:", self.item["site"], self.item["id"], repr(e)[:160], flush=True)
                time.sleep(2 * tries)

    def _packs(self, *urls):
        end = time.time() + 4
        for f in self._more(["https://7tv.io/v3/emote-sets/global", *urls]):
            try:
                f.result(max(0, end - time.time()))
            except Exception:
                pass

    def _twitch(self, at):
        q = "query($v:ID!,$o:Int){video(id:$v){creator{id} comments(contentOffsetSeconds:$o){edges{node{id contentOffsetSeconds commenter{displayName} message{userColor fragments{text emote{emoteID}}}}}pageInfo{hasNextPage}}}}"
        at, seen, packed = int(at), set(), False
        while True:
            r = sites.web().post("https://gql.twitch.tv/gql", headers=sites.TWITCH, json={"query": q, "variables": {"v": self.item["id"], "o": at}}, timeout=12)
            r.raise_for_status()
            v = r.json()["data"]["video"]
            if not packed:
                packed, i = True, (v.get("creator") or {}).get("id", "0")
                self._packs("https://7tv.io/v3/users/twitch/" + i, "https://api.betterttv.net/3/cached/emotes/global", "https://api.betterttv.net/3/cached/users/twitch/" + i, "https://api.frankerfacez.com/v1/room/id/" + i)
            c = v.get("comments") or {"edges": [], "pageInfo": {}}
            l = [e["node"] for e in c["edges"]]
            new = [n for n in l if n["id"] not in seen]
            seen = {n["id"] for n in l}
            last = l[-1]["contentOffsetSeconds"] if l else at
            yield last, [(t, (n.get("commenter") or {}).get("displayName") or "", fragments(n["message"]["fragments"]), n["message"].get("userColor") or "") for t, n in spread(new, lambda n: n["contentOffsetSeconds"])]
            if not c["pageInfo"].get("hasNextPage"):
                return
            at = last if last > at else at + 1

    def _kick(self, at):
        slug = self.item["url"].split("/")[3]
        c = sites.web().get("https://kick.com/api/v2/channels/" + slug, timeout=12).json()
        r = sites.web().get("https://kick.com/api/v2/channels/%s/videos" % slug, timeout=15)
        r.raise_for_status()
        v = next((v for v in r.json() if (v.get("video") or {}).get("uuid") == self.item["id"]), None)
        if not v:
            raise ValueError("this stream isn't in the list anymore")
        t0 = sites.when(v["start_time"].replace(" ", "T") + "Z")
        self._packs("https://7tv.io/v3/users/kick/%s" % c["user_id"])

        def part(t):  # the site gives five seconds at a time
            r = sites.web().get("https://kick.com/api/v2/channels/%s/messages" % c["id"], params={"start_time": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t0 + t))}, timeout=12)
            r.raise_for_status()
            return (r.json().get("data") or {}).get("messages") or []
        at, seen = int(at), set()
        with ThreadPoolExecutor(4) as four:
            while at < self.item["secs"]:
                new = []
                for l in four.map(part, range(at, at + 20, 5)):
                    new += [m for m in l if m["id"] not in seen]
                    seen.update(m["id"] for m in l)
                new.sort(key=lambda m: m["created_at"])
                at += 20
                yield at, [(t, (m.get("sender") or {}).get("username", ""), kick_parts(m.get("content") or ""), ((m.get("sender") or {}).get("identity") or {}).get("color", "")) for t, m in spread(new, lambda m: sites.when(m["created_at"]) - t0)]

    def _youtube(self, at):
        h = sites.web().get("https://www.youtube.com/watch?v=" + self.item["id"], timeout=15).text
        ver = re.search(r'"INNERTUBE_CONTEXT_CLIENT_VERSION":"([^"]+)"', h)
        m = re.search(r"ytInitialData\s*=\s*(\{.+?\});\s*</script>", h, re.S)
        bar = json.loads(m.group(1))["contents"]["twoColumnWatchNextResults"].get("conversationBar", {}).get("liveChatRenderer") if m and ver else None
        if not bar:
            return  # chat was turned off, or it wasn't saved

        def ask(cont, ms):
            r = sites.web().post("https://www.youtube.com/youtubei/v1/live_chat/get_live_chat_replay?prettyPrint=false", json={"context": {"client": {"clientName": "WEB", "clientVersion": ver.group(1), "hl": "en"}}, "continuation": cont, "currentPlayerState": {"playerOffsetMs": str(int(ms))}}, timeout=15)
            r.raise_for_status()
            return r.json().get("continuationContents", {}).get("liveChatContinuation") or {}
        cont = bar["continuations"][0]["reloadContinuationData"]["continuation"]
        x = ask(cont, 0)
        try:  # "Live chat" shows everything, "Top chat" leaves things out
            cont = x["header"]["liveChatHeaderRenderer"]["viewSelector"]["sortFilterSubMenuRenderer"]["subMenuItems"][-1]["continuation"]["reloadContinuationData"]["continuation"]
        except (KeyError, IndexError):
            pass
        ms = at * 1000
        while cont:
            x, new, last = ask(cont, ms), [], ms
            for a in x.get("actions", []):
                a = a.get("replayChatItemAction") or {}
                t = int(a.get("videoOffsetTimeMsec") or 0)
                last = max(last, t)
                for b in a.get("actions", []):
                    g = youtube_message(b["addChatItemAction"]["item"]) if "addChatItemAction" in b else None
                    if g:
                        new.append((t / 1000, *g))
            if not x.get("actions"):
                return
            yield last / 1000, new
            cont, ms = next((c["liveChatReplayContinuationData"]["continuation"] for c in x.get("continuations", []) if "liveChatReplayContinuationData" in c), None), last


def spread(l, when):
    """Sites only save the second, so messages from the same second are given an even share of it."""
    out, i = [], 0
    while i < len(l):
        t, n = when(l[i]), i
        while n < len(l) and when(l[n]) == t:
            n += 1
        out += [(t + k / (n - i), l[i + k]) for k in range(n - i)]
        i = n
    return out


def fragments(l):
    return [("img", "https://static-cdn.jtvnw.net/emoticons/v2/%s/default/dark/2.0" % f["emote"]["emoteID"]) if f.get("emote") else ("text", f.get("text") or "") for f in l]


KICK_ME = str(uuid.uuid4())


def kick_ask(path, body):
    r = sites.web().post("https://web.kick.com/api/v1/realtime/" + path, json=body, headers={"Accept": "application/json", "Origin": "https://kick.com", "Referer": "https://kick.com/"}, timeout=10)
    r.raise_for_status()
    return r.json()["data"]


def kick_door():
    """Kick has two chat servers and changes their keys now and then, so ask which one to use, like its own page does."""
    try:
        for c in kick_ask("connection", {"client": {"id": KICK_ME, "type": "web"}, "capabilities": {"accepted_providers": [{"provider": "pusher"}, {"provider": "centrifugo"}]}})["connections"]:
            k = c["credentials"]
            if c["provider"] == "centrifugo" and re.match(r"wss://[\w.-]+\.kick\.com/", k["url"]):
                return "centrifugo", k["url"]
            if c["provider"] == "pusher" and re.fullmatch(r"\w+", k["app_key"]) and re.fullmatch(r"\w+", k["cluster"]):
                return "pusher", (k["cluster"], k["app_key"])
    except Exception:
        pass
    return "pusher", ("us2", "34bf7a0ff419a2a775b9")


def twitch_parts(text, emotes):
    if text.startswith("\x01ACTION "):
        text = text[8:].rstrip("\x01")
    marks = []
    for e in filter(None, emotes.split("/")):
        i, _, places = e.partition(":")
        for p in places.split(","):
            a, _, b = p.partition("-")
            if a.isdigit() and b.isdigit() and re.fullmatch(r"\w+", i):
                marks.append((int(a), int(b) + 1, i))
    out, at = [], 0
    for a, b, i in sorted(marks):
        if a >= at:
            out += [("text", text[at:a]), ("img", "https://static-cdn.jtvnw.net/emoticons/v2/%s/default/dark/2.0" % i)]
            at = b
    return out + [("text", text[at:])]


def kick_parts(text):
    out = []
    for i, x in enumerate(re.split(r"\[emote:(\d+):[^\]]*\]", text)):
        out.append(("img", "https://files.kick.com/emotes/%s/fullsize" % x) if i % 2 else ("text", x))
    return out


def youtube_message(item):
    kind, v = next(iter(item.items()))
    if kind not in ("liveChatTextMessageRenderer", "liveChatPaidMessageRenderer"):
        return None
    parts = []
    if kind == "liveChatPaidMessageRenderer":
        parts.append(("text", v.get("purchaseAmountText", {}).get("simpleText", "") + " "))
    for run in v.get("message", {}).get("runs", []):
        if "text" in run:
            parts.append(("text", run["text"]))
        elif "emoji" in run:
            e = run["emoji"]
            pics = e.get("image", {}).get("thumbnails", [])
            if e.get("isCustomEmoji") and pics:
                parts.append(("img", pics[-1]["url"]))
            else:
                parts.append(("text", e.get("emojiId", "")))
    return v.get("authorName", {}).get("simpleText", "").lstrip("@"), parts, "", kind != "liveChatTextMessageRenderer"


def packs(url, j):
    """{word: picture} out of the different emote lists"""
    out = {}
    if "7tv.io" in url:
        for e in ((j.get("emote_set") or j).get("emotes") or []):
            out[e["name"]] = "https://cdn.7tv.app/emote/%s/2x.webp" % e["id"]
    elif "betterttv" in url:
        for e in j if isinstance(j, list) else j.get("channelEmotes", []) + j.get("sharedEmotes", []):
            out[e["code"]] = "https://cdn.betterttv.net/emote/%s/2x" % e["id"]
    else:
        for s in j.get("sets", {}).values():
            for e in s.get("emoticons", []):
                out[e["name"]] = "https://cdn.frankerfacez.com/emote/%s/2" % e["id"]
    return out


# Drawing

EMOJI = re.compile("((?:[\U0001F1E6-\U0001F1FF]{2}|[0-9#*]\ufe0f?\u20e3|(?:[\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23ff\u25aa-\u27bf\u2934-\u2b55\u3030\u303d\u3297\u3299]|[\U0001F000-\U0001FAFF])[\ufe0f\U0001F3FB-\U0001F3FF]*(?:\u200d(?:[\u2600-\u27bf]|[\U0001F000-\U0001FAFF])[\ufe0f\U0001F3FB-\U0001F3FF]*)*))")
FAR = re.compile("[\u2e80-\ua4ff\uac00-\ud7ff\uf900-\ufaff\ufe30-\uffef\U00020000-\U0003ffff]")
pictures, piclock = OrderedDict(), threading.Lock()
fonts = {}


def font(kind, size):
    from PIL import ImageFont
    k = (kind, size)
    if k not in fonts:
        for p in {"bold": ("truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf", "truetype/dejavu/DejaVuSans-Bold.ttf"), "text": ("truetype/roboto/unhinted/RobotoTTF/Roboto-Medium.ttf", "truetype/dejavu/DejaVuSans.ttf"),
                  "far": ("truetype/wqy/wqy-microhei.ttc", "truetype/dejavu/DejaVuSans.ttf"), "other": ("truetype/dejavu/DejaVuSans.ttf",), "emoji": ("truetype/noto/NotoColorEmoji.ttf",)}[kind]:
            try:
                fonts[k] = ImageFont.truetype(FONTS + p, 109 if kind == "emoji" else size)
                break
            except OSError:
                fonts[k] = None
    return fonts[k]


def emote(url, size, done):
    """A picture at the right height, or None while it's still on its way."""
    k = (url, size)
    with piclock:
        if k in pictures:
            pictures.move_to_end(k)
            return pictures[k]
        pictures[k] = None
        while len(pictures) > 1500:
            pictures.popitem(last=False)

    def get():
        from PIL import Image
        try:
            r = sites.web().get(url, timeout=10)
            r.raise_for_status()
            im = Image.open(io.BytesIO(r.content[:3_000_000])).convert("RGBA")
            im = im.resize((max(1, min(size * 4, round(im.width * size / im.height))), size), Image.LANCZOS)
            with piclock:
                pictures[k] = im
            done()
        except Exception:
            pass
    pool.submit(get)
    return None


def emoji(text, size):
    from PIL import Image, ImageDraw
    k = ("emoji", text, size)
    with piclock:
        if k in pictures:
            return pictures[k]
    f, im = font("emoji", size), None
    if f:
        try:
            im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((0, 0), text, font=f, embedded_color=True)
            im = im.resize((round(136 * size / 128), size), Image.LANCZOS)
        except Exception:
            im = None
    with piclock:
        pictures[k] = im
    return im


def mark(name, dot, look, screen):
    """The site's name as a see-through picture on disk: (path, width, height)"""
    from PIL import Image, ImageDraw
    h = max(12, round(screen * look["ms"] / 100))
    px = max(9, round(h * .62))
    f, edge = font("bold", px), max(1, round(px * .07))
    w = round(h * .85 + f.getlength(name) + h * .35)
    path = os.path.join(tempfile.gettempdir(), "mark-%s-%d-%d.png" % (name, h, int(look["mo"])))
    if not os.path.exists(path):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), h / 2, fill=(10, 12, 16, 120))
        r = h * .17
        d.ellipse((h * .48 - r, h / 2 - r, h * .48 + r, h / 2 + r), fill=dot)
        d.text((h * .85, h / 2), name, font=f, fill="#f5f7fa", anchor="lm", stroke_width=edge, stroke_fill=(0, 0, 0, 160))
        im.putalpha(im.getchannel("A").point(lambda a: int(a * look["mo"] / 100)))
        im.save(path + ".tmp", "PNG")
        os.replace(path + ".tmp", path)
    return path, w, h


class View:
    """Draws a room with one look. frame() gives raw RGBA bytes."""

    def __init__(self, room, look, w, h, screen, behind=lambda: 8):
        self.behind = behind  # how many seconds chat has to wait to match the video
        self.room, self.look, self.w, self.h = room, look, w, h
        self.px = max(9, round(screen * .024 * look["size"] / 100))
        self.cache, self.key, self.bytes, self.fresh = {}, None, b"", 0

    def _again(self):
        self.fresh += 1

    def hidden(self, m):
        text = m["parts"][0][1] if m["parts"][0][0] == "text" else ""
        return self.look["clean"] and (m["name"].lower() in BOTS or text.startswith("!"))

    def frame(self, at=None):
        """at: seconds into an old stream. Without it, it's live."""
        now = time.time() - max(0, self.behind() + self.look["nudge"]) if at is None else at
        stay = self.look["stay"]
        l = [m for m in self.room.recent(now, now - (stay or 86400)) if not self.hidden(m)][-60:]
        key = (l[0]["n"] if l else 0, l[-1]["n"] if l else 0, len(l), self.fresh)
        if key == self.key:
            return self.bytes
        self.key = key
        self.bytes = self.draw(l)
        return self.bytes

    def draw(self, l):
        from PIL import Image, ImageDraw
        im = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        pad, gap, y, rows = round(self.px * .45), round(self.px * .28), self.h, []
        y -= pad
        for m in reversed(l):
            r = self.row(m, self.w - 2 * pad)
            if y - r.height < 0:
                break
            y -= r.height
            rows.append((y, r))
            y -= gap
        if rows and self.look["back"]:
            top = max(0, rows[-1][0] - pad)
            ImageDraw.Draw(im).rounded_rectangle((0, top, self.w - 1, self.h - 1), round(self.px * .5), fill=(10, 12, 16, round(255 * self.look["back"] / 100)))
        for y, r in rows:
            if self.look["solid"] < 100:
                r = r.copy()
                r.putalpha(r.getchannel("A").point(lambda a: int(a * self.look["solid"] / 100)))
            im.alpha_composite(r, (pad, y))
        keep = {m["n"] for m in l}
        self.cache = {k: v for k, v in self.cache.items() if k in keep}
        return im.tobytes()

    def pieces(self, m):
        """[(width, draw(x, y) or None for a space)]"""
        from PIL import ImageFont  # noqa: F401
        px, out, waiting = self.px, [], False
        big = round(px * 1.35)

        def word(t, kind, fill):
            for i, x in enumerate(EMOJI.split(t)):
                if i % 2:
                    e = emoji(x, round(px * 1.15))
                    if e:
                        out.append((e.width + 1, ("img", e)))
                    continue
                for run in re.findall("[\u2e80-\ua4ff\uac00-\ud7ff\uf900-\ufaff\ufe30-\uffef\U00020000-\U0003ffff]|[^\u2e80-\ua4ff\uac00-\ud7ff\uf900-\ufaff\ufe30-\uffef\U00020000-\U0003ffff]+", x):
                    k = "far" if FAR.match(run) else "other" if any(ord(c) > 0x24f and not 0x370 <= ord(c) < 0x530 and not 0x2000 <= ord(c) < 0x2070 for c in run) else kind
                    f = font(k, px)
                    while run:  # a very long word is broken up
                        n = len(run)
                        while n > 1 and f.getlength(run[:n]) > self.w * .8:
                            n = n * 3 // 4
                        out.append((f.getlength(run[:n]), ("text", run[:n], f, fill)))
                        run = run[n:]
        if self.look["from"] == "all":
            out.append((round(px * .75), ("dot", DOT[m["site"]])))
        word(m["name"], "bold", m["color"])
        word(":", "bold", m["color"])
        for p in m["parts"]:
            out.append((round(px * .27), None))
            if p[0] == "text":
                word(p[1], "text", (255, 226, 140) if m["special"] else (245, 247, 250))
            else:
                e = emote(p[1], big, self._again)
                if e:
                    out.append((e.width, ("img", e)))
                else:
                    waiting = True
                    if p[2]:
                        word(p[2], "text", (245, 247, 250))
        return out, waiting

    def row(self, m, width):
        from PIL import Image, ImageDraw
        c = self.cache.get(m["n"])
        if c and (not c[1] or c[2] == self.fresh):
            return c[0]
        items, waiting = self.pieces(m)
        lines, x = [[]], 0
        for w, d in items:
            if x + w > width and x > 0:
                lines.append([])
                x = 0
            if d is None and x == 0:
                continue
            lines[-1].append((x, w, d))
            x += w
        lh, edge = round(self.px * 1.45), max(1, round(self.px * .09))
        im = Image.new("RGBA", (width, lh * len(lines[:6])), (0, 0, 0, 0))
        g = ImageDraw.Draw(im)
        for i, line in enumerate(lines[:6]):
            mid = i * lh + lh / 2
            for x, w, d in line:
                if d is None:
                    continue
                if d[0] == "text":
                    g.text((x + edge, mid), d[1], font=d[2], fill=(*d[3], 255), anchor="lm", stroke_width=edge, stroke_fill=(0, 0, 0, 215))
                elif d[0] == "img":
                    im.alpha_composite(d[1], (min(width - 1, round(x)), max(0, round(mid - d[1].height / 2)))) if d[1].width <= width - round(x) else None
                else:
                    r = self.px * .22
                    g.ellipse((x + edge, mid - r, x + edge + 2 * r, mid + r), fill=d[1], outline=(0, 0, 0, 200))
        self.cache[m["n"]] = (im, waiting, self.fresh)
        return im
