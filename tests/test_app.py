import os, shutil, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ["DATA_DIR"] = tempfile.mkdtemp()
from app import chat, guide, play, plans, sites, store, ts, watch, web  # noqa: E402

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
        self.assertEqual(sites.read_link(" kill tony "), (None, "kill tony"))
        for text in ("https://example.com/x", "a", "https://www.youtube.com/", "twitch.tv/"):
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
        self.c.update(offline="screen")
        self.assertNotIn("LIVE", guide.xmltv(self.c, self.w, self.p, "http://h:1").decode())

    def test_videos_run_all_day_without_gaps(self):
        old, sites.videos = sites.videos, lambda c, count=40: [{"id": "v%d" % i, "site": "youtube", "url": "u%d" % i, "title": "T%d" % i, "secs": 3000 + i} for i in range(7)]
        try:
            self.c.update(offline="videos", resume=False)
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


class Finding(Base):
    def setUp(self):
        super().setUp()
        self.a = web.App(self.c, self.w, self.p, self.pl, None)
        x = lambda s, i, n, v, f: {"site": s, "id": i, "name": n, "image": "", "handle": "", "verified": v, "fans": f, "live": None}
        self.was = sites.youtube_search, sites.twitch_search, sites.kick_search
        sites.youtube_search = lambda t: [x("youtube", "1", "Kill Tony Clips", False, 90000), x("youtube", "2", "Kill Tony", True, 2000000), x("youtube", "3", "Cooking", True, 9000000)]
        sites.twitch_search = lambda t: [x("twitch", "killtony", "KillTony", False, 3)]
        sites.kick_search = lambda t: 1 / 0

    def tearDown(self):
        super().tearDown()
        sites.youtube_search, sites.twitch_search, sites.kick_search = self.was

    def test_the_real_one_comes_first(self):
        r = self.a.find("kill tony")
        self.assertEqual([x["id"] for x in r["found"]["youtube"]], ["2", "1"])
        self.assertEqual(r["pick"], {"youtube": "2"})  # an empty account with the same name isn't picked
        self.assertEqual(r["failed"], ["Kick"])

    def test_counts(self):
        self.assertEqual([sites.count(t) for t in ("2.41M subscribers", "1,234 subscribers", "88K subscribers", "", "@x", None)], [2410000, 1234, 88000, 0, 0, 0])


class Reruns(Base):
    def test_old_streams_from_the_first_site_that_has_any(self):
        was, asked = sites.streams, []
        sites.streams = lambda s, r, count=15: asked.append(s) or ([{"id": "a", "site": s, "url": "u", "title": "Old", "secs": 7200}] if s == "twitch" else [])
        try:
            was2, sites.videos = sites.videos, lambda c, count=40: []
            self.p.refresh(self.ch)  # the usual setting: no videos on YouTube, so it goes on to old streams
            self.assertEqual((self.p.now(self.ch)["site"], self.p.now(self.ch)["old"]), ("twitch", True))
            sites.videos = lambda c, count=40: [{"id": "v", "site": "youtube", "url": "u", "title": "Vid", "secs": 700}]
            self.p.refresh(self.ch, 0)
            self.p.d["aa"]["tried"] = 0
            self.p.refresh(self.ch, 0)
            self.assertEqual(self.p.now(self.ch)["title"], "Vid")
            sites.videos = was2
            asked.clear()
            self.c.update(offline="streams")
            self.p.refresh(self.ch)
            self.assertEqual(asked, ["youtube", "twitch"])
            self.assertEqual(self.p.now(self.ch)["site"], "twitch")
            self.assertIn("An old stream by", guide.xmltv(self.c, self.w, self.p, "http://h:1").decode())
            self.c.update(offline="screen")
            self.assertEqual(self.p.items(self.ch), [])
        finally:
            sites.streams = was


