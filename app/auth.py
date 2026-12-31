"""One password for the dashboard, remembered per browser with a random session cookie."""
import hashlib, hmac, secrets, threading, time
from . import store

ROUNDS = 600_000
DAY = 86400
# How long a browser stays signed in. "close" also ends when the browser closes. "always" is 400 days, the longest
# browsers allow, and starts over whenever the dashboard is used.
KEEP = {"close": DAY, "day": DAY, "week": 7 * DAY, "month": 30 * DAY, "always": 400 * DAY}


def make_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ROUNDS).hex()
    return {"salt": salt, "hash": h}


def check_hash(password, saved):
    return bool(saved) and hmac.compare_digest(make_hash(password, saved["salt"])["hash"], saved["hash"])


class Sessions:
    def __init__(self):
        self.lock = threading.Lock()
        old = store.read_json("sessions.json", {})
        old = {k: v if isinstance(v, dict) else {"until": v, "keep": "month"} for k, v in old.items()}  # before 0.3.2 it was only a time
        self.s = {k: v for k, v in old.items() if v["until"] > time.time()}
        self.fails = {}

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode()).hexdigest()  # only a fingerprint of the cookie is stored

    def new(self, keep="month"):
        """Returns the cookie's value and how many seconds the browser should keep it (None: until it closes)."""
        keep = keep if isinstance(keep, str) and keep in KEEP else "month"
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.s = {k: v for k, v in self.s.items() if v["until"] > time.time()}
            self.s[self._key(token)] = {"until": time.time() + KEEP[keep], "keep": keep}
            store.write_json("sessions.json", self.s)
        return token, self.age(keep)

    @staticmethod
    def age(keep):
        return None if keep == "close" else KEEP[keep]

    def get(self, token):
        v = self.s.get(self._key(token)) if token else None
        return v if v and v["until"] > time.time() else None

    def count(self):
        return sum(v["until"] > time.time() for v in list(self.s.values()))

    def renew(self, token):
        """Once a day, start an "always" sign-in's 400 days over. True means the browser needs its cookie again."""
        with self.lock:
            v = self.get(token)
            if not v or v["keep"] != "always" or v["until"] - time.time() > KEEP["always"] - DAY:
                return False
            v["until"] = time.time() + KEEP["always"]
            store.write_json("sessions.json", self.s)
            return True

    def ok(self, token):
        return self.get(token) is not None

    def drop(self, token=None):
        with self.lock:
            if token is None:
                self.s = {}
            else:
                self.s.pop(self._key(token), None)
            store.write_json("sessions.json", self.s)

    def locked(self, ip):
        """Ten wrong passwords from one address means a five minute wait."""
        with self.lock:
            now = time.time()
            self.fails = {k: [t for t in v if now - t < 300] for k, v in self.fails.items()}
            return len(self.fails.get(ip, [])) >= 10

    def failed(self, ip):
        with self.lock:
            self.fails.setdefault(ip, []).append(time.time())
