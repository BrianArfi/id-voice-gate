# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""Judge many texts in few calls. NOT WIRED INTO core.py YET and not tested.

judge_many() groups texts by register, packs up to 12 texts or 6,000 characters into one
call, runs the calls in parallel and maps each answer by its number. A text with no usable
answer is asked once more, then it is "unavailable" (fail closed). The others stand.
"""
import hashlib
import re
import time
import unicodedata

from . import cache, judges, prompt

MAX_TEXTS = 12
MAX_CHARS = 6000
LONG_TEXT = 2500   # over this, a text is judged and cached per paragraph group
SHORT_PARA = 200   # a shorter paragraph (a heading, a lead-in) stays with the next one

_SENT = re.compile(r"(?<=[.!?])\s+|\n+")


def normalise(text):
    """The form used in cache keys: same words and lines, no invisible differences."""
    text = unicodedata.normalize("NFC", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def cache_key(text, *parts):
    h = hashlib.sha256(normalise(text).encode("utf-8"))
    for p in parts:
        h.update(("\x00%s" % (p or "")).encode("utf-8"))
    return h.hexdigest()


def chunks(text):
    """A short text as it is; a long one as paragraph groups. Where a group ends depends only
    on its own paragraphs, so an edit in one paragraph does not move the other groups."""
    if len(text) <= LONG_TEXT:
        return [text]
    out, hold = [], []
    for para in re.split(r"\n\s*\n", text):
        if not para.strip():
            continue
        hold.append(para)
        if len(para) >= SHORT_PARA:
            out.append("\n\n".join(hold))
            hold = []
    if hold:
        if out:
            out[-1] = "\n\n".join([out[-1]] + hold)
        else:
            out.append("\n\n".join(hold))
    return out or [text]


def pack(entries):
    """Split a list of jobs into calls of at most MAX_TEXTS texts or MAX_CHARS characters."""
    calls, cur, size = [], [], 0
    for e in entries:
        n = len(e["entry"]["text"])
        if cur and (len(cur) >= MAX_TEXTS or size + n > MAX_CHARS):
            calls.append(cur)
            cur, size = [], 0
        cur.append(e)
        size += n
    if cur:
        calls.append(cur)
    return calls


def _rows(value, width):
    """[[quote, ...], ...] -> rows padded to `width` strings, or None when broken."""
    if value is None:
        return []
    if not isinstance(value, list):
        return None
    out = []
    for row in value:
        if not isinstance(row, list) or not row or not str(row[0]).strip():
            return None
        cells = [str(c)[:400] for c in row[:width]]
        out.append(cells + [""] * (width - len(cells)))
    return out


def parse_entry(e):
    """One item of the judge's "r" list -> {calques, issues, nits}, or None when broken."""
    if not isinstance(e, dict) or not isinstance(e.get("ok"), bool):
        return None
    calques, stops, nits = _rows(e.get("calque"), 3), _rows(e.get("stop"), 3), _rows(e.get("nit"), 2)
    if calques is None or stops is None:
        return None
    if not e["ok"] and not calques and not stops:
        return None  # failed without saying why: ask again
    return {"calques": [{"quote": q, "english_idiom": i, "intent": "", "fix": f} for q, i, f in calques],
            "issues": [{"quote": q, "why": w, "fix": f} for q, w, f in stops],
            "nits": [{"quote": q, "fix": f} for q, f in nits or []]}


def verdict(text, flags):
    """flags {calques, issues, nits} -> the verdict with the fields older callers read."""
    bad = flags["calques"] + flags["issues"]
    if not bad:
        score = 4 if flags["nits"] else 5
    elif len(bad) <= 2:
        score = 3
    else:
        sents = [s for s in _SENT.split(text) if s.strip()]
        hit = sum(1 for s in sents if any(f["quote"] in s for f in bad))
        score = 1 if hit * 2 > len(sents) else 2
    return {"natural": not bad, "score": score, "calques": flags["calques"],
            "issues": flags["issues"], "nits": flags["nits"], "rewrite": None}


