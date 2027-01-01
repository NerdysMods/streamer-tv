# What's new

## 1.2.4 (December 31, 2026)

**New**
- **Automatic** under "When they're offline". It works out by itself if someone is mostly a streamer or mostly a YouTuber, by comparing how many hours they streamed and uploaded in the last month. Streamers get their old streams, from the site that has most of them, and YouTubers get their videos. It checks again every day, and a streamer's settings say what it picked and why.
- New installs start with it. If you already use Streamer TV, nothing changes until you pick it in Settings or for a single streamer.

**Changed**
- Changing "When they're offline" no longer loses your place in a video, as long as that video is still one the channel plays.

## 1.2.3 (December 31, 2026)

**New**
- **Old streams first.** A new choice under "When they're offline": *Play their old streams, or their YouTube channel if they have none*. Before, you could only put YouTube first, or play old streams and nothing else. Pick it for everyone in Settings, or for a single streamer.

## 1.2.2 (December 31, 2026)

**Changed**
- The box where you place the chat now shows a picture from one of **your own** streamers almost all the time. It uses someone who is live, on Kick too, or else the latest video or old stream from someone you added. Before, it stayed a plain color unless somebody was live on YouTube or Twitch. The pictures come straight from the sites, and none are part of Streamer TV.

## 1.2.1 (December 31, 2026)

**Fixed**
- Changing **Streams at once** now reaches Plex by itself when Plex is connected. Plex used to keep the number from the day you added the tuner, so it could refuse an extra channel even though Streamer TV allowed it.

## 1.2.0 (December 31, 2026)

**New**
- **Connect Plex.** Press the button and approve it on Plex's own page, once. From then on Streamer TV switches on new channels in Plex, updates the order when you move them, and keeps the guide fresh. No token to copy.
- **Update Plex now** in Settings and on the Add to Plex page, for when you want to be sure.
- **Thumbnails in Plex.** Each video, old stream and live stream has its own picture instead of the streamer's face. Plex cuts off the sides of wide pictures, so they're fitted into a poster with a matching color by [wsrv.nl](https://wsrv.nl), a free picture site. You can switch that off in Settings. The top of the guide on a TV stays empty, because Plex doesn't take a background picture from guides like this one.
- **Channels start much faster.** YouTube takes 8 to 14 seconds to let a video start, so Streamer TV now asks ahead of time for the first video of every channel. It also loads videos in small pieces, which YouTube sends right away. On our test server the wait went from 9 to 25 seconds down to 1 to 4, plus a few for Plex itself. After a restart it takes a few minutes until every channel is ready.
- **Episodes in parts play in order.** If an episode is split into "Part 1", "Part 2" and so on, it starts with part 1 and plays through before anything newer comes on. If part 1 is older than the newest videos, it looks further back for it. You can switch this off in Settings, or for a single streamer.
- Live channels have a dot in the guide: **● LIVE:**. It's a plain dot because some TVs, like Roku, leave emojis out. If a streamer already typed LIVE in front of their title, it isn't said twice.
- A note on the front page when Plex doesn't know about your latest changes yet, with a button to fix it.

**Changed**
- Better steps for doing it by hand. Pressing Refresh Guide is only enough for channels that are already switched on in Plex. New ones have to be ticked there first, and the old message left that out.
- When Plex is connected, turn channels off in Streamer TV and not in Plex. Streamer TV switches them back on there otherwise.

**Fixed**
- Streamers' pictures were missing in Plex on TVs. Plex won't load pictures from your home network there, so it now gets them straight from YouTube, Twitch and Kick.
- Some videos took half a minute to start or didn't start at all, because YouTube turned them away in the first seconds and everything began again.
- Some YouTube live streams were only called "Live" in the guide.
- Streamer TV could mix up your Plex address with another program that read its channel list. It now checks that it's really Plex.

## 1.1.0 (December 31, 2026)

**New**
- **Drag channels into the order you want.** Grab the dots next to a streamer, move them, and press **Save order**. Then a message links you straight to the right page in Plex, where you press **Refresh Guide** once. If you saved a Plex token, even that happens by itself.
- **Random order** for old streams and videos. It picks from their last 400 videos, remembers your place, and doesn't repeat one until you've seen them all. Set it for everyone in Settings, or for one streamer by clicking them.
- An **Open Plex** button on the Add to Plex page, and clearer steps for switching on new channels.

**Changed**
- The list on the page is now always in channel order. Live streamers used to jump to the top.
- Moving streamers around doesn't confuse Plex: each number keeps its place there, and only who's on it changes.

## 1.0.0 (December 31, 2026)

The first public version. Tested with Plex Media Server and real streams from all three sites.

- **Streamers as TV channels.** Add people from Twitch, Kick and YouTube on one page, and each gets a channel in Plex Live TV with a guide that shows who's live. A stream only runs while someone watches it.
- **One channel for someone who streams on several sites.** YouTube is used first unless you change it, and the next site takes over if one ends. Quality, site order and everything else can be set for each streamer.
- **Search** that shows check marks for verified channels and puts them first.
- **When someone is offline:** their YouTube videos, old streams, another channel's videos or an "Offline" picture. It remembers where you stopped and puts new uploads next.
- **YouTubers who never stream** can be channels too. Sponsor parts are skipped where SponsorBlock knows them.
- **Live chat over the stream.** You choose where it sits, how big it is, and how see-through its text and background are. It waits as long as the video is behind, so the two match.
- **Chat on old streams too,** played back from what Twitch, Kick and YouTube saved.
- **The site's name on the picture,** if you want it.
- **Phone alerts** through ntfy when someone goes live.
- **Kick chat** works with Kick's new chat servers, which replaced the old ones in October.
- A stream that gets stuck starts again by itself after a minute.
