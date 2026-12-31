"""Asks Twitch, Kick and YouTube who is live. Nothing here needs an account."""
import html, json, re, subprocess, threading, time
from datetime import datetime, timezone
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36", "Accept-Language": "en"}
TWITCH = {"Client-ID": "kimne78kx3ncx6brgo4mv6wki5h1ko"}  # the public id Twitch's own website uses
local = threading.local()


class NotFound(Exception):
    pass


def web():
    if not hasattr(local, "s"):
        local.s = requests.Session()
        local.s.headers.update(UA)
        local.s.cookies.set("SOCS", "CAI", domain=".youtube.com")  # skips the cookie question in some countries
    return local.s


def when(text):
    try:
        d = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return 0  # not known


def live(title, start, game="", viewers=0, video=""):
    return {"title": re.sub(r"\s+", " ", title or "").strip()[:200] or "Live", "start": start, "game": (game or "")[:80], "viewers": viewers or 0, "video": video}


def twitch(logins):
    """{login: {"name", "image", "live"}}; a login that doesn't exist is left out."""
    out = {}
    for i in range(0, len(logins), 50):
        q = "query{users(logins:%s){login displayName profileImageURL(width:300) stream{title type createdAt viewersCount game{name}}}}" % json.dumps(logins[i:i + 50])
        r = web().post("https://gql.twitch.tv/gql", headers=TWITCH, json={"query": q}, timeout=12)
        r.raise_for_status()
        for u in r.json()["data"]["users"]:
            if u:
                s = u["stream"]
                out[u["login"].lower()] = {"id": u["login"].lower(), "name": u["displayName"], "image": u["profileImageURL"],
                                           "live": live(s["title"], when(s["createdAt"]), (s["game"] or {}).get("name"), s["viewersCount"]) if s and s["type"] == "live" else None}
    return out


def kick(slug):
    r = web().get("https://kick.com/api/v2/channels/" + slug, timeout=12)
    if r.status_code == 404:
        raise NotFound
    r.raise_for_status()
    j = r.json()
    s = j.get("livestream") or {}
    cats = s.get("categories") or [{}]
    return {"id": j["slug"], "name": j["user"]["username"], "image": j["user"].get("profile_pic") or "",
            "live": live(s.get("session_title"), when(s.get("start_time") or s.get("created_at")), cats[0].get("name"), s.get("viewer_count")) if s.get("is_live") else None}


def _find(pattern, text):
    m = re.search(pattern, text)
    return html.unescape(m.group(1)) if m else ""


def youtube(ref):
    """ref is a channel id (UC...) or a @handle. The /live page is the live video if there is one, and the channel page if not."""
    r = web().get("https://www.youtube.com/%s/live" % (ref if ref.startswith("@") else "channel/" + ref), timeout=15)
    if r.status_code == 404:
        raise NotFound
    r.raise_for_status()
    t = r.text
    video = _find(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})', t)
    if not video:
        cid = _find(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})', t)
        if not cid:
            raise ValueError("YouTube's page looked different than usual")
        return {"id": cid, "name": _find(r'<meta property="og:title" content="([^"]*)', t), "image": _find(r'<meta property="og:image" content="([^"]*)', t), "live": None}
    cid = _find(r'"channelId":"(UC[\w-]{22})"', t)
    on = '"isLive":true' in t and '"isLiveContent":true' in t and '"isUpcoming":true' not in t
    m = re.search(r'"videoViewCountRenderer":\{"viewCount":\{(?:"simpleText":"|"runs":\[\{"text":")([\d,]+)', t)
    return {"id": cid, "name": _find(r'"ownerChannelName":"([^"]*)"', t) or _find(r'"author":"([^"]*)"', t), "image": "",
            "live": live(_find(r'<meta property="og:title" content="([^"]*)', t), when(_find(r'"startTimestamp":"([^"]+)', t)), "", int(m.group(1).replace(",", "")) if m else 0, video) if on else None}


def youtube_page(ref):
    """The channel's own page, for its name and picture."""
    r = web().get("https://www.youtube.com/" + (ref if ref.startswith("@") else "channel/" + ref), timeout=15)
    if r.status_code == 404:
        raise NotFound
    r.raise_for_status()
    cid = _find(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})', r.text)
    if not cid:
        raise NotFound
    return {"id": cid, "name": _find(r'<meta property="og:title" content="([^"]*)', r.text), "image": _find(r'<meta property="og:image" content="([^"]*)', r.text),
            "handle": _find(r'"(?:canonicalBaseUrl|vanityChannelUrl)":"(?:https?://www\.youtube\.com)?/(@[^"/]+)', r.text)}