def _answers(raw, n):
    """Raw answer text -> {number: flags}. Mapped by the number, never by position."""
    try:
        rows = judges.parse_json(raw).get("r")
    except (ValueError, AttributeError):
        return {}
    got, twice = {}, set()
    for e in rows if isinstance(rows, list) else []:
        i = e.get("i") if isinstance(e, dict) else None
        if isinstance(i, str) and i.isdigit():
            i = int(i)
        if not isinstance(i, int) or not 1 <= i <= n:
            continue
        if i in got:
            twice.add(i)
        got[i] = parse_entry(e)
    return {i: f for i, f in got.items() if f is not None and i not in twice}


def _run_call(jobs, system, backend, model, timeout, command):
    """Judge one packed call. Sets job["flags"] or job["error"] on every job."""
    todo = jobs
    for _ in range(2):
        t0 = time.time()
        try:
            raw = judges.send(backend, system, prompt.user([j["entry"] for j in todo]),
                              model, timeout, command)
        except judges.JudgeUnavailable as e:
            for j in todo:
                j["error"] = str(e)[:400]
            return
        except Exception as e:  # noqa: BLE001  fail closed
            for j in todo:
                j["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
            return
        got = _answers(raw, len(todo))
        secs = round(time.time() - t0, 2)
        for i, j in enumerate(todo, 1):
            if i in got:
                j["flags"], j["latency_s"] = got[i], secs
        todo = [j for i, j in enumerate(todo, 1) if i not in got]
        if not todo:
            return
    for j in todo:
        j["error"] = "judge gave no usable answer for this text (asked twice)"


def judge_many(items, data_dir, use_cache=True, workers=4, timeout=240, command=""):
    """items: [{text, kind, register, guide, backend, model, audience, author}], where guide is
    the guide's text and backend is a concrete name. -> one verdict per item, each with
    status "ok" or "unavailable". The caller creates data_dir before use."""
    jobs, per_item = {}, []
    for it in items:
        model = it.get("model") or ""
        guide_sha = hashlib.sha256(it["guide"].encode("utf-8")).hexdigest()[:12]
        keys = []
        for piece in chunks(it["text"]):
            key = cache_key(piece, it["kind"], it["register"], guide_sha, prompt.PROMPT_VERSION,
                            it["backend"], model, command, it.get("audience"), it.get("author"))
            keys.append(key)
            if key in jobs:
                continue
            entry = {"text": piece}
            if it["kind"] in ("heading", "caption", "page"):
                entry["kind"] = it["kind"]
            for k in ("audience", "author"):
                if it.get(k):
                    entry[k] = it[k]
            job = {"key": key, "entry": entry, "group": (it["backend"], model, it["register"], it["guide"])}
            hit = cache.get(data_dir, key) if use_cache else None
            if hit:
                job["flags"], job["cached"] = hit, True
            jobs[key] = job
        per_item.append(keys)

    groups = {}
    for job in jobs.values():
        if "flags" not in job:
            groups.setdefault(job["group"], []).append(job)
    calls = []
    for (backend, model, register, guide), members in groups.items():
        system = prompt.system(register, guide)
        calls += [(part, system, backend, model, timeout, command) for part in pack(members)]
    if len(calls) > 1 and workers > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(lambda c: _run_call(*c), calls))
    else:
        for c in calls:
            _run_call(*c)

    if use_cache:
        for job in jobs.values():
            if "flags" in job and not job.get("cached"):
                cache.put(data_dir, job["key"], job["flags"])

    out = []
    for it, keys in zip(items, per_item):
        parts = [jobs[k] for k in keys]
        base = {"backend": it["backend"], "model": it.get("model") or it["backend"]}
        errors = [p["error"] for p in parts if "flags" not in p]
        if errors:
            out.append(dict(base, status="unavailable", error=errors[0]))
            continue
        flags = {k: [f for p in parts for f in p["flags"][k]] for k in ("calques", "issues", "nits")}
        out.append(dict(base, **verdict(it["text"], flags), status="ok",
                        cached=all(p.get("cached") for p in parts),
                        latency_s=max([p.get("latency_s", 0) for p in parts])))
    return out
