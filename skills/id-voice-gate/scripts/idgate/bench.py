# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`idgate bench`: run a labelled text set through a judge and count what it gets right.

The shipped set is judge_set.jsonl: {"id", "register", "kind", "text", "bad"}. A text with
entries in `bad` is translated-sounding Indonesian, a text with none is natural.
"""
import json
import os
import time

from . import __version__, core, judges, many

JUDGE_SET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "judge_set.jsonl")


def load_set(path=JUDGE_SET):
    rows = []
    try:
        with open(path, encoding="utf-8-sig") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row.get("text"), str) or not isinstance(row.get("bad"), list):
                    raise ValueError('line %d needs "text" (string) and "bad" (list)' % n)
                row.setdefault("id", str(n))
                rows.append(row)
    except (OSError, ValueError) as e:
        raise many.InputError("cannot read the test set %s: %s" % (path, e))
    if not rows:
        raise many.InputError("the test set %s is empty" % path)
    return rows


def run(rows, context=None, workers=4):
    """-> the counts. A text counts only when the judge answered: lint findings never count."""
    items = []
    for r in rows:
        ctx = dict(context or {}, item_id=r["id"], source="bench")
        if r.get("register"):
            ctx["register"] = r["register"]
        items.append({"text": r["text"], "kind": r.get("kind") or "post", "context": ctx})
    before, t0 = judges.stats(), time.time()
    results = core.check_many(items, use_cache=False, log=False, full=True, workers=workers)
    seconds = time.time() - t0

    out = {"texts": len(rows), "bad": 0, "natural": 0, "caught": 0, "false_alarms": 0,
           "missed": [], "false_alarm_ids": [], "unavailable": [], "skipped": [],
           "seconds": round(seconds, 1), "backend": "", "model": "", "error": ""}
    for row, res in zip(rows, results):
        j = res["judge"]
        if j.get("status") == "unavailable":
            out["unavailable"].append(row["id"])
            out["error"] = out["error"] or str(j.get("error", ""))
            continue
        flagged = j.get("status") == "ok" and not j.get("ok")
        if j.get("status") == "ok":
            out["backend"], out["model"] = j.get("backend", ""), j.get("model", "")
        else:
            out["skipped"].append(row["id"])  # nothing to judge: counts as not flagged
        if row["bad"]:
            out["bad"] += 1
            if flagged:
                out["caught"] += 1
            else:
                out["missed"].append(row["id"])
        else:
            out["natural"] += 1
            if flagged:
                out["false_alarms"] += 1
                out["false_alarm_ids"].append(row["id"])
    out.update(judges.stats_since(before))
    return out


def report_lines(r):
    head = "judge: %s %s, %d texts (%s, idgate %s)" % (
        r["backend"] or "?", r["model"], r["texts"], time.strftime("%Y-%m-%d"), __version__)
    cost = ["%d %s" % (r["calls"], "call" if r["calls"] == 1 else "calls")]
    cost.append("{:,} tokens".format(r["tokens_in"] + r["tokens_out"])
                if r["tokens_in"] or r["tokens_out"] else "tokens not reported")
    cost.append("$%.4f" % r["cost_usd"] if r["priced"] else "cost not reported")
    cost.append("%.1fs" % r["seconds"])
    lines = [head,
             "caught %d of %d translated texts" % (r["caught"], r["bad"]),
             "false alarms %d of %d natural texts" % (r["false_alarms"], r["natural"]),
             ", ".join(cost)]
    if r["missed"]:
        lines.append("missed: " + ", ".join(r["missed"]))
    if r["false_alarm_ids"]:
        lines.append("false alarm on: " + ", ".join(r["false_alarm_ids"]))
    if r["unavailable"]:
        lines.append("INCOMPLETE: no verdict for %d texts (not counted): %s" % (
            len(r["unavailable"]), r["error"][:200]))
        lines.append("next: idgate doctor --call")
    return lines


def command(a, context):
    if core.SETTINGS.backend == "none":
        raise many.InputError("bench measures a judge: drop --judge none")
    r = run(load_set(a.set or JUDGE_SET), context, a.workers)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    else:
        for line in report_lines(r):
            print(line)
    return 2 if r["unavailable"] else 0
