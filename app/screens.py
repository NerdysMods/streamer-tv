"""The still pictures shown when there is nothing to play: offline, ad break, connecting."""
import hashlib, io, os, subprocess, tempfile, threading
from . import sites, store, ts

LOCK = threading.Lock()
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf"
memory = {}


def picture(url):
    """A streamer's picture, kept on disk. Returns bytes or None."""
    if not url:
        return None
    p = store.path("img-" + hashlib.sha256(url.encode()).hexdigest()[:20])
    try:
        with open(p, "rb") as f:
            return f.read()
    except OSError:
        pass
    try:
        r = sites.web().get(url, timeout=10)
        r.raise_for_status()
        if len(r.content) > 4_000_000:
            return None
        from PIL import Image
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
        im.thumbnail((400, 400))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=88)
        os.makedirs(store.DATA, exist_ok=True)
        with open(p + ".tmp", "wb") as f:
            f.write(out.getvalue())
        os.replace(p + ".tmp", p)
        return out.getvalue()
    except Exception:
        return None


def draw(name, line, image, w, h, path):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (w, h), "#0b0d10")
    d = ImageDraw.Draw(im)
    u = h / 1080
    font = lambda size, bold=False: ImageFont.truetype(FONT % ("-Bold" if bold else ""), max(8, int(size * u)))
    if image:
        try:
            a = Image.open(io.BytesIO(image)).convert("RGB").resize((int(300 * u),) * 2, Image.LANCZOS)
            m = Image.new("L", (a.width * 3,) * 2, 0)
            ImageDraw.Draw(m).ellipse((0, 0, m.width - 1, m.height - 1), fill=255)
            im.paste(a, ((w - a.width) // 2, int(260 * u)), m.resize(a.size, Image.LANCZOS))
        except Exception:
            pass
    big = font(72, True)
    while d.textlength(name, big) > w * .85 and len(name) > 4:
        name = name[:-2].rstrip("\u2026 ") + "\u2026"
    d.text((w / 2, 660 * u), name, font=big, fill="#e8edf3", anchor="mm")
    d.text((w / 2, 760 * u), line, font=font(42), fill="#a6b3c5", anchor="mm")
    im.save(path)


def clip(name, line, image, w=1280, h=720, fps=30, rate=48000):
    """A few seconds of still picture with silence, cut into one-second pieces."""
    key = hashlib.sha256(repr((name, line, bool(image), w, h, fps, rate)).encode()).hexdigest()[:24]
    with LOCK:
        if key in memory:
            return memory[key]
        with tempfile.TemporaryDirectory() as t:
            draw(name, line, image, w, h, t + "/s.png")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(fps), "-i", t + "/s.png", "-f", "lavfi", "-i", "anullsrc=r=%d:cl=stereo" % rate, "-t", "6",
                            "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(fps), "-keyint_min", str(fps), "-sc_threshold", "0", "-bf", "0", "-crf", "26",
                            "-c:a", "aac", "-b:a", "96k", *OUT, t + "/s.ts"], check=True, timeout=60)
            with open(t + "/s.ts", "rb") as f:
                pieces = ts.split(f.read())
        if len(memory) > 60:
            memory.clear()
        memory[key] = pieces
        return pieces


OUT = ["-muxdelay", "0", "-muxpreload", "0", "-mpegts_start_pid", "0x100", "-f", "mpegts"]
