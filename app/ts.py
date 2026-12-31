"""MPEG-TS plumbing: joins pieces of video from different places into one stream with a clock that never jumps."""
PACKET, MASK, CLOCK = 188, (1 << 33) - 1, 90000
VIDEO, AUDIO = 0x100, 0x101  # every piece comes out of ffmpeg with these two ids


def _stamp(b, i):
    return ((b[i] >> 1) & 7) << 30 | b[i + 1] << 22 | (b[i + 2] >> 1) << 15 | b[i + 3] << 7 | b[i + 4] >> 1


def _put(b, i, v):
    b[i] = (b[i] & 0xF1) | ((v >> 30) & 7) << 1
    b[i + 1] = (v >> 22) & 0xFF
    b[i + 2] = ((v >> 15) & 0x7F) << 1 | 1
    b[i + 3] = (v >> 7) & 0xFF
    b[i + 4] = (v & 0x7F) << 1 | 1


def pes(b, o):
    """Where a packet's timestamps are: (position of the PTS, position of the DTS), or None."""
    if not b[o + 1] & 0x40:
        return None
    afc = b[o + 3] >> 4 & 3
    if not afc & 1:
        return None
    p = o + 4 + (b[o + 4] + 1 if afc & 2 else 0)
    if p + 19 > o + PACKET or b[p] or b[p + 1] or b[p + 2] != 1 or not (0xC0 <= b[p + 3] <= 0xEF) or not b[p + 7] & 0x80:
        return None
    return p + 9, p + 14 if b[p + 7] & 0x40 else p + 9


def keyframe(b, o):
    """Is this the first packet of a picture that doesn't need earlier ones?"""
    return b[o + 1] & 0x40 and (b[o + 1] & 0x1F) << 8 | b[o + 2] == VIDEO and b[o + 3] & 0x20 and b[o + 4] and b[o + 5] & 0x40


class Joiner:
    def __init__(self, write):
        self.write = write
        self.cc, self.left = {}, b""
        self.last = 0            # the newest time sent, on the clock the viewer sees
        self.start = None
        self.delta, self.held = None, None
        self.sent = 0

    @property
    def secs(self):
        return 0 if self.start is None else (self.last - self.start) / CLOCK

    def begin(self):
        """The next bytes come from somewhere else: wait for a full picture, then carry on where the last piece ended."""
        self.left, self.delta, self.held = b"", None, bytearray()

    def feed(self, data):
        data = self.left + data
        n = len(data) - len(data) % PACKET
        if n and data[0] != 0x47:  # lost our place, find the next packet
            i = next((i for i in range(1, min(PACKET + 1, len(data) - PACKET)) if data[i] == 0x47 and data[i + PACKET] == 0x47), None)
            if i is None:
                self.left = b""
                return
            data = data[i:]
            n = len(data) - len(data) % PACKET
        self.left = data[n:]
        if not n:
            return
        b = bytearray(data[:n])
        if self.delta is None:
            b = self._align(b)
            if not b:
                return
        self._send(b)

    def _align(self, b):
        """Hold back until both picture and sound have shown a time, then work out how far to move the clock."""
        self.held += b
        h, first, video, audio, tables = self.held, None, None, None, bytearray()
        for o in range(0, len(h), PACKET):
            pid = (h[o + 1] & 0x1F) << 8 | h[o + 2]
            if first is None:
                if keyframe(h, o):
                    first = o
                elif pid not in (VIDEO, AUDIO):
                    tables += h[o:o + PACKET]
                    continue
                else:
                    continue
            at = pes(h, o)
            if at and pid == VIDEO and video is None:
                video = _stamp(h, at[1])
            elif at and pid == AUDIO and audio is None:
                audio = _stamp(h, at[1])
            if video is not None and audio is not None:
                break
        if first is None:
            self.held = tables[-PACKET * 4:]
            return None
        if video is None or audio is None and len(h) - first < 3_000_000:
            self.held = tables[-PACKET * 4:] + h[first:]
            return None
        base = video if audio is None or (audio - video) & MASK < MASK // 2 else audio
        if self.start is None:
            self.start = self.last = CLOCK
        self.delta = self.last + CLOCK // 30 - base
        self.held = None
        return tables[-PACKET * 4:] + h[first:]

    def _send(self, b):
        cc, delta, last = self.cc, self.delta, self.last
        for o in range(0, len(b), PACKET):
            h3, h1 = b[o + 3], b[o + 1]
            pid = (h1 & 0x1F) << 8 | b[o + 2]
            if h3 & 0x10:
                c = cc.get(pid, 15) + 1 & 15
                cc[pid] = c
                b[o + 3] = h3 & 0xF0 | c
            elif pid in cc:
                b[o + 3] = h3 & 0xF0 | cc[pid]
            if h3 & 0x20 and b[o + 4] and b[o + 5] & 0x10:
                pcr = (b[o + 6] << 25 | b[o + 7] << 17 | b[o + 8] << 9 | b[o + 9] << 1 | b[o + 10] >> 7) + delta & MASK
                b[o + 6], b[o + 7], b[o + 8], b[o + 9] = pcr >> 25 & 255, pcr >> 17 & 255, pcr >> 9 & 255, pcr >> 1 & 255
                b[o + 10] = b[o + 10] & 0x7F | (pcr & 1) << 7
            if h1 & 0x40:
                at = pes(b, o)
                if at:
                    dts = _stamp(b, at[1]) + delta & MASK
                    if at[0] != at[1]:
                        _put(b, at[0], _stamp(b, at[0]) + delta & MASK)
                    _put(b, at[1], dts)
                    if dts > last and dts - last < 60 * CLOCK or last - dts > 60 * CLOCK:
                        last = dts
        self.last = last
        self.sent += len(b)
        self.write(b)


def split(data):
    """Cut a clip into pieces that each start with a full picture: [(seconds, bytes)]"""
    cuts, times = [], []
    for o in range(0, len(data) - PACKET + 1, PACKET):
        if keyframe(data, o):
            at = pes(data, o)
            if at:
                cuts.append(o)
                times.append(_stamp(data, at[1]) / CLOCK)
    head = data[:cuts[0]]
    ends = cuts[1:] + [len(data) - len(data) % PACKET]
    step = times[1] - times[0] if len(times) > 1 else 1
    return [((times[i + 1] - times[i]) if i + 1 < len(times) else step, (head if i == 0 else b"") + data[a:b]) for i, (a, b) in enumerate(zip(cuts, ends))]
