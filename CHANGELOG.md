# What's new

## 1.2.0 (December 31, 2026)

**New**
- **Connect Plex.** Press the button and approve it on Plex's own page, once. From then on Streamer TV switches on new channels in Plex, updates the order when you move them, and keeps the guide fresh. No token to copy.
- **Update Plex now** in Settings and on the Add to Plex page, for when you want to be sure.
- A note on the front page when Plex doesn't know about your latest changes yet, with a button to fix it.

**Changed**
- Better steps for doing it by hand. Pressing Refresh Guide is only enough for channels that are already switched on in Plex. New ones have to be ticked there first, and the old message left that out.
- When Plex is connected, turn channels off in Streamer TV and not in Plex. Streamer TV switches them back on there otherwise.

**Fixed**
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
