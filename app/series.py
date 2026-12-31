"""Some episodes are split over several videos: "Dog Burglar | Part 1", "Dog Burglar | Part 2 of 3". This finds them by their titles."""
import re
from functools import lru_cache

WORDS = {w: i + 1 for i, w in enumerate("one two three four five six seven eight nine ten".split())}
WORDS.update({w: i + 1 for i, w in enumerate("i ii iii iv v vi vii viii ix x".split())})
PART = re.compile(r"\b(?:part|pt)\b\.?\s*#?\s*(\d{1,3}|%s)\b(?:\s*(?:of|/)\s*\d{1,3}\b)?|[\[(]\s*(\d{1,3})\s*(?:of|/)\s*\d{1,3}\s*[\])]" % "|".join(sorted(WORDS, key=len, reverse=True)), re.I)


@lru_cache(5000)
def read(title):
    """(the title without its part, letters and digits only; the part's number or None)"""
    m, plain = PART.search(title), lambda t: re.sub(r"[\W_]", "", t.lower())
    if m:
        t = (m.group(1) or m.group(2)).lower()
        rest = plain(re.sub(r"\b(?:the\s+)?finale\b", "", title[:m.start()] + " " + title[m.end():], flags=re.I))
        if rest:
            return rest, WORDS.get(t) or int(t)
    return plain(title), None


def group(videos):
    """videos, newest first -> the same as lists: an episode's parts together in the right order, where its newest part was."""
    runs, last = [], {}
    names = {k for k, n in (read(v["title"]) for v in videos) if n}
    for v in reversed(videos):  # oldest first
        k, n = read(v["title"])
        if n is None and k in names and k not in last:
            n = 1  # "Dog Burglar", and later "Dog Burglar | Part 2"
        run = last.get(k) if n else None
        if run and n not in run["parts"]:
            run["parts"][n] = v
            runs.remove(run)
            runs.append(run)
        else:  # not a part, or the same name with the same number again: that's another episode
            run = {"parts": {n or 1: v}}
            runs.append(run)
            if n:
                last[k] = run
    return [[r["parts"][n] for n in sorted(r["parts"])] for r in reversed(runs)]


def unfinished(videos):
    """The names of episodes of which the first part is missing here."""
    out = set()
    for g in group(videos):
        k, n = read(g[0]["title"])
        if n and n > 1:
            out.add(k)
    return out
