"""Command line: idgate check | fix | lint | gate | sweep | site | bench | doctor | init | cache | mode | guides | guide new.

Exit codes: 0 pass, 1 fail, 2 judge unavailable (fail-closed: hold the text).
"""
import argparse
import fnmatch
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import __version__, bench, cache, core, doctor, fix, judges, many, scaffold, site


def _read_input(a):
    if a.text is not None:
        return a.text
    if a.file == "-":
        return sys.stdin.read()
    try:
        with open(a.file, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as e:
        raise many.InputError("cannot read %s: %s" % (a.file, getattr(e, "strerror", None) or e))


def _one_of(what, *given):
    if sum(1 for g in given if g) != 1:
        raise many.InputError("give one of: " + what)


def _apply_settings(a):
    s = core.SETTINGS
    if getattr(a, "judge", None):
        s.backend = a.judge
    if getattr(a, "model", None):
        s.model = a.model
    if getattr(a, "judge_cmd", None):
        s.judge_cmd = a.judge_cmd
    if getattr(a, "extra_check", None):
        s.extra_cmd = a.extra_check
    if getattr(a, "rules", None):
        s.rules_path = a.rules
    if getattr(a, "guide", None):
        s.guide = a.guide
    if getattr(a, "timeout", None):
        s.timeout = a.timeout
    if getattr(a, "data_dir", None):
        s.data_dir = a.data_dir


def _context(a):
    ctx = {"source": getattr(a, "source", None) or "cli"}
    if getattr(a, "id", None):
        ctx["item_id"] = a.id
    if getattr(a, "register", None):
        ctx["register"] = a.register
    if getattr(a, "skip_rule", None):
        ctx["skip_rules"] = list(a.skip_rule)
    if getattr(a, "audience", None):
        ctx["audience"] = a.audience
    return ctx


def _lint_only(a):
    return getattr(a, "lint_only", False) or core.SETTINGS.backend == "none"


def _exit_code(passed, judge_available, lint_only=False):
    if passed:
        return 0
    if not lint_only and judge_available is False:
        return 2
    return 1


def _usage(u):
    parts = ["%d %s" % (u["calls"], "call" if u["calls"] == 1 else "calls")]
    if u["tokens_in"] or u["tokens_out"]:
        parts.append("{:,} tokens".format(u["tokens_in"] + u["tokens_out"]))
    if u["priced"]:
        parts.append("$%.4f" % u["cost_usd"])
    return ", ".join(parts)


def _summary(before, results):
    """One line: how many texts, what failed, and what the judge calls cost."""
    down = sum(1 for r in results if not r["pass"] and r["judge_available"] is False and not r["blocking"])
    fail = sum(1 for r in results if not r["pass"]) - down
    skipped = sum(1 for r in results if r["judge"].get("why") == "nothing to judge")
    n = len(results)
    parts = ["%d %s: %d ok" % (n, "text" if n == 1 else "texts", n - fail - down), "%d to fix" % fail]
    if down:
        parts.append("%d judge unavailable" % down)
    if skipped:
        parts.append("skipped: nothing to judge %d" % skipped)
    parts.append(_usage(judges.stats_since(before)))
    return ", ".join(parts)


def _print_nits(j):
    for n in j.get("nits") or []:
        print('    - [nit] "%s" -> %s' % (n["quote"], n["fix"]))


def _judge_label(j):
    if j.get("cached"):
        return "%s %s, cached" % (j.get("backend"), j.get("model"))
    return "%s %s, %ss" % (j.get("backend"), j.get("model"), j.get("latency_s"))


def _print_check(res, as_json, show_rewrite=True, nits=False):
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print("%s  %s" % ("PASS" if res["pass"] else "FAIL", res["reason"]))
    for f in res["lint"]:
        loc = "line %s" % f["line"] if f.get("line") else "text"
        print("  [%s] %s  %s: %s" % (f["severity"], f["rule"], loc, f.get("match") or f.get("detail", "")))
        if f["severity"] == "block" and f.get("fix"):
            print("          fix: %s" % f["fix"])
    j = res["judge"]
    if j.get("status") == "ok":
        print("  judge (%s): natural=%s score=%s" % (_judge_label(j), j["natural"], j["score"]))
        for c in j.get("calques") or []:
            print('    - [calque] "%s" (%s): %s -> %s' % (
                c["quote"], c.get("english_idiom", ""), c.get("intent", ""), c["fix"]))
        for it in j.get("issues") or []:
            print('    - "%s": %s -> %s' % (it["quote"], it["why"], it["fix"]))
        if nits:
            _print_nits(j)
        if show_rewrite and not res["pass"] and j.get("rewrite"):
            print("  suggested rewrite:")
            for line in j["rewrite"].splitlines():
                print("    " + line)
    elif j.get("why") == "lint block":
        print("  judge: skipped (fix the lint blocks first, or add --full)")
    elif j.get("why"):
        print("  judge: skipped (%s)" % j["why"])
    elif j.get("status") == "skipped":
        print("  judge: skipped (lint only: an audit, not a pass to publish)")
    else:
        print("  judge: %s (%s) %s" % (j.get("status"), j.get("backend"), j.get("error", "")))


def _cmd_check(a):
    _apply_settings(a)
    _one_of("FILE..., --text TEXT, --file FILE or --jsonl", a.files, a.file is not None, a.text is not None, a.jsonl)
    if a.files or a.jsonl:
        return _check_many(a)
    text = _read_input(a)
    lint_only = _lint_only(a)
    before = judges.stats()
    res = core.check(text, a.kind, _context(a), judge=not lint_only, use_cache=not a.no_cache, full=a.full)
    if a.json:
        res["usage"] = judges.stats_since(before)
    _print_check(res, a.json, nits=a.nits)
    if not a.json and not lint_only:
        print(_summary(before, [res]))
    return _exit_code(res["pass"], res["judge_available"], lint_only)


def _check_many(a):
    lint_only = _lint_only(a)
    if a.jsonl:
        try:
            sys.stdin.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
        items = many.jsonl_items(sys.stdin, a.kind, _context(a))
    else:
        items = many.file_items(a.files, a.kind, _context(a))
    before = judges.stats()
    results = core.check_many(items, judge=not lint_only, use_cache=not a.no_cache, workers=a.workers,
                              full=a.full)
    if a.json:
        print(many.as_json(items, results, judges.stats_since(before)))
    else:
        for line in many.report_lines(items, results, a.all, a.nits):
            print(line)
        print(_summary(before, results) + (" (lint only, not a pass to publish)" if lint_only else ""))
    return many.exit_code(results)


def _cmd_fix(a):
    _apply_settings(a)
    if _lint_only(a):
        raise many.InputError("fix needs a judge: lint rules give hints, not replacements. Drop --judge none")
    docs = []
    for p in many.expand(a.files):
        if os.path.splitext(p)[1].lower() in fix.NOT_PROSE:
            raise many.InputError("fix is for text and markdown; for %s use: idgate site --fix %s" % (p, p))
        try:
            text, bom = fix.read(p)
        except (OSError, UnicodeDecodeError) as e:
            raise many.InputError("cannot read %s: %s" % (p, e))
        docs.append({"id": p.replace(os.sep, "/"), "path": p, "old": text, "bom": bom})

    def check(rows):
        return core.check_many(
            [{"text": fix.prose(d["new"] if "new" in d else d["old"]), "kind": a.kind,
              "context": dict(_context(a), item_id=d["id"], source=a.source or "fix")} for d in rows],
            use_cache=not a.no_cache, workers=a.workers, full=True)

    before = judges.stats()
    results = check(docs)
    changes, changed = [], []
    for i, (d, res) in enumerate(zip(docs, results)):
        if res["pass"] or many.state(res) == "down":
            continue
        j = res["judge"]
        edits, _ = fix.plan(d["old"], (j.get("calques") or []) + (j.get("issues") or []))
        if not edits:
            continue
        d["new"] = fix.apply(d["old"], edits)
        changes += fix.diff(d["id"], d["old"], edits)
        changed.append(i)
    if changed and not a.dry_run:
        for i in changed:
            fix.write(docs[i]["path"], docs[i]["new"], docs[i]["bom"])
        for i, res in zip(changed, check([docs[i] for i in changed])):
            results[i] = res
    n = len(changed)
    if a.json:
        print(json.dumps({"dry_run": a.dry_run, "changed": [docs[i]["id"] for i in changed],
                          "changes": [{"at": h, "from": m[2:], "to": p[2:]} for h, m, p in changes],
                          "report": json.loads(many.as_json(docs, results, judges.stats_since(before)))},
                         ensure_ascii=False, separators=(",", ":")))
    else:
        for row in changes if a.all else changes[: many.SHOW]:
            print("\n".join(row))
        if not a.all and len(changes) > many.SHOW:
            print("and %d more changed lines, --all to see them" % (len(changes) - many.SHOW))
        for line in many.report_lines(docs, results, a.all):
            print(line)
        print("[idgate] %s %d of %d %s, %s" % (
            "would change" if a.dry_run else "changed", n, len(docs), "file" if len(docs) == 1 else "files",
            _usage(judges.stats_since(before))))
    return many.exit_code(results)


def _cmd_lint(a):
    _apply_settings(a)
    _one_of("FILE..., --text TEXT or --file FILE", a.files, a.file is not None, a.text is not None)
    ctx = _context(a)
    texts = many.file_items(a.files, a.kind, ctx) if a.files else [{"id": "", "text": _read_input(a)}]
    rows = [(t["id"], core.lint(t["text"], a.kind, ctx) + core.run_extra_checks(t["text"], a.kind, ctx)) for t in texts]
    n = sum(len(core.blocking(f)) for _, f in rows)
    if a.json:
        print(json.dumps([{"id": i, "findings": f} for i, f in rows] if a.files else rows[0][1],
                         ensure_ascii=False, indent=2))
        return 1 if n else 0
    for name, found in rows:
        for x in found:
            at = ("%s:%s" % (name, x["line"]) if x.get("line") else name) if name else "line %s" % x["line"] if x.get("line") else "text"
            print('[%s] %s  "%s" -> %s  (%s)' % (x["severity"], at, x.get("match") or x.get("detail", ""),
                                                x.get("fix") or x.get("why", ""), x["rule"]))
    files = "%d files, " % len(rows) if len(rows) > 1 else ""
    print("%s  %s%d block, %d warn" % ("FAIL" if n else "PASS", files, n, sum(len(f) for _, f in rows) - n))
    return 1 if n else 0


def _cmd_gate(a):
    _apply_settings(a)
    _one_of("FILE, --text TEXT or --file FILE", a.path, a.file is not None, a.text is not None)
    a.file = a.path or a.file
    text = _read_input(a)
    lint_only = _lint_only(a)
    if lint_only:
        res = core.check(text, a.kind, _context(a), judge=False)
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
        sys.stderr.write("[idgate] %s, lint only (no judge, no rewrite), %s\n" % (
            "PASS" if res["pass"] else "FAIL", res["reason"]))
        return _exit_code(res["pass"], None, True)
    before = judges.stats()
    g = core.gate(text, a.kind, _context(a), rewrite=not a.no_rewrite, max_rounds=a.max_rounds,
                  use_cache=not a.no_cache)
    if a.json:
        print(json.dumps(g, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(g["final_text"] if g["final_text"].endswith("\n") else g["final_text"] + "\n")
        sys.stdout.flush()
        sys.stderr.write("[idgate] %s, rounds=%d, changed=%s, %s\n" % (
            "PASS" if g["passed"] else "FAIL (hold it, do not publish)", g["rounds"],
            g["report"]["changed"], g["report"]["reason"]))
        sys.stderr.write("[idgate] %s\n" % _usage(judges.stats_since(before)))
    return _exit_code(g["passed"], g["report"]["judge_available"])


def _must_exist(paths):
    """A misspelled folder has no bad text in it, so a gate must never call it a pass."""
    gone = [p for p in paths if not os.path.exists(p)]
    if gone:
        raise many.InputError("no such path: %s" % ", ".join(gone))


def _cmd_sweep(a):
    _apply_settings(a)
    _one_of("DIR or --dir DIR", a.path, a.dir)
    a.dir = a.path or a.dir
    _must_exist([a.dir])
    files = []
    for root, dirs, names in os.walk(a.dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in site.SKIP_DIRS)
        for n in names:
            if fnmatch.fnmatch(n, a.glob):
                files.append(os.path.join(root, n))
    files.sort()
    if a.limit:
        files = files[: a.limit]
    lint_only = _lint_only(a)
    paths, items = [], []
    for p in files:
        try:
            with open(p, encoding="utf-8") as fh:
                body = core.strip_frontmatter(fh.read())
        except (OSError, UnicodeDecodeError) as e:
            if not a.json:
                print("SKIP  %s (%s)" % (p, e))
            continue
        ctx = dict(_context(a), item_id=os.path.relpath(p, a.dir), source=a.source or "sweep")
        paths.append(p)
        items.append({"text": body, "kind": a.kind, "context": ctx})
    before = judges.stats()
    results = core.check_many(items, judge=not lint_only, use_cache=not a.no_cache, workers=a.workers,
                              full=a.full)
    n_fail = n_unavail = 0
    rows = []
    for p, res in zip(paths, results):
        if not res["pass"]:
            if res["judge_available"] is False and not res["blocking"]:
                n_unavail += 1
            else:
                n_fail += 1
        j = res["judge"]
        js = "score=%s" % j.get("score") if j.get("status") == "ok" else j.get("status")
        rows.append({"file": p, "pass": res["pass"], "blocking": res["blocking"], "judge": js,
                     "reason": res["reason"]})
        if not a.json:
            print("%s  %-56s %-9s block=%s" % ("PASS" if res["pass"] else "FAIL", os.path.relpath(p, a.dir)[:56],
                                               js, ",".join(res["blocking"]) or "-"))
            if not res["pass"]:
                for f in (j.get("calques") or []) + (j.get("issues") or []):
                    print('      - "%s" -> %s' % (f["quote"][:80], f["fix"][:80]))
            if a.nits:
                _print_nits(j)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print("\n%d files, %d failed, %d judge unavailable%s" % (
            len(rows), n_fail, n_unavail, " (lint only)" if lint_only else ""))
        if not lint_only:
            print(_summary(before, results))
    if n_unavail:
        return 2
    return 1 if n_fail else 0


# ─────────────────────────── site ───────────────────────────

def _site_lint(units, show_warn, as_json, files):
    blocks = warns = 0
    out = []
    for u in units:
        ctx = {"register": u["register"]}
        kind = "heading" if u["scope"] == "heading" else "page"
        for f in core.lint(u["text"], kind, ctx):
            if f["severity"] == "block":
                blocks += 1
            else:
                warns += 1
            out.append({"file": u["file"], "line": u["line"], "key": u["key"], "text": u["text"], **f})
            if as_json or (f["severity"] != "block" and not show_warn):
                continue
            print("%s  %s:%s  [%s]  %s" % ("BLOCK" if f["severity"] == "block" else "warn ", u["file"], u["line"],
                                          f["rule"], u["key"]))
            print('       "%s"' % u["text"][:160])
            if f["severity"] == "block":
                print('       hit: "%s". %s' % (f["match"], f["fix"]))
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("[idgate] %d files, %d Indonesian strings checked: %d block, %d warn (lint only)" % (
            files, len(units), blocks, warns))
    return 1 if blocks else 0


def _site_context(b):
    return {"source": "site", "item_id": b["id"], "register": b["register"]}


def _fix_batch(b, rounds, use_cache):
    t0 = time.time()
    g = core.gate(b["text"], kind="page", context=_site_context(b), rewrite=True, max_rounds=rounds,
                  use_cache=use_cache, full=True)
    rep = g["report"]
    last = (rep.get("history") or [{}])[-1]
    j = last.get("judge") or {}
    return {"passed": g["passed"], "reason": rep["reason"], "rounds": g["rounds"],
            "judge_available": rep.get("judge_available"), "final_text": g["final_text"],
            "changed": g["final_text"] != b["text"], "score": j.get("score"), "blocking": last.get("blocking"),
            "issues": j.get("issues"), "calques": j.get("calques"), "nits": j.get("nits"),
            "secs": round(time.time() - t0, 1)}


def _site_results(batches, a):
    """Yield (batch, result). Checking shares judge calls (check_many); --fix repairs the
    batches one by one, in parallel. A lint block in one string must not hide what the judge
    finds in the other strings of a batch, so every batch is judged (full)."""
    if not a.fix:
        t0 = time.time()
        results = core.check_many(
            [{"text": b["text"], "kind": "page", "context": _site_context(b)} for b in batches],
            use_cache=not a.no_cache, workers=a.workers, full=True)
        secs = round(time.time() - t0, 1)
        for b, r in zip(batches, results):
            j = r["judge"]
            yield b, {"passed": r["pass"], "reason": r["reason"], "rounds": 0, "secs": secs,
                      "judge_available": r["judge_available"], "final_text": b["text"], "changed": False,
                      "score": j.get("score"), "blocking": r["blocking"], "issues": j.get("issues"),
                      "calques": j.get("calques"), "nits": j.get("nits")}
        return

    def work(b):
        try:
            return b, _fix_batch(b, a.rounds, not a.no_cache)
        except Exception as e:  # noqa: BLE001  fail-closed
            return b, {"passed": False, "reason": "error: %s: %s" % (type(e).__name__, e),
                       "judge_available": False, "final_text": b["text"], "changed": False}

    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as ex:
        for fut in as_completed([ex.submit(work, b) for b in batches]):
            yield fut.result()


def _cmd_site(a):
    _apply_settings(a)
    _must_exist(a.paths)
    files = site.walk(a.paths, include_ts=a.include_ts, exclude=a.exclude or ())
    units = site.extract(files, include_ts=a.include_ts)
    if a.only:
        units = [u for u in units if re.search(a.only, u["file"])]
    if a.dump:
        slim = [{k: v for k, v in u.items() if k != "parts"} for u in units]
        with open(a.dump, "w", encoding="utf-8") as fh:
            json.dump({"units": slim}, fh, ensure_ascii=False, indent=1)
        print("[idgate] %d units from %d files written to %s" % (len(units), len(files), a.dump))
        return 0
    if _lint_only(a):
        return _site_lint(units, a.warn, a.json, len(files))

    batches = site.build_batches(units, a.batch_chars)
    print("[idgate] %d files, %d Indonesian strings, %d batches, %d characters" % (
        len(files), len(units), len(batches), sum(len(b["text"]) for b in batches)), flush=True)
    if a.plan or not batches:
        return 0
    rows, rewrites = [], []
    before = judges.stats()
    for b, res in _site_results(batches, a):
        row = {k: res.get(k) for k in ("passed", "reason", "rounds", "score", "judge_available", "secs",
                                        "blocking", "issues")}
        row.update(id=b["id"], group=b["group"], chars=len(b["text"]), unresolved=[])
        if res.get("changed"):
            parts, why = site.split_back(b, res["final_text"])
            if parts is None:
                row["unresolved"] = [it["text"][:200] for it in b["items"]]
                row["reason"] += " | cannot map back: " + why
            else:
                for it, new in zip(b["items"], parts):
                    if new is None:
                        row["unresolved"].append(it["text"][:200])
                        continue
                    if site._norm(new) == site._norm(it["text"]):
                        continue
                    for u in it["units"]:
                        rewrites.append({"id": u["id"], "file": u["file"], "from": u["judgeText"], "to": new,
                                         "batch": b["id"], "batch_passed": res["passed"]})
        rows.append(row)
        st = "PASS" if res["passed"] else ("JUDGE-DOWN" if res.get("judge_available") is False else "FAIL")
        print("[%d/%d] %-10s %-50s score=%s rounds=%s %ss %s" % (
            len(rows), len(batches), st, b["id"][:50], res.get("score"), res.get("rounds"), res.get("secs"),
            "" if res["passed"] else res["reason"][:120]), flush=True)
        if not res["passed"] and not a.fix:
            for c in res.get("calques") or []:
                print('         - [calque] "%s" (%s) -> %s' % (c["quote"][:80], c.get("english_idiom", ""), c["fix"][:80]))
            for it in res.get("issues") or []:
                print('         - "%s": %s -> %s' % (it["quote"][:80], it["why"], it["fix"][:80]))

    applied, skipped = [], []
    if a.fix and rewrites:
        applied, skipped = site.apply_rewrites(rewrites, include_ts=a.include_ts)
        for s in skipped:
            print("  SKIPPED %s: %s" % (s["id"], s["why"]))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as fh:
            json.dump({"batches": rows, "rewrites": rewrites, "applied": applied, "skipped": skipped},
                      fh, ensure_ascii=False, indent=1)
    n_fail = sum(1 for r in rows if not r["passed"])
    n_dead = sum(1 for r in rows if not r["passed"] and r.get("judge_available") is False)
    print("[idgate] %d batches: %d passed, %d failed, %d judge unavailable%s" % (
        len(rows), len(rows) - n_fail, n_fail - n_dead, n_dead,
        ", %d strings rewritten in place, %d skipped" % (len(applied), len(skipped)) if a.fix else ""), flush=True)
    print("[idgate] %s" % _usage(judges.stats_since(before)))
    if n_dead:
        return 2
    return 1 if n_fail else 0


def _cmd_cache(a):
    _apply_settings(a)
    d = core.SETTINGS.data_dir
    if a.action == "clear":
        print("[idgate] cache cleared: %d verdicts removed" % cache.clear(d))
        return 0
    st = cache.stats(d)
    if a.json:
        print(json.dumps(st, ensure_ascii=False, separators=(",", ":")))
    else:
        print("%d verdicts, %.1f KB, %s" % (st["entries"], st["bytes"] / 1024.0, st["path"]))
    return 0


def _cmd_mode(a):
    _apply_settings(a)
    print(core.mode())
    return 0


def _cmd_guides(a):
    for g in core.list_guides():
        print("%-16s %s" % (g, os.path.join(core.GUIDES_DIR, g + ".md")))
    return 0


def _cmd_bench(a):
    _apply_settings(a)
    ctx = {"source": "bench"}
    return bench.command(a, ctx, _lint_only(a))


def _cmd_doctor(a):
    _apply_settings(a)
    return doctor.command(a)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="idgate",
        description="id-voice-gate: catch Indonesian text that reads like a translation, before it ships.",
        epilog="Exit codes: 0 pass, 1 fail, 2 judge unavailable (hold the text).")
    ap.add_argument("--version", action="version", version="idgate " + __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def judge_opts(p):
        p.add_argument("--judge", choices=judges.BACKENDS, help="judge backend (default auto, env IDGATE_JUDGE)")
        p.add_argument("--model", help="judge model (default: sonnet for claude-cli, claude-sonnet-5-5 for anthropic-api)")
        p.add_argument("--judge-cmd", help="shell command for --judge command: prompt on stdin, JSON on stdout")
        p.add_argument("--timeout", type=int, help="judge timeout in seconds (default 240)")
        p.add_argument("--no-cache", action="store_true", help="ask the judge again even when a verdict is cached")

    def text_opts(p, needs_input=True, required=True):
        if needs_input:
            g = p.add_mutually_exclusive_group(required=required)
            g.add_argument("--file", help="file to read, or - for stdin")
            g.add_argument("--text", help="text to check")
        p.add_argument("--kind", default="post", choices=core.KINDS)
        p.add_argument("--register", choices=core.REGISTERS, help="default: casual when the text uses gw/lo, else formal")
        p.add_argument("--guide", help="style guide: a shipped name (see `idgate guides`) or a path")
        p.add_argument("--rules", help="rules.json to use instead of the shipped one")
        p.add_argument("--skip-rule", action="append", help="rule id to skip (repeatable)")
        p.add_argument("--extra-check", help="shell command: JSON {text, kind, register} on stdin, JSON list of findings out")
        p.add_argument("--audience", help="who reads it, passed to the judge")
        p.add_argument("--source", help="label written to the decision log")
        p.add_argument("--id", help="item id written to the decision log")
        p.add_argument("--data-dir", help="cache, log and mode file (default .idgate, env IDGATE_DATA_DIR)")
        p.add_argument("--json", action="store_true", help="full result as JSON")

    def report_opts(p):
        p.add_argument("--full", action="store_true", help="judge a text even when lint blocks it")
        p.add_argument("--nits", action="store_true", help="also print nits (taste, never a fail)")
        p.add_argument("--workers", type=int, default=4, help="judge calls run in parallel")

    p = sub.add_parser("check", help="lint and judge one text, or many files at once")
    p.add_argument("files", nargs="*", metavar="FILE", help='files or globs ("docs/**/*.md"), one text each')
    p.add_argument("--jsonl", action="store_true",
                   help='many texts on stdin: {"id","text","kind","register","audience"} per line')
    p.add_argument("--all", action="store_true", help="print every failing text, not only the first 20")
    report_opts(p)
    text_opts(p, required=False)
    judge_opts(p)
    p.add_argument("--lint-only", action="store_true", help="no judge: an audit, not a pass to publish")
    p.set_defaults(fn=_cmd_check)

    p = sub.add_parser("fix", help="check files and put the judge's fixes in place")
    p.add_argument("files", nargs="+", metavar="FILE", help="text or markdown files, or globs")
    p.add_argument("--dry-run", action="store_true", help="show the changes, write nothing")
    p.add_argument("--all", action="store_true", help="print every change, not only the first 20")
    p.add_argument("--workers", type=int, default=4, help="judge calls run in parallel")
    text_opts(p, needs_input=False)
    judge_opts(p)
    p.set_defaults(fn=_cmd_fix)

    p = sub.add_parser("lint", help="deterministic rules only, no judge")
    p.add_argument("files", nargs="*", metavar="FILE", help="files or globs, one text each")
    text_opts(p, required=False)
    p.set_defaults(fn=_cmd_lint)

    p = sub.add_parser("gate", help="check, rewrite on failure, check again; prints the final text")
    p.add_argument("path", nargs="?", metavar="FILE", help="the text to print, fixed if needed")
    text_opts(p, required=False)
    judge_opts(p)
    p.add_argument("--max-rounds", type=int, default=2)
    p.add_argument("--no-rewrite", action="store_true", help="check only: for text a human already approved")
    p.add_argument("--lint-only", action="store_true")
    p.set_defaults(fn=_cmd_gate)

    p = sub.add_parser("sweep", help="check every file in a folder, one file = one text")
    p.add_argument("path", nargs="?", metavar="DIR", help="the folder")
    text_opts(p, needs_input=False)
    judge_opts(p)
    report_opts(p)
    p.add_argument("--dir", help="the same folder, as a flag")
    p.add_argument("--glob", default="*.md")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--lint-only", action="store_true")
    p.set_defaults(fn=_cmd_sweep)

    p = sub.add_parser("site", help="scan a site or app: md, html, locale files, subtitles (and TS/TSX)")
    p.add_argument("paths", nargs="+", help="files or folders")
    judge_opts(p)
    p.add_argument("--include-ts", action="store_true", help="also string literals in .ts .tsx .js .jsx .mjs, and JSX text")
    p.add_argument("--exclude", action="append", help="glob of files to skip, relative path (repeatable)")
    p.add_argument("--only", help="regex on file path")
    p.add_argument("--lint-only", action="store_true")
    p.add_argument("--warn", action="store_true", help="with --lint-only: print warn findings too")
    p.add_argument("--fix", action="store_true", help="rewrite failing batches and write the result back into the files")
    p.add_argument("--rounds", type=int, default=2, help="rewrite rounds per batch with --fix")
    p.add_argument("--workers", type=int, default=4, help="batches judged in parallel")
    p.add_argument("--batch-chars", type=int, default=site.BATCH_CHARS)
    p.add_argument("--plan", action="store_true", help="count batches, call no judge")
    p.add_argument("--dump", help="write the extracted strings to a JSON file and stop")
    p.add_argument("--report", help="write per-batch results and rewrites to a JSON file")
    p.add_argument("--rules")
    p.add_argument("--guide")
    p.add_argument("--data-dir")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_site)

    p = sub.add_parser("bench", help="measure a judge on the labelled test set (calls the judge)")
    judge_opts(p)
    p.add_argument("--set", metavar="FILE", help='your own JSON lines: {"id","text","bad":[...]} per line')
    p.add_argument("--lint-only", action="store_true", help="measure the rules alone: no judge, free, offline")
    p.add_argument("--workers", type=int, default=4, help="judge calls run in parallel")
    p.add_argument("--guide", help="style guide: a shipped name or a path")
    p.add_argument("--data-dir")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_bench)

    p = sub.add_parser("doctor", help="which judge, is it logged in, what is loaded")
    judge_opts(p)
    p.add_argument("--call", action="store_true", help="also send one tiny test request to the judge")
    p.add_argument("--rules")
    p.add_argument("--data-dir")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_doctor)

    p = sub.add_parser("init", help="add the lint-only pre-commit hook to this project")
    p.add_argument("--github-action", action="store_true", help="also write .github/workflows/idgate.yml")
    p.add_argument("--site", action="store_true", help="also lint locale files and pages")
    p.add_argument("--dir", default=".", help="project folder (default: here)")
    p.set_defaults(fn=scaffold.init)

    p = sub.add_parser("cache", help="verdict cache: stats or clear")
    p.add_argument("action", choices=("stats", "clear"))
    p.add_argument("--data-dir")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_cache)

    p = sub.add_parser("mode", help="print the active mode: enforce or shadow")
    p.add_argument("--data-dir")
    p.set_defaults(fn=_cmd_mode)

    p = sub.add_parser("guides", help="list the shipped style guides")
    p.set_defaults(fn=_cmd_guides)

    p = sub.add_parser("guide", help="write a starter file for your own style guide")
    p.add_argument("action", choices=("new",))
    p.add_argument("name")
    p.add_argument("--dir", default=".")
    p.set_defaults(fn=scaffold.guide_new)
    return ap


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except (many.InputError, OSError, UnicodeDecodeError) as e:
        sys.stderr.write("[idgate] %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
