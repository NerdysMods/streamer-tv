"""What Plex reads: the channel list and the TV guide."""
import re, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from xml.sax import saxutils
from xml.sax.saxutils import quoteattr
from . import sites, store


def escape(t):
    return saxutils.escape(re.sub(r"[^\t\n\r\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", "", t))  # XML can't hold everything people put in titles


def lineup(config, base):
    return [{"GuideNumber": str(c["num"]), "GuideName": c["name"], "HD": 1, "VideoCodec": "H264", "AudioCodec": "AAC", "URL": "%s/watch/%s" % (base, c.get("slot") or c["id"])}
            for c in sorted(config.get()["channels"], key=lambda c: c["num"]) if c["on"]]


def places(config):
    """{channel number: its id in the guide}"""
    return {c["num"]: "streamer." + (c.get("slot") or c["id"]) for c in sorted(config.get()["channels"], key=lambda c: c["num"]) if c["on"]}


LIVE = "\u25cf LIVE: "  # a plain dot, because TVs like Roku leave emojis out


def on_air(title):
    """The title with the dot in front, and without a second LIVE if they typed one themselves."""
    return LIVE + (re.sub(r"^\W*LIVE\s*(?:[!:|\u2013\u2014\]\)\U0001F534]+|-(?=\s))\s*", "", title, flags=re.I).strip() or title)


def _t(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def shows(config, watch, plans, c, now=None):
    """[(start, end, title, subtitle, text, category, picture)] for the next day. A picture is an address, ("video" or "live", YouTube's id), or nothing."""
    now = now or time.time()
    on = {s: v for s, v in watch.state(c["id"]).items() if v}
    order = [s for s in config.usual(c, "order") if s in on]
    out, t = [], now - 3600
    if order:
        v = on[order[0]]
        game = v["game"] or next((x["game"] for x in on.values() if x["game"]), "")
        start = min(now, max(v["start"] or now - 1800, now - 12 * 3600))
        t = (int(now) // 1800 + 5) * 1800  # nobody knows when a stream ends, so say two hours or so and move it along
        out.append((start, t, on_air(v["title"]), game, "Live on %s.%s" % (" and ".join(store.NAMES[s] for s in order), " " + game + "." if game else ""), game or "Live stream", ("live", v["video"]) if v["video"] else v.get("pic", "")))
    end = now + 26 * 3600
    if plans.wanted(c):
        for i in plans.items(c):
            a, b = i["start"], i["start"] + i["secs"]
            old = i.get("old")
            text = "An old stream by %s, on %s." % (c["name"], store.NAMES[i["site"]]) if old else "From %s on YouTube." % (c["extra_name"] or c["name"] if config.usual(c, "offline") == "extra" else c["name"])
            kind = "Rerun" if old else "Video"
            pic = ("video", i["id"]) if i["site"] == "youtube" else i.get("pic", "")
            if "waits" in i:  # it starts when someone tunes in, so it fills the guide until then
                m = int(i["waits"])
                text += " Picks up where you stopped, at %d:%02d:%02d." % (m // 3600, m // 60 % 60, m % 60) if m > 20 else " Starts when you tune in."
                while t < end:
                    b = (int(t) // 10800 + 1) * 10800
                    out.append((t, b, i["title"], "", text, kind, pic))
                    t = b
                break
            if b > t + 60 and a < end:
                out.append((max(a, t), b, i["title"], "", text, kind, pic))
    if len(out) <= bool(order):
        while t < end:
            b = (int(t) // 10800 + 1) * 10800
            out.append((t, b, "Offline", "", "%s isn't live right now." % c["name"], "Offline", ""))
            t = b
    return out


def _pictures(wanted, posters):
    """wanted: {(picture from shows(), is it live, the streamer's own picture)}. Gives the <icon> for each.
    Plex only loads pictures from the internet, not from your own network."""
    stop = time.time() + 12  # Plex is waiting for the guide. What isn't done by then gets a simpler picture, and is ready next time

    def one(want):
        pic, on, face = want
        try:
            if time.time() < stop and isinstance(pic, tuple):
                pic = sites.thumbnail(pic[1], pic[0] == "live")
        except Exception:
            pic = ""
        pic = pic if isinstance(pic, str) else ""
        url, now = pic or face, ""
        if pic and on:
            now = ("&" if "?" in pic else "?") + "t=%d" % (time.time() // 900)  # it changes all the time, and Plex keeps what it has seen
        try:
            if posters and url.startswith("https://") and not url.startswith("https://web.kick.com/") and time.time() < stop:  # wsrv.nl can't get Kick's live pictures
                return '<icon src=%s width="600" height="900"/>' % quoteattr(sites.poster(url, now))
        except Exception as e:
            print("poster:", str(e)[:120], flush=True)
        return '<icon src=%s%s/>' % (quoteattr(url + now), ' width="1280" height="720"' if pic else "")
    wanted = list(wanted)
    with ThreadPoolExecutor(12) as pool:
        return dict(zip(wanted, pool.map(one, wanted)))


def xmltv(config, watch, plans, base):
    chans = sorted([c for c in config.get()["channels"] if c["on"]], key=lambda c: c["num"])
    x = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv generator-info-name="Streamer TV">']
    face = lambda c: c["image"] if c["image"].startswith("https://") else "%s/img/%s.jpg" % (base, c["id"])
    for c in chans:
        x.append('<channel id="streamer.%s"><display-name>%s</display-name><display-name>%d</display-name><icon src=%s/></channel>' % (c.get("slot") or c["id"], escape(c["name"]), c["num"], quoteattr(face(c))))
    all_ = [(c, s) for c in chans for s in shows(config, watch, plans, c)]
    want = lambda c, s: (s[6], s[2].startswith(LIVE), face(c))
    icons = _pictures({want(c, s) for c, s in all_}, config.get()["posters"])
    for c, s in all_:
        a, b, title, sub, text, cat, _ = s
        icon = icons[want(c, s)]
        x.append('<programme start="%s" stop="%s" channel="streamer.%s"><title>%s</title>%s<desc>%s</desc><category>%s</category>%s%s</programme>' % (
            _t(a), _t(b), c.get("slot") or c["id"], escape(title), "<sub-title>%s</sub-title>" % escape(sub) if sub else "", escape(text), escape(cat), icon, "<live/>" if title.startswith(LIVE) else ""))
    x.append("</tv>")
    return "\n".join(x).encode("utf-8", "xmlcharrefreplace")
