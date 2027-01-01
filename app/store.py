"""Settings and small state files, kept in the /data volume."""
import copy, json, os, secrets, threading

DATA = os.environ.get("DATA_DIR", "/data")
LOCK = threading.RLock()
SITES = ("youtube", "twitch", "kick")
NAMES = {"youtube": "YouTube", "twitch": "Twitch", "kick": "Kick"}
QUALITY = ("1080p60", "1080p30", "720p60", "720p30", "480p", "360p")
# x, y, w, h: percent of the screen. size: text size in percent. back: how dark the background is. from: same (the site you watch) or all
# nudge: chat is held back to match the video by itself; this adds or takes away seconds. solid: the text, in percent. stay: seconds until a message fades, 0 for never. clean: hide bots and !commands
LOOK = {"x": 71, "y": 4, "w": 28, "h": 62, "size": 100, "back": 35, "from": "same", "nudge": 0, "solid": 100, "stay": 0, "clean": True,
        "mx": 2, "my": 90, "ms": 5, "mo": 60}  # the site's name: where, how tall (percent of the screen) and how solid (percent)
DEFAULTS = {
    "password": None,          # salted hash, set on the first visit
    "device": "",              # made up once, so Plex always sees the same tuner
    "channels": [],            # see CHANNEL
    "order": list(SITES),      # which site to use when a streamer is live on more than one
    "quality": "1080p60",      # the highest quality to use
    "offline": "smart",        # smart: old streams or YouTube videos, whichever they make more of. auto: their YouTube videos, or old streams if there are none. first: old streams first, or YouTube videos if there are none. screen: an "offline" picture. streams or videos: only that
    "plex_stale": False,       # channels changed, and Plex wasn't told yet
    "plex_at": "",             # where Plex last asked from, to make a link to it
    "resume": True,            # old streams and videos: pick up where you left off. "random": the same, in any order. False: a schedule that keeps going, like real TV
    "parts": True,             # play an episode's "Part 1", "Part 2" and so on in order
    "posters": True,           # show whole thumbnails in Plex, shaped like posters by wsrv.nl
    "sponsors": True,          # skip the parts of videos that SponsorBlock's users marked as sponsors
    "max": 3,                  # streams at once
    "chat": False,             # show chat over live streams
    "mark": False,             # show the site's name on the picture
    "look": dict(LOOK),        # how both look
    "plex": {"url": "", "token": ""},
    "ntfy": {"on": False, "url": "", "token": ""},
}
# None means "same as the usual setting"
# slot: the place Plex knows. It belongs to the number, not to the streamer, so moving streamers around doesn't confuse Plex
CHANNEL = {"id": "", "slot": "", "num": 0, "name": "", "image": "", "youtube": "", "handle": "", "twitch": "", "kick": "",
           "extra": "", "extra_name": "", "extra_handle": "",  # another YouTube channel to play while they're offline
           "order": None, "quality": None, "offline": None, "resume": None, "parts": None, "chat": None, "mark": None, "look": None, "notify": True, "on": True, "verified": False}


def path(name):
    return os.path.join(DATA, name)


def read_json(name, default):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(name, value):
    """Write to a temp file first, so a power cut can't leave half a file behind."""
    with LOCK:
        os.makedirs(DATA, exist_ok=True)
        tmp = path(name) + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(value, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path(name))


def _merge(base, extra):
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        out[k] = _merge(out[k], v) if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


class Config:
    def __init__(self):
        self.d = _merge(DEFAULTS, read_json("config.json", {}))
        self.d["channels"] = [{**CHANNEL, **c, "slot": c.get("slot") or c["id"]} for c in self.d["channels"]]
        if not self.d["device"]:
            self.d["device"] = "7" + secrets.token_hex(4)[:7].upper()
            self.save()

    def save(self):
        write_json("config.json", self.d)

    def get(self):
        with LOCK:
            return copy.deepcopy(self.d)

    def update(self, **parts):
        with LOCK:
            self.d.update(parts)
            self.save()

    def channel(self, cid):
        with LOCK:
            return next((dict(c) for c in self.d["channels"] if c["id"] == cid), None)

    def place(self, slot):
        """Who is on this place now?"""
        with LOCK:
            return next((dict(c) for c in self.d["channels"] if (c.get("slot") or c["id"]) == slot), None)

    def usual(self, c, key):
        """A channel's own setting, or the usual one. A site order keeps only the sites the streamer has."""
        with LOCK:
            v = c.get(key) if c.get(key) is not None else self.d[key]
        return [s for s in v if c.get(s)] if key == "order" else v
