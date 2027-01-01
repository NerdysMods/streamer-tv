"""Asks Twitch, Kick and YouTube who is live. Nothing here needs an account."""
import html, io, json, math, re, subprocess, threading, time
from datetime import datetime, timezone
from urllib.parse import quote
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


thumbs, colors = {}, {}


def when(text):
    try:
        d = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return 0  # not known


def live(title, start, game="", viewers=0, video="", pic=""):
    return {"title": re.sub(r"\s+", " ", title or "").strip()[:200] or "Live", "start": start, "game": (game or "")[:80], "viewers": viewers or 0, "video": video, "pic": pic if str(pic).startswith("https://") else ""}


def _twitch_user(u):
    s = u["stream"]
    return {"id": u["login"].lower(), "name": u["displayName"], "image": u["profileImageURL"], "verified": bool((u.get("roles") or {}).get("isPartner")), "fans": (u.get("followers") or {}).get("totalCount") or 0,
            "live": live(s["title"], when(s["createdAt"]), (s["game"] or {}).get("name"), s["viewersCount"], pic="https://static-cdn.jtvnw.net/previews-ttv/live_user_%s-1280x720.jpg" % u["login"].lower()) if s and s["type"] == "live" else None}


def twitch(logins):
    """{login: {"name", "image", "verified", "fans", "live"}}; a login that doesn't exist is left out."""
    out = {}
    for i in range(0, len(logins), 50):
        q = "query{users(logins:%s){login displayName profileImageURL(width:300) followers{totalCount} roles{isPartner} stream{title type createdAt viewersCount game{name}}}}" % json.dumps(logins[i:i + 50])
        r = web().post("https://gql.twitch.tv/gql", headers=TWITCH, json={"query": q}, timeout=12)
        r.raise_for_status()
        out.update({u["login"].lower(): _twitch_user(u) for u in r.json()["data"]["users"] if u})
    return out


def kick(slug):
    r = web().get("https://kick.com/api/v2/channels/" + slug, timeout=12)
    if r.status_code == 404:
        raise NotFound
    r.raise_for_status()
    j = r.json()
    s = j.get("livestream") or {}
    cats = s.get("categories") or [{}]
    return {"id": j["slug"], "name": j["user"]["username"], "image": j["user"].get("profile_pic") or "", "verified": bool(j.get("verified")), "fans": j.get("followers_count") or j.get("followersCount") or 0,
            "live": live(s.get("session_title"), when(s.get("start_time") or s.get("created_at")), cats[0].get("name"), s.get("viewer_count"), pic="https://web.kick.com/api/v1/channels/%s/thumbnail.jpeg?height=720" % j["id"] if j.get("id") else "") if s.get("is_live") else None}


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
            "live": live(_find(r'<meta property="og:title" content="([^"]*)', t) or _find(r'<meta name="title" content="([^"]*)', t), when(_find(r'"startTimestamp":"([^"]+)', t)), "", int(m.group(1).replace(",", "")) if m else 0, video) if on else None}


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
    """What someone pasted -> (site, reference), or (None, name) if it isn't a link."""
    t = text.strip().strip("/").strip()
    m = re.match(r"(?:https?://)?(?:www\.|m\.)?(twitch\.tv|kick\.com|youtube\.com|youtu\.be)(?:/([^?#]*))?(?:\?([^#]*))?", t, re.I)
    if not m:
        if re.match(r"https?://", t) or "/" in t:
            raise ValueError("That isn't a Twitch, Kick or YouTube link")
        if len(plain(t)) < 2:
            raise ValueError("Type a bit more of the name")
        return (None, t.lstrip("@")[:60])
    host, path, query = m.group(1).lower(), [p for p in (m.group(2) or "").split("/") if p], m.group(3) or ""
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


def plain(t):
    """A name without spaces, capitals and punctuation, to compare names from different sites."""
    return re.sub(r"[\W_]", "", str(t).lower())


def look(site, ref):
    """One streamer on one site: {"site", "id", "name", "image", "handle", "verified", "fans", "live"}"""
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
        try:  # the search page is the one that says who is verified
            r.update({k: v for x in youtube_search(r["handle"] or r["name"]) if x["id"] == r["id"] for k, v in x.items() if k in ("verified", "fans")})
        except Exception:
            pass
    return {"handle": "", "verified": False, "fans": 0, **r, "site": site}


def count(text):
    """"1.2M subscribers" -> 1200000"""
    m = re.match(r"([\d.,]+)\s*([KMB]?)", text or "")
    return int(float(m.group(1).replace(",", "") or 0) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)]) if m and m.group(1).strip(".,") else 0


def _walk(o, key):
    if isinstance(o, dict):
        if key in o and isinstance(o[key], dict):
            yield o[key]
        for v in o.values():
            yield from _walk(v, key)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, key)


