# Streamer TV

Watch Twitch, Kick and YouTube streamers as live TV channels in Plex. Each streamer gets their own channel, and the guide shows who is live.

It pretends to be a TV tuner (an HDHomeRun), so Plex treats streamers like antenna channels. **Nothing plays in the background:** a stream starts when you pick its channel and stops when you leave.

![The page with your streamers](docs/home.png)

## What you get

- **A page to manage it all.** Type a name or paste a link, and it searches all three sites. Verified channels have a check mark and come first.
- **One channel per streamer**, even if they stream to several sites at once. You pick which site is used first. If one ends, the next one takes over.
- **Settings for each streamer:** picture quality, site order, channel number, phone alerts and more.
- **When someone is offline**, their channel plays old streams if they're mostly a streamer, or their YouTube videos if they're mostly a YouTuber. It works that out by itself from what they did in the last month. You can also pick one yourself, have it show "Offline", stick to one of those, or play another YouTube channel, like one with highlights. The guide shows what's on.
- **It remembers your place.** Videos and old streams play newest first, with anything new next in line, or in random order. Turn the TV off halfway, and it picks up there next time. You can also let it run on a clock, like real TV.
- **Episodes in parts** play from part 1 on, in order.
- **Drag your channels** into the order you want them in Plex.
- **Keeps Plex up to date** once you connect it: new channels are switched on and the order follows by itself.
- **YouTubers who never stream** work too: their channel plays their videos all day.
- **Ad breaks** on Twitch show a "back in a moment" picture, and the stream returns as soon as they end. It can't make them shorter.
- **Sponsor parts** in YouTube videos are skipped where [SponsorBlock](https://sponsor.ajay.app) knows them.
- **Chat over the stream**, if you want it. Drag it where you like, make it bigger or smaller, and choose how see-through its text and background are. It waits as long as the video is behind, so the two match. It can be different for each streamer. Old streams get the chat the site saved with them, played back in time with the video.
- **Which site it's from**, as a see-through label on the picture. Also optional, and you place it the same way.
- **Phone alerts** through [ntfy](https://ntfy.sh) when someone goes live.

| Chat over the stream | Settings for one streamer |
|---|---|
| ![Chat over a stream](docs/chat.png) | ![Placing the chat](docs/place.png) |

These pictures show made-up streamers.

## Install

You need Docker, and Plex with Plex Pass (Plex only allows live TV with it).

```bash
git clone https://github.com/NerdysMods/streamer-tv.git
cd streamer-tv
docker compose up -d --build
```

To use another port, first put `PORT=80` (or any other) in a file named `.env` here.

Open `http://<this machine>:8090`, pick a password, add a streamer, then follow the **Add to Plex** tab.

## Good to know

- Video is passed on as it is, so it needs little CPU. Expect 6 to 8 Mbps for each 1080p stream.
- Chat and the label are drawn into the picture, so the server has to redo the whole video while someone watches with them on. Expect about 3 CPU cores for 1080p at 60 fps.
- Press **Connect Plex** on the Add to Plex tab and approve it once. After that, new and moved channels go to Plex by themselves, and the guide changes within a minute or two of someone going live.
- Without connecting, everything still plays, but you switch on new channels in Plex's Live TV settings yourself and press Refresh Guide there after changes. The tab has the steps and a link.
- You're a bit behind the live stream. You can read chat, but not write in it.
- It doesn't sign in to Twitch, Kick or YouTube, so subscriber-only streams don't work.
- These sites don't officially support watching this way, and now and then one of them changes something and a site stops working. Updating usually fixes it. Keep it for your own use.

## Updating

```bash
git pull && FRESH=$(date +%s) docker compose up -d --build        # also gets the newest streamlink and yt-dlp
docker compose exec streamer-tv python -m app reset-password      # forgot the password
docker compose restart                                            #   (run this after a reset)
docker compose logs                                               # something's wrong
```

Every update is listed in [What's new](CHANGELOG.md).

## Safety

- The page needs your password. The channel list, guide and streams don't, because Plex can't sign in, so **don't open this port to the internet**.
- Connecting Plex gives Streamer TV a key to your Plex account. That key and your ntfy token are kept in the `data` volume, and the page never shows them. **Disconnect** removes the key here, and Plex lists it under Authorized Devices, where you can take it back.
- To show whole thumbnails, Plex loads them through [wsrv.nl](https://wsrv.nl), a free picture site. It sees which thumbnails your server asks for, and nothing about your Plex account. **Show whole thumbnails in Plex** in Settings turns it off.

It's built on [Streamlink](https://streamlink.github.io), [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [FFmpeg](https://ffmpeg.org).
