import os, sys, tempfile, time, unittest

os.environ["DATA_DIR"] = tempfile.mkdtemp()
from app import guide, play, plans, sites, store, ts, watch, web  # noqa: E402

UC = "UC" + "a" * 22


class Base(unittest.TestCase):
    def setUp(self):
        for f in os.listdir(os.environ["DATA_DIR"]):
            os.remove(os.path.join(os.environ["DATA_DIR"], f))
        self.c = store.Config()
        self.p = plans.Plans(self.c)
        self.w = watch.Watch(self.c, self.p)
        self.pl = play.Player(self.c, self.w, self.p)
        self.ch = {**store.CHANNEL, "id": "aa", "num": 101, "name": "Paula & Co", "youtube": UC, "twitch": "paula", "kick": "paula"}
        self.c.update(channels=[self.ch])
        self.sent = []
        self.old = watch.send
        watch.send = lambda *a: self.sent.append(a[1:])

    def tearDown(self):
        watch.send = self.old

    def on(self, **sites_on):
        for s in store.SITES:
            self.w._set(self.ch, s, sites_on.get(s))


class Links(unittest.TestCase):
    def test_links(self):
        for text, want in (("https://www.twitch.tv/xQc?a=1", ("twitch", "xqc")), ("kick.com/Some-One/videos", ("kick", "some-one")), ("https://youtube.com/@Lofi.Girl/live", ("youtube", "@Lofi.Girl")),
                           ("https://www.youtube.com/watch?t=5&v=4t4AQ15yj1M", ("youtube", "video:4t4AQ15yj1M")), ("youtu.be/4t4AQ15yj1M", ("youtube", "video:4t4AQ15yj1M")), ("youtube.com/channel/" + UC, ("youtube", UC)), ("@paula", (None, "paula"))):
            self.assertEqual(sites.read_link(text), want)
        for text in ("https://example.com/x", "two words", "https://www.youtube.com/", "twitch.tv/"):
            self.assertRaises(ValueError, sites.read_link, text)


class Choosing(Base):
    def test_youtube_first_then_the_next(self):
        s = play.Session(self.pl, self.ch, lambda b: None)
        self.on(youtube=sites.live("y", 1, video="v"), twitch=sites.live("t", 1), kick=sites.live("k", 1))
        self.assertEqual([x[0] for x in s.choices()], ["youtube", "twitch", "kick"])
        s.bad["youtube"] = time.time() + 40
        self.assertEqual([x[0] for x in s.choices()], ["twitch", "kick"])
        s.ch = {**self.ch, "order": ["kick", "youtube", "twitch"]}
        self.assertEqual([x[0] for x in s.choices()], ["kick", "twitch"])

    def test_no_more_streams_than_allowed(self):
        self.c.update(max=1)
        a = self.pl.open(self.ch, None)
        self.assertIsNone(self.pl.open(self.ch, None))
        self.pl.close(a)
        self.assertIsNotNone(self.pl.open(self.ch, None))

    def test_parts_without_sponsors(self):
        self.assertEqual(play.parts(0, 100, [[0, 10], [50, 60]]), [(10, 50), (60, 100)])
        self.assertEqual(play.parts(55, 100, [[50, 60]]), [(60, 100)])
        self.assertEqual(play.parts(20, 100, []), [(20, 100)])


class Alerts(Base):
    def alert(self):
        self.w.alerts(self.c.get()["channels"])

    def test_once_when_someone_goes_live(self):
        self.c.update(ntfy={"on": True, "url": "http://192.0.2.1/x", "token": ""})
        self.on(twitch=sites.live("Hi", time.time() - 30, "Chess"), kick=sites.live("Hi", time.time() - 30))
        self.alert()
        self.alert()
        self.assertEqual(self.sent, [("Paula & Co is live on Twitch and Kick", "Hi\nChess", "https://www.twitch.tv/paula", "")])
        self.on()
        self.alert()
        self.on(twitch=sites.live("Hi", time.time()))
        self.alert()
        self.assertEqual(len(self.sent), 1)  # only a short drop

    def test_not_for_streams_that_were_already_on(self):
        self.c.update(ntfy={"on": True, "url": "http://192.0.2.1/x", "token": ""})
        self.on(twitch=sites.live("Hi", time.time() - 5000))
        self.alert()
        self.assertEqual(self.sent, [])

    def test_off_means_off(self):
        self.on(twitch=sites.live("Hi", time.time()))
        self.alert()
        self.assertEqual(self.sent, [])