class Queue(Base):
    def test_picks_up_and_puts_new_ones_next(self):
        was, l = sites.videos, [{"id": "v%d" % i, "site": "youtube", "url": "u%d" % i, "title": "T%d" % i, "secs": 1000} for i in (3, 2, 1)]
        sites.videos = lambda c, count=40: list(l)
        try:
            self.c.update(offline="videos")
            p = self.p
            now = p.now(self.ch)
            self.assertEqual((now["id"], round(time.time() - now["start"])), ("v3", 0))  # newest first
            p.mark(self.ch, now, 400)
            self.assertEqual([i["id"] for i in p.items(self.ch)][:3], ["v3", "v2", "v1"])  # someone is watching: the guide runs on
            p.mark(self.ch, now, 432, True)
            g = p.items(self.ch)
            self.assertEqual((len(g), g[0]["waits"]), (1, 432))
            self.assertIn("Picks up where you stopped, at 0:07:12.", guide.xmltv(self.c, self.w, p, "http://h:1").decode())
            l.insert(0, {"id": "v4", "site": "youtube", "url": "u4", "title": "T4", "secs": 1000})  # an upload while the TV was off
            p = plans.Plans(self.c)  # and a restart
            p.refresh(self.ch, 0)
            now = p.now(self.ch)
            self.assertEqual((now["id"], round(time.time() - now["start"])), ("v3", 432))  # first finish that one
            self.assertEqual(p.after(self.ch, now)["id"], "v4")
            p.finish(self.ch, now)
            order = []
            for _ in range(4):
                n = p.now(self.ch)
                order.append(n["id"])
                p.finish(self.ch, n)
            self.assertEqual(order, ["v4", "v2", "v1", "v4"])  # then the rest, then from the top
        finally:
            sites.videos = was


class Shuffle(Base):
    def test_random_shows_each_one_once_and_keeps_the_place(self):
        was, asked = sites.videos, []
        sites.videos = lambda c, count=40: asked.append(count) or [{"id": "v%d" % i, "site": "youtube", "url": "u%d" % i, "title": "T%d" % i, "secs": 1000} for i in range(30)]
        try:
            self.c.update(offline="videos", resume="random")
            first = self.p.now(self.ch)
            self.assertEqual(asked, [plans.MANY])
            self.assertEqual(self.p.items(self.ch)[0]["id"], first["id"])  # the guide says what will really play
            self.p.mark(self.ch, first, 300, True)
            p = plans.Plans(self.c)
            self.assertEqual((p.now(self.ch)["id"], p.items(self.ch)[0]["waits"]), (first["id"], 300))
            got = []
            for _ in range(40):
                n = p.now(self.ch)
                if got:
                    self.assertEqual(n["id"], after)
                after = p.after(self.ch, n)["id"]
                got.append(n["id"])
                p.finish(self.ch, n)
                if len(got) == 30:
                    after = p.now(self.ch)["id"]
            self.assertEqual(len(set(got[:30])), 30)
            self.assertNotEqual(got[:30], ["v%d" % i for i in range(30)])
            self.assertNotEqual(got[29], got[30])
            self.assertEqual(asked, [plans.MANY])
        finally:
            sites.videos = was


class Arrange(Base):
    def test_plex_keeps_its_places(self):
        a = web.App(self.c, self.w, self.p, self.pl, None)
        self.c.update(channels=[{**self.ch, "id": i, "slot": i, "num": n, "name": i.upper(), "image": "https://x/" + i} for i, n in (("aa", 101), ("bb", 105), ("cc", 107))])
        before = [(x["GuideNumber"], x["URL"]) for x in guide.lineup(self.c, "http://h")]
        was, web.plex.find = web.plex.find, lambda c: "http://p/x"
        try:
            self.assertEqual(a.arrange(["cc", "aa", "bb"]), {"done": False, "link": "http://p/x"})
        finally:
            web.plex.find = was
        after = guide.lineup(self.c, "http://h")
        self.assertEqual([(x["GuideNumber"], x["URL"]) for x in after], before)
        self.assertEqual([x["GuideName"] for x in after], ["CC", "AA", "BB"])
        self.assertEqual(self.c.place("aa")["id"], "cc")
        self.assertIn('<channel id="streamer.aa"><display-name>CC</display-name><display-name>101</display-name><icon src="http://h/img/cc.jpg"/>', guide.xmltv(self.c, self.w, self.p, "http://h").decode())
        for bad in (None, ["aa"], ["aa", "bb", "bb"], ["aa", "bb", "dd"], [1, 2, 3]):
            self.assertRaises(web.Bad, a.arrange, bad)
        self.w.check_now = lambda *x, **k: None
        a.save_channel({"id": "cc", "name": "New", "slot": "evil"})
        self.assertEqual(self.c.channel("cc")["slot"], "aa")

    def test_channels_from_before_keep_their_place(self):
        self.c.d["channels"] = [{k: v for k, v in self.ch.items() if k != "slot"}]
        self.c.save()
        self.assertEqual(store.Config().place("aa")["name"], "Paula & Co")


