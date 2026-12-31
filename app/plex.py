"""What this needs from Plex, if you gave it a token: reload the guide and pick up new channels."""
import requests


def ask(conf, method, path, **params):
    try:
        r = requests.request(method, conf["plex"]["url"].rstrip("/") + path, params=params, headers={"X-Plex-Token": conf["plex"]["token"], "Accept": "application/json"}, timeout=20)
    except requests.RequestException:
        raise ValueError("Can't reach Plex at that address") from None
    if r.status_code in (401, 403):
        raise ValueError("Plex didn't accept that token")
    if r.status_code == 404:
        raise ValueError("That address isn't a Plex server, or it's too old")
    r.raise_for_status()
    try:
        return r.json().get("MediaContainer", {})
    except ValueError:
        return {}


def ours(conf):
    """The guides (DVRs) in Plex that use this tuner: [(guide key, device)]"""
    out = []
    for d in ask(conf, "GET", "/livetv/dvrs").get("Dvr", []):
        for dev in d.get("Device", []):
            if conf["device"].lower() in (dev.get("deviceId", "") + dev.get("uuid", "")).lower():
                out.append((d["key"], dev))
    return out


def reload_guide(conf):
    keys = {k for k, _ in ours(conf)}
    for k in keys:
        ask(conf, "POST", "/livetv/dvrs/%s/reloadGuide" % k)
    return bool(keys)