class Guide(Base):
    def test_live_and_offline(self):
        import xml.dom.minidom as x
        self.on(twitch=sites.live("Fun <now> \x07", time.time() - 100, "Chess"))
        d = guide.xmltv(self.c, self.w, self.p, "http://h:1").decode()
        x.parseString(d)
        self.assertIn("LIVE: Fun &lt;now&gt;", d)
        self.on()
        self.assertNotIn("LIVE", guide.xmltv(self.c, self.w, self.p, "http://h:1").decode())

    def test_videos_run_all_day_without_gaps(self):
        old, sites.videos = sites.videos, lambda c, count=40: [{"id": "v%d" % i, "title": "T%d" % i, "secs": 3000 + i} for i in range(7)]
        try:
            self.c.update(offline="videos")
            self.p.refresh(self.ch)
            l = self.p.items(self.ch)
            self.assertGreater(l[-1]["start"] - l[0]["start"], 24 * 3600)
            for a, b in zip(l, l[1:]):
                self.assertAlmostEqual(a["start"] + a["secs"], b["start"])
                self.assertNotEqual(a["id"], b["id"])
            self.assertEqual({i["id"] for i in l[:7]}, {"v%d" % i for i in range(7)})
            self.assertEqual(self.p.now(self.ch)["id"], "v0")
        finally:
            sites.videos = old

    def test_only_shown_channels(self):
        self.assertEqual(guide.lineup(self.c, "http://h:1")[0]["URL"], "http://h:1/watch/aa")
        self.c.update(channels=[{**self.ch, "on": False}])
        self.assertEqual(guide.lineup(self.c, "http://h:1"), [])


class Saving(Base):
    def setUp(self):
        super().setUp()
        self.a = web.App(self.c, self.w, self.p, self.pl, None)
        self.w.check_now = lambda *a, **k: None

    def test_bad_values(self):
        for b in ({"name": ""}, {"num": 0.5}, {"quality": "9000p"}, {"order": ["x"]}, {"twitch": "a b"}, {"image": "file:///etc/passwd"}, {"youtube": "", "twitch": "", "kick": ""}, {"id": "zz"}):
            self.assertRaises(web.Bad, self.a.save_channel, {"id": "aa", **b})
        self.assertRaises(web.Bad, self.a.save_channel, {"name": "B", "twitch": "b", "num": 101})
        for b in ({"max": 0}, {"order": ["kick"]}, {"quality": ""}, {"ntfy": {"url": "http://a b"}}):
            self.assertRaises(web.Bad, self.a.save_settings, b)

    def test_new_channels_get_the_next_number(self):
        i = self.a.save_channel({"name": "B", "twitch": "b"})
        self.assertEqual(self.c.channel(i)["num"], 102)

    def test_tokens_are_never_shown(self):
        self.a.save_settings({"ntfy": {"url": "http://192.0.2.1/x", "token": "SECRET", "on": True}})
        self.assertNotIn("SECRET", str(self.a.data()))
        self.assertEqual(self.c.d["ntfy"]["token"], "SECRET")
        self.a.save_settings({"ntfy": {"url": "http://192.0.2.1/y", "token": ""}})
        self.assertEqual(self.c.d["ntfy"]["token"], "SECRET")


class Clock(unittest.TestCase):
    def test_joined_pieces_never_jump(self):
        import json, subprocess
        def make(freq, size, start):
            return subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=%s:r=30" % size, "-f", "lavfi", "-i", "sine=f=%d:r=48000" % freq, "-t", "3", "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-bf", "2", "-c:a", "aac",
                                   "-output_ts_offset", str(start), "-muxdelay", "0", "-muxpreload", "0", "-mpegts_start_pid", "0x100", "-f", "mpegts", "-"], capture_output=True, check=True).stdout
        out = bytearray()
        j = ts.Joiner(out.extend)
        for piece in (make(400, "320x180", 0), make(500, "640x360", 5000), make(600, "320x180", 7)):
            j.begin()
            for i in range(0, len(piece), 5000):
                j.feed(piece[i:i + 5000])
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=stream_index,dts_time", "-of", "json", "-f", "mpegts", "-"], input=bytes(out), capture_output=True)
        for s in (0, 1):
            t = [float(x["dts_time"]) for x in json.loads(p.stdout)["packets"] if x["stream_index"] == s]
            self.assertTrue(all(0 < b - a < .2 for a, b in zip(t, t[1:])), s)
            self.assertAlmostEqual(t[-1] - t[0], 9, delta=.4)


if __name__ == "__main__":
    unittest.main()