def youtube_owner(video):
    r = web().get("https://www.youtube.com/watch?v=" + video, timeout=15)
    cid = _find(r'"channelId":"(UC[\w-]{22})"', r.text)
    if not cid:
        raise NotFound
    return cid


def read_link(text):
    """What someone pasted -> (site, reference). A plain name gives (None, name)."""
    t = text.strip().strip("/")
    m = re.match(r"(?:https?://)?(?:www\.|m\.)?(twitch\.tv|kick\.com|youtube\.com|youtu\.be)/([^?#]*)(?:\?([^#]*))?", t, re.I)
    if not m:
        if re.fullmatch(r"(https?://)?(www\.|m\.)?(twitch\.tv|kick\.com|youtube\.com|youtu\.be)", t, re.I):
            raise ValueError("That link has no streamer in it")
        if re.fullmatch(r"@?[\w.-]{2,40}", t):
            return (None, t.lstrip("@"))
        if "/" in t or "." in t:
            raise ValueError("That isn't a Twitch, Kick or YouTube link")
        raise ValueError("Paste a link, or type the streamer's name without spaces")
    host, path, query = m.group(1).lower(), [p for p in m.group(2).split("/") if p], m.group(3) or ""
    v = re.search(r"(?:^|&)v=([\w-]{11})", query)
    if host == "youtu.be" and path:
        return ("youtube", "video:" + path[0])
    if host == "youtube.com":
        if v:
            return ("youtube", "video:" + v.group(1))
        if path and path[0].startswith("@"):
            return ("youtube", path[0])
        if len(path) > 1 and path[0] == "channel":
            return ("youtube", path[1])
        if len(path) > 1 and path[0] == "live":
            return ("youtube", "video:" + path[1])
        if len(path) > 1 and path[0] in ("c", "user"):
            return ("youtube", "@" + path[1])
        raise ValueError("Open the YouTube channel's page and copy that link")
    if not path or not re.fullmatch(r"[\w-]{2,40}", path[0]):
        raise ValueError("That link has no streamer in it")
    return ("twitch" if host == "twitch.tv" else "kick", path[0].lower())


def look(site, ref):
    """One streamer on one site: {"site", "id", "name", "image", "handle", "live"}"""
    if site == "twitch":
        r = twitch([ref.lower()]).get(ref.lower())
        if not r:
            raise NotFound
    elif site == "kick":
        r = kick(ref.lower())
    else:
        if ref.startswith("video:"):
            ref = youtube_owner(ref[6:])
        r = youtube_page(ref)
        try:
            r["live"] = youtube(r["id"])["live"]
        except Exception:
            r["live"] = None
    return {"handle": "", **r, "site": site}


def videos(cid, count=40):
    """The channel's newest normal videos: [{"id", "title", "secs"}]"""
    p = subprocess.run(["yt-dlp", "--flat-playlist", "--no-warnings", "-I", "1:%d" % count, "--print", "%(id)s\t%(duration)s\t%(live_status)s\t%(availability)s\t%(title)s",
                        "https://www.youtube.com/channel/%s/videos" % cid], capture_output=True, text=True, timeout=90)
    out = []
    for line in p.stdout.splitlines():
        v = line.split("\t", 4)
        if len(v) == 5 and re.fullmatch(r"\d+(\.0)?", v[1]) and float(v[1]) >= 60 and v[2] not in ("is_live", "is_upcoming") and v[3] not in ("subscriber_only", "premium_only", "needs_auth", "private"):
            out.append({"id": v[0], "title": v[4][:200], "secs": int(float(v[1]))})
    if not out and p.returncode:
        raise RuntimeError((p.stderr.strip().splitlines() or ["yt-dlp failed"])[-1][:200])
    return out


def sponsors(video):
    """The parts of a video people marked as sponsors: [[from, to]]"""
    r = web().get("https://sponsor.ajay.app/api/skipSegments", params={"videoID": video, "categories": '["sponsor","selfpromo"]', "actionType": "skip"}, timeout=8)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    out = []
    for a, b in sorted(x["segment"] for x in r.json()):
        if out and a <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], b)
        elif b - a > 2:
            out.append([a, b])
    return out