class ConnectPlex(Base):
    def setUp(self):
        super().setUp()
        from fake_plex import Plex
        self.x = Plex(self.c.d["device"])
        self.was, web.plex.PINS = web.plex.PINS, self.x.url + "/pins"
        self.a = web.App(self.c, self.w, self.p, self.pl, None)
        self.c.update(channels=[{**self.ch, "id": i, "slot": i, "num": n, "on": on} for i, n, on in (("aa", 101, True), ("bb", 105, True), ("cc", 107, False))])

    def tearDown(self):
        web.plex.PINS = self.was
        self.x.close()
        super().tearDown()

    def connect(self):
        self.a.plex_connect({"url": self.x.url})
        self.x.approved = True
        return self.a.plex_check()

    def test_sign_in_switches_channels_on(self):
        u = self.a.plex_connect({"url": self.x.url})["url"]
        self.assertTrue(u.startswith("https://app.plex.tv/auth#?") and "code=abc" in u)
        self.assertEqual(self.a.plex_check(), {"state": "waiting"})
        self.assertFalse(self.c.get()["plex"]["token"])
        self.x.approved, self.x.on = True, {"101": "streamer.aa"}
        self.assertEqual(self.a.plex_check(), {"state": "done", "done": True, "err": "", "link": ""})
        self.assertEqual(self.x.on, {"101": "streamer.aa", "105": "streamer.bb"})
        self.assertEqual(self.x.count("POST", "reloadGuide"), 1)
        self.assertFalse(self.c.get()["plex_stale"])
        self.assertRaises(web.Bad, self.a.plex_check)

    def test_only_sends_the_list_when_it_changed(self):
        self.connect()
        self.a.tell_plex(); self.a.arrange(["bb", "aa", "cc"])
        self.assertEqual((self.x.count("PUT", "channelmap"), self.x.count("POST", "reloadGuide")), (1, 3))
        self.assertEqual(self.x.on, {"101": "streamer.aa", "105": "streamer.bb"})
        c = self.c.get()["channels"]
        for h in c:
            h["on"] = h["num"] != 101
        self.c.update(channels=c)
        self.a.tell_plex()
        self.assertEqual(self.x.on, {"105": "streamer.bb", "107": "streamer.cc"})

    def test_only_remembers_a_real_plex(self):
        was, web.plex.find = web.plex.find, lambda c: "yes" if c["plex_at"] == "10.0.0.5" and not c["plex"]["url"] else ""
        try:
            for ip in ("10.0.0.5", "10.0.0.6"):
                self.a.meet(ip)
        finally:
            web.plex.find = was
        self.assertEqual(self.c.get()["plex_at"], "10.0.0.5")

    def test_when_it_cannot(self):
        self.assertFalse(self.a.tell_plex()["done"])
        self.assertTrue(self.c.get()["plex_stale"])
        self.x.added = False
        self.assertEqual(self.connect()["err"], "Streamer TV isn't added in Plex yet")
        self.assertTrue(self.c.get()["plex_stale"])
        self.x.key = "another"
        self.assertIn("account that owns", self.a.tell_plex()["err"])
        self.assertRaises(web.Bad, self.a.plex_connect, {"url": "http://127.0.0.1:9"})


class SecondChannel(Base):
    def test_plays_another_channel(self):
        was, asked = sites.videos, []
        sites.videos = lambda c, count=40: asked.append(c) or [{"id": "h", "site": "youtube", "url": "u", "title": "Best of", "secs": 900}]
        try:
            a = web.App(self.c, self.w, self.p, self.pl, None)
            self.w.check_now = lambda *x, **k: None
            self.assertRaises(web.Bad, a.save_channel, {"id": "aa", "offline": "extra"})
            ch = {**self.ch, "offline": "extra", "extra": "UC" + "z" * 22, "extra_name": "Paula Clips"}
            self.c.update(channels=[ch])
            self.p.refresh(ch)
            self.assertEqual(asked, ["UC" + "z" * 22])
            self.assertIn("From Paula Clips on YouTube.", guide.xmltv(self.c, self.w, self.p, "http://h:1").decode())
        finally:
            sites.videos = was