def youtube_search(text):
    r = web().get("https://www.youtube.com/results", params={"search_query": text, "sp": "EgIQAg=="}, timeout=15)
    r.raise_for_status()
    m = re.search(r"var ytInitialData = (\{.+?\});</script>", r.text, re.S)
    out = []
    for c in _walk(json.loads(m.group(1)), "channelRenderer") if m else []:
        if not c.get("channelId"):
            continue
        said = [(c.get(k) or {}).get("simpleText", "") for k in ("subscriberCountText", "videoCountText")]
        base = c.get("navigationEndpoint", {}).get("browseEndpoint", {}).get("canonicalBaseUrl", "")
        pic = ((c.get("thumbnail") or {}).get("thumbnails") or [{}])[-1].get("url", "")
        out.append({"site": "youtube", "id": c["channelId"], "name": c.get("title", {}).get("simpleText", ""), "image": "https:" + pic if pic.startswith("//") else pic, "handle": base[1:] if base.startswith("/@") else "",
                    "verified": "BADGE_STYLE_TYPE_VERIFIED" in json.dumps(c.get("ownerBadges", [])), "fans": next((count(s) for s in said if "subscriber" in s), 0), "live": None})
    return out


def twitch_search(text):
    words = list(dict.fromkeys([text, re.sub(r"[^\w]", "", text), re.sub(r"\s+", "_", text.strip())]))
    parts = "".join("s%d:searchUsers(userQuery:%s,first:10){edges{node{...U}}} " % (i, json.dumps(w)) for i, w in enumerate(words))
    logins = [w.lower() for w in words if re.fullmatch(r"\w{2,25}", w)]
    q = "query{%s users(logins:%s){...U}} fragment U on User{login displayName profileImageURL(width:300) followers{totalCount} roles{isPartner} stream{title type createdAt viewersCount game{name}}}" % (parts, json.dumps(logins))
    r = web().post("https://gql.twitch.tv/gql", headers=TWITCH, json={"query": q}, timeout=12)
    r.raise_for_status()
    d, out = r.json().get("data") or {}, {}
    for u in [e["node"] for k, v in d.items() if k != "users" and v for e in v["edges"]] + list(d.get("users") or []):
        if u:
            out[u["login"].lower()] = {"site": "twitch", "handle": "", **_twitch_user(u)}
    return list(out.values())


def kick_search(text):
    out = {}
    for w in dict.fromkeys([re.sub(r"[^\w-]", "", text), text]):
        if len(w) < 3:
            continue
        r = web().get("https://kick.com/api/search", params={"searched_word": w}, timeout=12)
        r.raise_for_status()
        for c in r.json().get("channels") or []:
            u = c.get("user") or {}
            if not c.get("is_banned"):
                out[c["slug"]] = {"site": "kick", "id": c["slug"], "name": u.get("username") or c["slug"], "image": u.get("profile_pic") or u.get("profilePic") or "", "handle": "", "verified": bool(c.get("verified")),
                                  "fans": c.get("followersCount") or c.get("followers_count") or 0, "live": None}
    slug = re.sub(r"[^\w-]", "", text).lower()
    if slug and slug not in out:
        try:
            out[slug] = {"site": "kick", "handle": "", **kick(slug)}
        except NotFound:
            pass
    return list(out.values())


def search(site, text):
    """The most likely channels on one site, best first."""
    want = plain(text)

    def score(x):
        names = {plain(x["name"]), plain(x["id"]), plain(x["handle"])}
        near = 3 if want in names else 1.5 if any(n.startswith(want) for n in names) else 1 if any(want in n for n in names) else 0
        return near + 2 * x["verified"] + min(4, math.log10(x["fans"] + 1) / 2)
    found = {"youtube": youtube_search, "twitch": twitch_search, "kick": kick_search}[site](text)
    good = [x for x in found if any(want in plain(n) or len(plain(n)) > 3 and plain(n) in want for n in (x["name"], x["id"], x["handle"]) if n)]
    for x in good:
        x["same"] = want in (plain(x["name"]), plain(x["id"]), plain(x["handle"]))
    return sorted(good, key=score, reverse=True)[:8]


