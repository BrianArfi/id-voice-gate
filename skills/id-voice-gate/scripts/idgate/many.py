# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`check` on many texts: file globs, JSON lines on stdin, and the one report."""
import glob
import json
import os

from . import core, site

SHOW = 20  # failing texts printed before "and N more"


class InputError(Exception):
    """An expected problem with what the user gave us: one line, no traceback."""


def expand(patterns):
    """File names and globs -> files, in order, no file twice. Windows shells pass globs
    through, so they are expanded here; ** reaches any depth."""
    out, seen = [], set()
    for pat in patterns:
        if os.path.isfile(pat):
            found = [pat]
        else:
            found = []
            for p in sorted(glob.glob(pat, recursive=True)):
                parts = os.path.normpath(p).split(os.sep)[:-1]
                if os.path.isfile(p) and not any(d in site.SKIP_DIRS and d not in pat for d in parts):
                    found.append(p)
            if not found:
                raise InputError("no file matches %r: check the path, and quote the pattern%s" % (
                    pat, ". Words to check go behind --text" if " " in pat.strip() else ""))
        for p in found:
            real = os.path.normcase(os.path.realpath(p))
            if real not in seen:
                seen.add(real)
                out.append(p)
    return out


def file_items(patterns, kind, context):
    items = []
    for p in expand(patterns):
        try:
            with open(p, encoding="utf-8-sig") as fh:
                body = core.strip_frontmatter(fh.read())
        except (OSError, UnicodeDecodeError) as e:
            raise InputError("cannot read %s: %s" % (p, e))
        name = p.replace(os.sep, "/")
        items.append({"id": name, "text": body, "kind": kind, "context": dict(context, item_id=name)})
    return items


def jsonl_items(stream, kind, context):
    """One {"id", "text", "kind", "register", "audience"} per line. Only text is required."""
    items = []
    for n, line in enumerate(stream, 1):
        line = line.strip().lstrip("\ufeff")
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            raise InputError('line %d is not JSON: send one {"id": ..., "text": ...} per line' % n)
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            raise InputError('line %d has no "text" string' % n)
        k = row.get("kind") or kind
        reg = row.get("register")
        if k not in core.KINDS:
            raise InputError("line %d: kind must be one of %s" % (n, ", ".join(core.KINDS)))
        if reg and reg not in core.REGISTERS:
            raise InputError("line %d: register must be casual or formal" % n)
        name = str(row.get("id") if row.get("id") not in (None, "") else "line %d" % n)
        ctx = dict(context, item_id=name)
        for key in ("register", "audience"):
            if row.get(key):
                ctx[key] = row[key]
        items.append({"id": name, "text": row["text"], "kind": k, "context": ctx})
    if not items:
        raise InputError("--jsonl got no lines on stdin")
    return items


def state(res):
    """ok | fix | down (the judge was unavailable and lint found nothing)."""
    if res["pass"]:
        return "ok"
    return "down" if res["judge_available"] is False and not res["blocking"] else "fix"


def findings(res):
    """What to change in one failed text: [{quote, fix, rule}]."""
    out = [{"quote": f.get("match") or f.get("detail", ""), "fix": f.get("fix", ""), "rule": f["rule"]}
           for f in res["lint"] if f["severity"] == "block"]
    j = res["judge"]
    out += [{"quote": f["quote"], "fix": f.get("fix", ""), "rule": rule}
            for key, rule in (("calques", "calque"), ("issues", "judge")) for f in j.get(key) or []]
    return out


def _one_line(s, width=100):
    s = " ".join(str(s).split())
    return s if len(s) <= width else s[:width - 3] + "..."


def line_for(name, res):
    if state(res) == "down":
        return "HOLD  %s: %s" % (name, _one_line(res["reason"], 160))
    found = "; ".join('"%s" -> %s' % (_one_line(f["quote"], 60), _one_line(f["fix"])) for f in findings(res))
    return "FAIL  %s: %s" % (name, found or _one_line(res["reason"], 160))


def report_lines(items, results, show_all=False, nits=False):
    """One line per text that does not pass, capped."""
    bad = [(i, r) for i, r in zip(items, results) if not r["pass"]]
    out = [line_for(i["id"], r) for i, r in (bad if show_all else bad[:SHOW])]
    if len(bad) > len(out):
        out.append("and %d more, --all to see them" % (len(bad) - len(out)))
    if nits:
        out += ['nit   %s: "%s" -> %s' % (i["id"], n["quote"], n["fix"])
                for i, r in zip(items, results) for n in r["judge"].get("nits") or []]
    return out


def exit_code(results):
    states = {state(r) for r in results}
    return 2 if "down" in states else 1 if "fix" in states else 0


def as_json(items, results, usage):
    rows = []
    for i, r in zip(items, results):
        row = {"id": i["id"], "pass": r["pass"], "state": state(r), "reason": r["reason"]}
        if not r["pass"]:
            row["findings"] = findings(r)
        rows.append(row)
    counts = {s: sum(1 for x in rows if x["state"] == s) for s in ("ok", "fix", "down")}
    return json.dumps(dict(counts, texts=len(rows), usage=usage, results=rows),
                      ensure_ascii=False, separators=(",", ":"))