class Chat(Base):
    def test_layout_stays_on_the_screen(self):
        self.assertEqual({k: web.chat_look({"x": 90, "y": 80, "w": 40, "h": 50})[k] for k in "xywh"}, {"x": 60, "y": 50, "w": 40, "h": 50})
        for b in ({"w": 5}, {"size": "big"}, {"from": "x"}, {"back": True}, [], {"nudge": 99}):
            self.assertRaises(web.Bad, web.chat_look, b)
        self.assertEqual(play.box({**store.LOOK, "x": 0, "y": 0, "w": 100, "h": 100}, 1920, 1080), (0, 0, 1920, 1080))
        x, y, w, h = play.box({**store.LOOK, "x": 71.3, "w": 28.7}, 1279, 719)
        self.assertTrue(x + w <= 1279 and y + h <= 719 and not (x | y | w | h) % 2)

    def test_messages(self):
        self.assertEqual([p for p in chat.twitch_parts("\U0001F525 Kappa ok", "25:2-6") if p[1]], [("text", "\U0001F525 "), ("img", "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/2.0"), ("text", " ok")])
        self.assertEqual(chat.kick_parts("a [emote:37:KEKW]")[1], ("img", "https://files.kick.com/emotes/37/fullsize"))
        was = chat.kick_ask
        try:
            for c, want in (({"provider": "pusher", "credentials": {"app_key": "ab12", "cluster": "us2"}}, ("pusher", ("us2", "ab12"))),
                            ({"provider": "centrifugo", "credentials": {"url": "wss://rt.kick.com/c"}}, ("centrifugo", "wss://rt.kick.com/c")),
                            ({"provider": "centrifugo", "credentials": {"url": "wss://evil.example/c"}}, ("pusher", ("us2", "34bf7a0ff419a2a775b9")))):
                chat.kick_ask = lambda *a: {"connections": [c]}
                self.assertEqual(chat.kick_door(), want)
        finally:
            chat.kick_ask = was
        self.assertEqual(chat.youtube_message({"liveChatTextMessageRenderer": {"authorName": {"simpleText": "@Ann"}, "message": {"runs": [{"text": "hi"}]}}}), ("Ann", [("text", "hi")], "", False))

    def test_drawing(self):
        r = chat.Room()
        for n, t in (("Ann", "hello " * 40), ("Nightbot", "buy"), ("Bo", "!cmd"), ("Cy", "\U0001F525" * 50 + "A" * 400)):
            r.add("twitch", n, [("text", t)])
        look = store.LOOK
        v, now = chat.View(r, look, 300, 400, 1080), time.time()
        self.assertEqual(len(v.frame(now)), 300 * 400 * 4)
        self.assertTrue(any(v.frame(now)[3::4]))
        self.assertEqual([m["name"] for m in r.recent(time.time(), 0) if not v.hidden(m)], ["Ann", "Cy"])
        self.assertFalse(any(v.frame(now - 30)))  # held back

    def test_the_playlist_tells_how_old_the_video_is(self):
        t = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 20))
        self.assertAlmostEqual(play.age_of("#EXTM3U\n#EXT-X-PROGRAM-DATE-TIME:%s\n#EXTINF:2.000,live\na.ts\n#EXTINF:2.0,\nb.ts\n" % t), 17, delta=1.2)
        self.assertIsNone(play.age_of("#EXTM3U\n#EXTINF:2,\na.ts"))

    def test_chat_scrolls_evenly_though_video_comes_in_lumps(self):
        at, seen = 100, []
        for lump in range(3):  # two seconds of video, all at once
            for _ in range(16):
                at = play.chat_clock(at, 102 + 2 * lump)
                seen.append(at)
        self.assertEqual({round(b - a, 3) for a, b in zip(seen, seen[1:])}, {.125})
        self.assertEqual(play.chat_clock(at, at - 3), at - 3)     # never ahead of what's allowed
        self.assertEqual(play.chat_clock(at, at + 60), at + 52)   # and it doesn't stay far behind after a pause

    def test_fainter_text(self):
        r = chat.Room()
        r.add("twitch", "Ann", [("text", "hello")])
        top = lambda solid: max(chat.View(r, {**store.LOOK, "back": 0, "solid": solid}, 300, 200, 1080).frame(time.time())[3::4])
        self.assertEqual((top(100), top(40)), (255, 102))

    def test_a_streamer_can_differ(self):
        self.c.update(chat=True)
        self.w._set(self.ch, "twitch", sites.live("Hi", 1))
        s = play.Session(self.pl, self.ch, None)
        self.assertEqual(s.look(), {**store.LOOK, "chat": True, "mark": ""})
        self.c.update(channels=[{**self.ch, "look": {**store.LOOK, "x": 1}}])
        s.asked = 0
        self.assertEqual(s.look()["x"], 1)
        self.c.update(channels=[{**self.ch, "chat": False}])
        s.asked = 0
        self.assertIsNone(s.look())
        self.c.update(channels=[{**self.ch, "chat": False, "mark": True}])
        s.asked, s.site = 0, "twitch"
        self.assertEqual((s.look()["chat"], s.look()["mark"]), (False, "twitch"))



