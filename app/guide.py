"""What Plex reads: the channel list and the TV guide."""
import re, time
from datetime import datetime, timezone
from xml.sax import saxutils
from xml.sax.saxutils import quoteattr
from . import store


def escape(t):
    return saxutils.escape(re.sub(r"[^\t\n\r\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", "", t))  # XML can't hold everything people put in titles


def lineup(config, base):
    return [{"GuideNumber": str(c["num"]), "GuideName": c["name"], "HD": 1, "VideoCodec": "H264", "AudioCodec": "AAC", "URL": "%s/watch/%s" % (base, c.get("slot") or c["id"])}
            for c in sorted(config.get()["channels"], key=lambda c: c["num"]) if c["on"]]


def places(config):
    """{channel number: its id in the guide}"""
    return {c["num"]: "streamer." + (c.get("slot") or c["id"]) for c in sorted(config.get()["channels"], key=lambda c: c["num"]) if c["on"]}


def _t(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d%H%M%S +0000")


def shows(config, watch, plans, c, now=None):
    """[(start, end, title, subtitle, text, category)] for the next day"""
    now = now or time.time()
    on = {s: v for s, v in watch.state(c["id"]).items() if v}
    order = [s for s in config.usual(c, "order") if s in on]
    out, t = [], now - 3600
    if order:
        v = on[order[0]]
        game = v["game"] or next((x["game"] for x in on.values() if x["game"]), "")
        start = min(now, max(v["start"] or now - 1800, now - 12 * 3600))
        t = (int(now) // 1800 + 5) * 1800  # nobody knows when a stream ends, so say two hours or so and move it along
        out.append((start, t, "LIVE: " + v["title"], game, "Live on %s.%s" % (" and ".join(store.NAMES[s] for s in order), " " + game + "." if game else ""), game or "Live stream"))
    end = now + 26 * 3600
    if plans.wanted(c):
        for i in plans.items(c):
            a, b = i["start"], i["start"] + i["secs"]
            old = i.get("old")
            text = "An old stream by %s, on %s." % (c["name"], store.NAMES[i["site"]]) if old else "From %s on YouTube." % (c["extra_name"] or c["name"] if config.usual(c, "offline") == "extra" else c["name"])
            kind = "Rerun" if old else "Video"
            if "waits" in i:  # it starts when someone tunes in, so it fills the guide until then
                m = int(i["waits"])
                text += " Picks up where you stopped, at %d:%02d:%02d." % (m // 3600, m // 60 % 60, m % 60) if m > 20 else " Starts when you tune in."
                while t < end:
                    b = (int(t) // 10800 + 1) * 10800
                    out.append((t, b, i["title"], "", text, kind))
                    t = b
                break
            if b > t + 60 and a < end:
                out.append((max(a, t), b, i["title"], "", text, kind))
    if len(out) <= bool(order):
        while t < end:
            b = (int(t) // 10800 + 1) * 10800
            out.append((t, b, "Offline", "", "%s isn't live right now." % c["name"], "Offline"))
            t = b
    return out


def xmltv(config, watch, plans, base):
    chans = sorted([c for c in config.get()["channels"] if c["on"]], key=lambda c: c["num"])
    x = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv generator-info-name="Streamer TV">']
    for c in chans:
        x.append('<channel id="streamer.%s"><display-name>%s</display-name><display-name>%d</display-name><icon src=%s/></channel>' % (c.get("slot") or c["id"], escape(c["name"]), c["num"], quoteattr("%s/img/%s.jpg" % (base, c["id"]))))
    for c in chans:
        for a, b, title, sub, text, cat in shows(config, watch, plans, c):
            x.append('<programme start="%s" stop="%s" channel="streamer.%s"><title>%s</title>%s<desc>%s</desc><category>%s</category><icon src=%s/>%s</programme>' % (
                _t(a), _t(b), c.get("slot") or c["id"], escape(title), "<sub-title>%s</sub-title>" % escape(sub) if sub else "", escape(text), escape(cat), quoteattr("%s/img/%s.jpg" % (base, c["id"])), "<live/>" if title.startswith("LIVE: ") else ""))
    x.append("</tv>")
    return "\n".join(x).encode("utf-8", "xmlcharrefreplace")