def _youtube_list(cid, tab, count, shortest):
    p = subprocess.run(["yt-dlp", "--flat-playlist", "--no-warnings", "--extractor-args", "youtubetab:approximate_date", "-I", "1:%d" % count, "--print", "%(id)s\t%(duration)s\t%(live_status)s\t%(availability)s\t%(timestamp)s\t%(title)s",
                        "https://www.youtube.com/channel/%s/%s" % (cid, tab)], capture_output=True, text=True, timeout=90)
    out = []
    for line in p.stdout.splitlines():
        v = line.split("\t", 5)
        if len(v) == 6 and re.fullmatch(r"\d+(\.\d+)?", v[1]) and float(v[1]) >= shortest and v[2] not in ("is_live", "is_upcoming") and v[3] not in ("subscriber_only", "premium_only", "needs_auth", "private"):
            out.append({"id": v[0], "site": "youtube", "url": "https://www.youtube.com/watch?v=" + v[0], "title": v[5][:200], "secs": int(float(v[1])), "date": int(float(v[4])) if re.fullmatch(r"\d+(\.\d+)?", v[4]) else 0})
    if not out and p.returncode and "does not have a" not in p.stderr:
        raise RuntimeError((p.stderr.strip().splitlines() or ["yt-dlp failed"])[-1][:200])
    return out


def videos(cid, count=40):
    """The channel's newest normal videos: [{"id", "site", "url", "title", "secs", "date"}]. YouTube's dates are rough ones, like "2 weeks ago"."""
    return _youtube_list(cid, "videos", count, 60)


def streams(site, ref, count=15):
    """Earlier live streams that can still be watched, newest first."""
    if site == "youtube":
        return _youtube_list(ref, "streams", count, 300)
    if site == "twitch":
        q = 'query{user(login:%s){videos(first:%d,type:ARCHIVE,sort:TIME){edges{node{id title lengthSeconds status createdAt previewThumbnailURL(width:1280,height:720)}}}}}' % (json.dumps(ref), count)
        r = web().post("https://gql.twitch.tv/gql", headers=TWITCH, json={"query": q}, timeout=12)
        r.raise_for_status()
        l = [e["node"] for e in ((r.json()["data"]["user"] or {}).get("videos") or {}).get("edges", [])]
        return [{"id": v["id"], "site": site, "url": "https://www.twitch.tv/videos/" + v["id"], "title": live(v["title"], 0)["title"], "secs": v["lengthSeconds"], "date": when(v.get("createdAt")), "pic": "" if "404_processing" in (v.get("previewThumbnailURL") or "") else v.get("previewThumbnailURL") or ""} for v in l if v["status"] == "RECORDED" and v["lengthSeconds"] >= 300]
    r = web().get("https://kick.com/api/v2/channels/%s/videos" % ref, timeout=15)
    r.raise_for_status()
    out = []
    for v in r.json()[:count]:
        uid = (v.get("video") or {}).get("uuid", "")
        if uid and not v.get("is_live") and (v.get("duration") or 0) >= 300_000 and not (v.get("video") or {}).get("deleted_at") and not (v.get("video") or {}).get("is_private"):
            out.append({"id": uid, "site": site, "url": "https://kick.com/%s/videos/%s" % (ref, uid), "title": live(v.get("session_title"), 0)["title"], "secs": v["duration"] // 1000, "date": when(v.get("start_time") or v.get("created_at"))})
    return out


def thumbnail(video, on=False):
    """The best wide picture YouTube has for a video. Not every video has a big one."""
    if (video, on) not in thumbs:
        big = "https://i.ytimg.com/vi/%s/maxresdefault%s.jpg" % (video, "_live" if on else "")
        thumbs[video, on] = big if web().head(big, timeout=6).status_code == 200 else "https://i.ytimg.com/vi/%s/mqdefault%s.jpg" % (video, "_live" if on else "")
        if len(thumbs) > 3000:
            thumbs.pop(next(iter(thumbs)))
    return thumbs[video, on]


def poster(url, now=""):
    """The address of the same picture in the shape of a poster, whole, on a color that goes with it. Plex cuts off the sides of wide
    ones, and it only loads pictures from the internet, so wsrv.nl makes them. now is added for pictures that keep changing."""
    if url not in colors:
        from PIL import Image
        r = web().get(url.replace("/maxresdefault", "/mqdefault").replace("-1280x720.jpg", "-320x180.jpg"), timeout=6)  # a small one will do for the color
        r.raise_for_status()
        total, sum_ = 0, [0, 0, 0]
        with Image.open(io.BytesIO(r.content)) as im:
            raw = im.convert("RGB").resize((32, 18)).tobytes()
            for p in (raw[i:i + 3] for i in range(0, len(raw), 3)):
                w = ((max(p) - min(p)) / 255) ** 2 + .0005  # strong colors count most
                total, sum_ = total + w, [a + b * w for a, b in zip(sum_, p)]
        k = 82 / max(1, max(sum_) / total)
        colors[url] = "%02x%02x%02x" % tuple(min(255, int(a / total * k)) for a in sum_)
        if len(colors) > 3000:
            colors.pop(next(iter(colors)))
    return "https://wsrv.nl/?url=" + quote(url + now, safe="") + "&w=600&h=900&fit=contain&output=jpg&cbg=" + colors[url]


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