class OldChat(unittest.TestCase):
    ITEM = {"id": "1", "site": "twitch", "url": "x", "secs": 3000}

    def test_it_stays_ahead_and_keeps_the_time(self):
        asked = []

        def pages(room, at):
            asked.append(at)
            for t in range(int(at), 3000, 20):
                yield t + 20, [(t + 1, "Ann", [("text", "at %d" % (t + 1))], ""), (t + 2, "", [], "")]
        was, chat.Replay._twitch = chat.Replay._twitch, pages
        r = chat.Replay(self.ITEM, 1000)
        try:
            self.assertTrue(r.wait(1000, 5))
            self.assertEqual(asked, [980])
            self.assertEqual([m["t"] for m in r.recent(1000, 950)], [981])
            r.need = 2000  # the viewer is somewhere else now
            self.assertTrue(r.wait(2000, 5))
            self.assertEqual(asked, [980, 1980])
            self.assertFalse(r.recent(1700, 1000))
            time.sleep(.1)
            self.assertLess(r.have, 2120)
            got = [m["t"] for m in r.recent(2090, 0)]
            self.assertEqual(got, sorted(set(got)))
        finally:
            r.close()
            chat.Replay._twitch = was

    def test_no_saved_chat_doesnt_hold_up_the_video(self):
        was, chat.Replay._twitch = chat.Replay._twitch, lambda room, at: iter(())
        r = chat.Replay(self.ITEM, 0)
        self.assertTrue(r.wait(99, 5))
        chat.Replay._twitch = was

    def test_same_second(self):
        self.assertEqual(chat.spread([3, 3, 5], lambda x: x), [(3, 3), (3.5, 3), (5, 5)])

    def test_twitch_pieces(self):
        self.assertEqual(chat.fragments([{"text": "hi "}, {"text": "Kappa", "emote": {"emoteID": "25"}}]), [("text", "hi "), ("img", "https://static-cdn.jtvnw.net/emoticons/v2/25/default/dark/2.0")])


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Playing(Base):
    def test_a_slow_start_is_forgiven(self):
        got = []
        s = self.pl.open(self.ch, got.append)
        s.t0 -= 30
        self.assertTrue(s.play(play.Source([sys.executable, os.path.join(os.path.dirname(__file__), "fakes.py"), "320x180", "30", "48000", "4", "0", "0", "440"]), "Video"))
        self.assertGreater(s.lead, -1)
        self.assertEqual(s.playing, "Video")

    def test_a_still_picture_always_works(self):
        got = []
        s = self.pl.open(self.ch, got.append)
        s.shape = (0, 0, 60, 0)
        n = []
        s.still("Offline right now", lambda: n.append(1) or len(n) > 3)
        self.assertTrue(got)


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
