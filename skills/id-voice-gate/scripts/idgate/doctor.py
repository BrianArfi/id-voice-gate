# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`idgate doctor`: which judge, is it logged in, what is loaded. A model is called only with --call.

Login is read from the exit code of the CLI's own status command. Its output is never
printed, because it can name the account. Keys are reported as set or not set.
"""
import json
import os
import re
import shutil
import subprocess
import time

from . import __version__, cache, core, judges

# backend -> (binary finder, the word `--help` must list, the status command)
STATUS = {"claude-cli": (judges.claude_bin, "auth", ["auth", "status"]),
          "codex-cli": (judges.codex_bin, "login", ["login", "status"])}
PROMPT = 'Answer with this JSON object: {"ok": true}'


def _quiet(cmd):
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30)


def login_state(backend):
    """-> (state, detail). state: yes | no | unknown."""
    if backend in STATUS:
        find, word, status = STATUS[backend]
        exe = shutil.which(find() or "")
        if not exe:
            return "no", "program not found"
        try:
            # An old CLI without the subcommand would read it as a prompt, so look first.
            if not re.search(r"^\s+%s\b" % word, _quiet([exe, "--help"]).stdout or "", re.M):
                return "unknown", "this version has no status command, try --call"
            ok = _quiet([exe] + status).returncode == 0
        except (OSError, subprocess.SubprocessError) as e:
            return "unknown", type(e).__name__
        return ("yes", "") if ok else ("no", "run: %s %s" % (os.path.basename(exe).split(".")[0],
                                                            "auth login" if word == "auth" else "login"))
    if backend == "anthropic-api":
        return ("yes", "key set") if os.environ.get("ANTHROPIC_API_KEY") else ("no", "set ANTHROPIC_API_KEY")
    if backend == "openai-compatible":
        return ("unknown", "base URL set, try --call") if os.environ.get("IDGATE_BASE_URL") \
            else ("no", "set IDGATE_BASE_URL")
    if backend == "command":
        return ("unknown", "your command, try --call") if core.SETTINGS.judge_cmd \
            else ("no", "set IDGATE_JUDGE_CMD or --judge-cmd")
    return "unknown", "no status command, try --call"


def test_call(backend, model):
    before, t0 = judges.stats(), time.time()
    try:
        judges.call(backend, PROMPT, model=model, timeout=core.SETTINGS.timeout,
                    command=core.SETTINGS.judge_cmd)
    except judges.JudgeUnavailable as e:
        return {"ok": False, "error": str(e)[:300]}
    u = judges.stats_since(before)
    return {"ok": True, "seconds": round(time.time() - t0, 1), "tokens": u["tokens_in"] + u["tokens_out"],
            "cost_usd": u["cost_usd"] if u["priced"] else None}


def gather(call=False):
    s = core.SETTINGS
    out = {"version": __version__, "judge": "", "model": "", "logged_in": "", "detail": "", "call": None,
           "mode": core.mode(), "extra_check": bool(s.extra_cmd)}
    if s.backend == "none":
        out.update(judge="none", detail="lint only")
    else:
        try:
            out["judge"] = judges.resolve(s.backend)
        except judges.JudgeUnavailable as e:
            out["detail"] = str(e)
        if out["judge"]:
            out["model"] = judges.model_for(out["judge"], s.model)
            out["logged_in"], out["detail"] = login_state(out["judge"])
            if call:
                out["call"] = test_call(out["judge"], out["model"])
    try:
        rules = core.load_rules()["rules"]
        out["rules"] = {"file": s.rules_path, "total": len(rules),
                        "block": sum(1 for r in rules if r.get("severity") == "block")}
    except (OSError, ValueError, KeyError, re.error) as e:
        out["rules"] = {"file": s.rules_path, "error": str(e)[:200]}
    out["guides"] = core.list_guides()
    out["cache"] = cache.stats(s.data_dir)
    bad_judge = s.backend != "none" and (
        not out["judge"] or (not out["call"]["ok"] if out["call"] else out["logged_in"] == "no"))
    out["ok"] = not bad_judge and "error" not in out["rules"]
    return out


def report_lines(d):
    lines = ["idgate %s, mode %s" % (d["version"], d["mode"])]
    if not d["judge"]:
        lines.append("judge: NONE FOUND. %s" % d["detail"])
    elif d["judge"] == "none":
        lines.append("judge: none (lint only)")
    else:
        lines.append("judge: %s %s, logged in: %s%s" % (
            d["judge"], d["model"], d["logged_in"], " (%s)" % d["detail"] if d["detail"] else ""))
        c = d["call"]
        if not c:
            lines.append("test call: not run, add --call (one tiny request to the model)")
        elif c["ok"]:
            lines.append("test call: ok, %ss%s%s" % (
                c["seconds"], ", {:,} tokens".format(c["tokens"]) if c["tokens"] else "",
                ", $%.4f" % c["cost_usd"] if c["cost_usd"] is not None else ""))
        else:
            lines.append("test call: FAILED. %s" % c["error"])
    r = d["rules"]
    if "error" in r:
        lines.append("rules: BROKEN %s: %s" % (r["file"], r["error"]))
    else:
        lines.append("rules: %d loaded (%d block) from %s" % (r["total"], r["block"], r["file"]))
    lines.append("guides: %s" % ", ".join(d["guides"]))
    lines.append("cache: %d verdicts, %.1f KB, %s" % (
        d["cache"]["entries"], d["cache"]["bytes"] / 1024.0, d["cache"]["path"]))
    if d["extra_check"]:
        lines.append("extra check: set")
    return lines


def command(a):
    d = gather(a.call)
    if a.json:
        print(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    else:
        for line in report_lines(d):
            print(line)
    return 0 if d["ok"] else 2
