"""Stand-ins for the real sites: test video from ffmpeg, with a pause that looks like an ad break."""
import subprocess, sys, time


def main(size, fps, rate, secs, pause_at, pause, freq):
    """Writes secs of video in 2 second lumps, like a live stream does. After pause_at seconds, nothing for `pause` seconds."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=%s:r=%s" % (size, fps), "-f", "lavfi", "-i", "sine=f=%s:r=%s" % (freq, rate), "-t", secs, "-c:v", "libx264", "-preset", "ultrafast", "-g", str(int(fps) * 2),
                        "-bf", "2", "-c:a", "aac", "-ac", "2", "-f", "mpegts", "-"], capture_output=True)
    d, n = p.stdout, int(secs) // 2
    step = len(d) // n // 188 * 188
    t0, off = time.time() - 4, 0
    for i in range(n + 1):
        if float(pause) and i * 2 == int(pause_at):
            print("[plugins.twitch][info] Detected advertisement break of %s seconds" % pause, file=sys.stderr, flush=True)
            time.sleep(float(pause))
            off = float(pause)
        time.sleep(max(0, t0 + off + i * 2 - time.time()))
        sys.stdout.buffer.write(d[i * step:(i + 1) * step])
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main(*sys.argv[1:])
