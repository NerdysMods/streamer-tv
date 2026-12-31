"""Keeps Plex up to date, if you connected it: switches on new channels and reloads the guide."""
import re
from urllib.parse import urlencode
import requests

PINS = "https://plex.tv/api/v2/pins"


def ask(conf, method, path, **params):
    try:
        r = requests.request(method, conf["plex"]["url"].rstrip("/") + path, params=params, headers={"X-Plex-Token": conf["plex"]["token"], "Accept": "application/json"}, timeout=20)
    except requests.RequestException:
        raise ValueError("Can't reach Plex at that address") from None
    if r.status_code in (401, 403):
        raise ValueError("Plex didn't accept that. Connect with the account that owns the server")
    if r.status_code == 404:
        raise ValueError("That address isn't a Plex server, or it's too old")
    r.raise_for_status()
    try:
        return r.json().get("MediaContainer", {})
    except ValueError:
        return {}


def me(conf):
    return {"Accept": "application/json", "X-Plex-Product": "Streamer TV", "X-Plex-Client-Identifier": "streamer-tv-" + conf["device"].lower()}


def start(conf):
    """Begin signing in on Plex's own page. Returns (id, code, the page's address)"""
    try:
        r = requests.post(PINS, params={"strong": "true"}, headers=me(conf), timeout=15)
        r.raise_for_status()
        j = r.json()
        pin, code = int(j["id"]), str(j["code"])
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise ValueError("plex.tv didn't answer. Try again in a minute") from None
    return pin, code, "https://app.plex.tv/auth#?" + urlencode({"clientID": me(conf)["X-Plex-Client-Identifier"], "code": code, "context[device][product]": "Streamer TV"})


def claimed(conf, pin, code):
    """The key Plex gives once you approved it on that page, or "" while it's waiting."""
    try:
        r = requests.get("%s/%d" % (PINS, pin), params={"code": code}, headers=me(conf), timeout=15)
    except requests.RequestException:
        return ""
    if r.status_code == 404:
        raise ValueError("That took too long. Press Connect Plex again")
    try:
        return str(r.json().get("authToken") or "")
    except ValueError:
        return ""


def base(conf):
    return conf["plex"]["url"].rstrip("/") or (conf["plex_at"] and "http://%s:32400" % conf["plex_at"])


def find(conf):
    """Plex's settings page for live TV, or "" if it isn't known where Plex is. Needs no token."""
    for base in filter(None, (conf["plex"]["url"].rstrip("/"), conf["plex_at"] and "http://%s:32400" % conf["plex_at"])):
        try:
            r = requests.get(base + "/identity", headers={"Accept": "application/json"}, timeout=4)
            me = r.json()["MediaContainer"]["machineIdentifier"]
        except (requests.RequestException, ValueError, KeyError, TypeError):
            continue
        if re.fullmatch(r"\w{8,80}", str(me)):
            return "%s/web/index.html#!/settings/server/%s/manage/dvr" % (base, me)
    return ""


def ours(conf):
    """The guides (DVRs) in Plex that use this tuner: [(guide key, device)]"""
    out = []
    for d in ask(conf, "GET", "/livetv/dvrs").get("Dvr", []):
        for dev in d.get("Device", []):
            if conf["device"].lower() in (dev.get("deviceId", "") + dev.get("uuid", "")).lower():
                out.append((d["key"], dev))
    return out


def sync(conf, places):
    """Switch on exactly these channels in Plex, tell it how many streams there are, and have it read the guide again. places: {number: guide id}
    Returns None if this tuner isn't in Plex, or how many channels were new to it."""
    want, new, keys = {str(n): k for n, k in places.items()}, 0, set()
    found = ours(conf)
    if any(str(dev.get("tuners")) != str(conf["max"]) for _, dev in found):
        try:
            ask(conf, "POST", "/media/grabbers/devices/discover")  # Plex only reads the number of streams when it looks for tuners
        except (ValueError, requests.RequestException) as e:  # the channels matter more
            print("plex: streams at once:", str(e)[:160], flush=True)
    for key, dev in found:
        on = {str(m.get("deviceIdentifier")): m.get("channelKey") for m in dev.get("ChannelMapping") or [] if str(m.get("enabled")).lower() in ("1", "true")}
        if on != want:
            new = max(new, len(set(want) - set(on)))
            q = {"channelsEnabled": ",".join(want)}  # Plex switches off whatever isn't in here, so always send all of them
            for n, k in want.items():
                q["channelMapping[%s]" % n] = n
                q["channelMappingByKey[%s]" % n] = k
            ask(conf, "PUT", "/media/grabbers/devices/%s/channelmap" % dev["key"], **q)
        keys.add(key)
    for k in keys:
        ask(conf, "POST", "/livetv/dvrs/%s/reloadGuide" % k)
    return new if keys else None
