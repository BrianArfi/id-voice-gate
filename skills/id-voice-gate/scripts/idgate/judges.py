# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""Judge backends. Each one takes a system prompt and a user prompt and returns the raw answer.

    auto               (default) the first available of: claude-cli, codex-cli,
                       anthropic-api (ANTHROPIC_API_KEY), openai-compatible
                       (IDGATE_BASE_URL), gemini-cli.
    claude-cli         headless Claude Code with every extra switched off. Binary from
                       CLAUDE_BIN, else `claude` on PATH. Uses your Claude login.
    codex-cli          `codex exec`, read-only. Binary from CODEX_BIN.
    gemini-cli         `gemini`, prompt on stdin. Binary from GEMINI_BIN.
    openai-compatible  any /chat/completions endpoint: IDGATE_BASE_URL, IDGATE_API_KEY,
                       IDGATE_MODEL (OpenRouter, Ollama, LM Studio, vLLM).
    anthropic-api      Anthropic Messages API. Needs ANTHROPIC_API_KEY.
    command            any shell command: prompt on stdin, JSON verdict on stdout.
    none               no judge: lint only, and every result says so.

Every failure raises JudgeUnavailable. The caller treats that as NOT passed.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

CONCRETE = ("claude-cli", "codex-cli", "anthropic-api", "openai-compatible", "gemini-cli",
            "command", "none")
BACKENDS = ("auto",) + CONCRETE

DEFAULT_MODELS = {
    "claude-cli": "sonnet",
    "anthropic-api": "claude-sonnet-5-5",
    "codex-cli": "",
    "gemini-cli": "",
    "openai-compatible": "",
    "command": "",
    "none": "",
}

ANTHROPIC_VERSION = "2023-06-01"
MAX_TOKENS = int(os.environ.get("IDGATE_MAX_TOKENS") or 8192)
JSON_SUFFIX = "\n\nReply with ONLY valid JSON, no other text, no code fence."


class JudgeUnavailable(Exception):
    pass


def model_for(backend, override=""):
    return override or DEFAULT_MODELS.get(backend, "")


# ───────────────────────────── usage ─────────────────────────────
# Totals for the whole process, so a command can print "1 call, 9,440 tokens, $0.02".
# Tokens and cost stay 0 when the backend does not report them; `priced` counts the calls
# that reported a cost.

_STATS_LOCK = threading.Lock()
STATS = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "priced": 0}


def stats():
    with _STATS_LOCK:
        return dict(STATS)


def stats_since(before):
    now = stats()
    return {k: now[k] - before[k] for k in now}


def _record(tokens_in=0, tokens_out=0, cost=None):
    with _STATS_LOCK:
        STATS["calls"] += 1
        STATS["tokens_in"] += int(tokens_in or 0)
        STATS["tokens_out"] += int(tokens_out or 0)
        if cost is not None:
            STATS["cost_usd"] += float(cost)
            STATS["priced"] += 1


# ───────────────────────────── which judge ─────────────────────────────

def _bin(env, name):
    return os.environ.get(env) or shutil.which(name)


def claude_bin():
    """CLAUDE_BIN wins, then `claude` on PATH. None when neither exists."""
    return _bin("CLAUDE_BIN", "claude")


def codex_bin():
    return _bin("CODEX_BIN", "codex")


def gemini_bin():
    return _bin("GEMINI_BIN", "gemini")


AUTO_ORDER = (
    ("claude-cli", claude_bin),
    ("codex-cli", codex_bin),
    ("anthropic-api", lambda: os.environ.get("ANTHROPIC_API_KEY")),
    ("openai-compatible", lambda: os.environ.get("IDGATE_BASE_URL")),
    ("gemini-cli", gemini_bin),
)
_SAID = set()


def resolve(backend):
    """'auto' -> the first available backend, named once on stderr. Other names pass through."""
    if backend != "auto":
        return backend
    for name, found in AUTO_ORDER:
        if found():
            if name not in _SAID:
                _SAID.add(name)
                sys.stderr.write("[idgate] judge: %s (auto; choose with --judge or IDGATE_JUDGE)\n" % name)
            return name
    raise JudgeUnavailable(
        "no judge found: install Claude Code or Codex CLI, or set ANTHROPIC_API_KEY or "
        "IDGATE_BASE_URL. Or run with --lint-only")


# ───────────────────────────── helpers ─────────────────────────────

def parse_json(text):
    """Parse a JSON object from model output. Tolerates a code fence or chatter around it."""
    if not text or not text.strip():
        raise ValueError("empty output")
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`").strip()
        if s[:4].lower() == "json":
            s = s[4:].strip()
    try:
        return json.loads(s)
    except ValueError:
        pass
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        return json.loads(s[start:end + 1])
    raise ValueError("no JSON object in output: %r" % s[:200])


def _join(system, user):
    """One prompt for backends that have no system prompt."""
    return system + "\n\n" + user if system else user


def _kill_tree(proc):
    """Kill a program and its children. An npm shim (.cmd, sh) starts the real program as a
    child: killing only the shim leaves the child holding the pipes, and we would wait for it."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    proc.kill()


def _run(label, cmd, stdin, timeout, **kw):
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace",
                                start_new_session=os.name != "nt", **kw)
    except OSError as e:
        raise JudgeUnavailable("%s could not start: %s" % (label, e))
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise JudgeUnavailable("%s timed out after %ss" % (label, timeout))
    except BaseException:
        _kill_tree(proc)
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _failed(label, proc, detail=""):
    msg = detail or (proc.stderr or proc.stdout or "").strip()
    return JudgeUnavailable("%s exit %s: %s" % (label, proc.returncode, msg[:300]))


# ───────────────────────────── claude-cli ─────────────────────────────

# Flag -> value (None = switch). Without these, `claude -p` loads the whole Claude Code
# setup (tools, MCP servers, settings, memory) into every call.
LEAN_FLAGS = (
    ("--no-chrome", None),
    ("--tools", ""),
    ("--strict-mcp-config", None),
    ("--setting-sources", ""),
    ("--disable-slash-commands", None),
    ("--no-session-persistence", None),
)
# For a CLI too old to know --tools: the judge must still have no tools.
OLD_DISALLOWED_TOOLS = ["Bash", "Read", "Edit", "Write", "NotebookEdit", "Task",
                        "WebFetch", "WebSearch", "Glob", "Grep"]
_DROPPED = set()  # flags this CLI rejected, remembered for the process
_KEEP_CLAUDE_ENV = ("CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CODE_OAUTH_TOKEN")


def clean_env(env=None):
    """The environment for a nested `claude -p`: nothing that ties it to a running session."""
    env = dict(os.environ if env is None else env)
    for k in list(env):
        up = k.upper()
        if up == "CLAUDECODE" or (up.startswith("CLAUDE_CODE_") and up not in _KEEP_CLAUDE_ENV
                                  and not up.startswith("CLAUDE_CODE_USE_")):
            del env[k]
    return env


def _claude_cmd(exe, model, system_file):
    cmd = [exe, "-p"]
    if model:
        cmd += ["--model", model]
    if "--output-format" not in _DROPPED:
        cmd += ["--output-format", "json"]
    for flag, value in LEAN_FLAGS:
        if flag not in _DROPPED:
            cmd += [flag] if value is None else [flag, value]
    if "--tools" in _DROPPED:
        cmd += ["--disallowed-tools", *OLD_DISALLOWED_TOOLS]
    if system_file and "--system-prompt-file" not in _DROPPED:
        cmd += ["--system-prompt-file", system_file]
    return cmd


def _rejected_flag(output):
    """The flag an older CLI says it does not know, if it is one of ours."""
    low = output.lower()
    if not any(w in low for w in ("unknown option", "unknown argument", "unrecognized", "unexpected argument")):
        return None
    ours = [f for f, _ in LEAN_FLAGS] + ["--output-format", "--system-prompt-file"]
    for flag in ours:
        if flag in output and flag not in _DROPPED:
            return flag
    return None


def _claude_cli(system, user, model, timeout):
    exe = claude_bin()
    if not exe:
        raise JudgeUnavailable("claude CLI not found: install Claude Code, or set CLAUDE_BIN")
    with tempfile.TemporaryDirectory(prefix="idgate-p-") as prompts, \
            tempfile.TemporaryDirectory(prefix="idgate-cwd-") as empty:
        system_file = ""
        if system:
            system_file = os.path.join(prompts, "system.txt")
            with open(system_file, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(system)
        for _ in range(len(LEAN_FLAGS) + 3):
            stdin = _join(system, user) if "--system-prompt-file" in _DROPPED else user
            proc = _run("claude CLI", _claude_cmd(exe, model, system_file), stdin, timeout,
                        cwd=empty, env=clean_env())
            if proc.returncode == 0:
                break
            flag = _rejected_flag((proc.stderr or "") + (proc.stdout or ""))
            if not flag:
                break
            _DROPPED.add(flag)
    out = proc.stdout or ""
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("type") == "result":
        u = data.get("usage") or {}
        _record(sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                            "cache_read_input_tokens")),
                u.get("output_tokens"), data.get("total_cost_usd"))
        if proc.returncode != 0 or data.get("is_error"):
            raise _failed("claude CLI", proc, str(data.get("result") or data.get("subtype") or ""))
        return str(data.get("result") or "")
    if proc.returncode != 0:
        raise _failed("claude CLI", proc)
    _record()
    return out


# ───────────────────────────── codex-cli, gemini-cli ─────────────────────────────

def _codex_cli(system, user, model, timeout):
    exe = codex_bin()
    if not exe:
        raise JudgeUnavailable("codex CLI not found: install Codex, or set CODEX_BIN")
    with tempfile.TemporaryDirectory(prefix="idgate-o-") as outdir, \
            tempfile.TemporaryDirectory(prefix="idgate-cwd-") as empty:
        answer = os.path.join(outdir, "answer.txt")
        cmd = [exe, "exec", "--sandbox", "read-only", "--skip-git-repo-check",
               "--output-last-message", answer]
        if model:
            cmd += ["--model", model]
        proc = _run("codex CLI", cmd + ["-"], _join(system, user), timeout, cwd=empty)
        if proc.returncode != 0:
            raise _failed("codex CLI", proc)
        _record()
        try:
            with open(answer, encoding="utf-8") as fh:
                return fh.read()
        except OSError:
            raise JudgeUnavailable("codex CLI wrote no answer file")


def _gemini_cli(system, user, model, timeout):
    exe = gemini_bin()
    if not exe:
        raise JudgeUnavailable("gemini CLI not found: install Gemini CLI, or set GEMINI_BIN")
    cmd = [exe] + (["--model", model] if model else [])
    with tempfile.TemporaryDirectory(prefix="idgate-cwd-") as empty:
        proc = _run("gemini CLI", cmd, _join(system, user), timeout, cwd=empty)
    if proc.returncode != 0:
        raise _failed("gemini CLI", proc)
    _record()
    return proc.stdout or ""


# ───────────────────────────── HTTP APIs ─────────────────────────────

def _post(label, url, body, headers, timeout):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers=dict(headers, **{"content-type": "application/json"}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise JudgeUnavailable("%s HTTP %s: %s" % (label, e.code, detail))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise JudgeUnavailable("%s unreachable: %s" % (label, e))


def anthropic_url():
    return (os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/") + "/v1/messages"


def _anthropic_api(system, user, model, timeout):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise JudgeUnavailable("ANTHROPIC_API_KEY is not set")
    body = {"model": model, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": user}]}
    if system:
        body["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    data = _post("Anthropic API", anthropic_url(), body,
                 {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}, timeout)
    u = data.get("usage") or {}
    _record(sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                        "cache_read_input_tokens")), u.get("output_tokens"))
    return "".join(c.get("text", "") for c in data.get("content") or [] if c.get("type") == "text")


def _openai_compatible(system, user, model, timeout):
    base = (os.environ.get("IDGATE_BASE_URL") or "").rstrip("/")
    if not base:
        raise JudgeUnavailable("IDGATE_BASE_URL is not set (for example http://localhost:11434/v1)")
    if not model:
        raise JudgeUnavailable("openai-compatible needs a model: set IDGATE_MODEL or --model")
    messages = ([{"role": "system", "content": system}] if system else []) + \
        [{"role": "user", "content": user}]
    key = os.environ.get("IDGATE_API_KEY")
    data = _post("judge API", base + "/chat/completions", {"model": model, "messages": messages},
                 {"authorization": "Bearer " + key} if key else {}, timeout)
    u = (data.get("usage") if isinstance(data, dict) else None) or {}
    _record(u.get("prompt_tokens"), u.get("completion_tokens"))
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise JudgeUnavailable("judge API answer has no choices[0].message.content")


# ───────────────────────────── command ─────────────────────────────

def _command(system, user, command, timeout):
    if not command:
        raise JudgeUnavailable("judge 'command' needs IDGATE_JUDGE_CMD or --judge-cmd")
    proc = _run("judge command", command, _join(system, user), timeout, shell=True)
    if proc.returncode != 0:
        raise _failed("judge command", proc, (proc.stderr or "").strip())
    _record()
    return proc.stdout or ""


_RUNNERS = {"claude-cli": _claude_cli, "codex-cli": _codex_cli, "gemini-cli": _gemini_cli,
            "anthropic-api": _anthropic_api, "openai-compatible": _openai_compatible}


def send(backend, system, user, model="", timeout=240, command=""):
    """One request to one backend. -> the raw answer text. Raises JudgeUnavailable."""
    backend = resolve(backend)
    if backend == "command":
        return _command(system, user, command, timeout)
    if backend in _RUNNERS:
        return _RUNNERS[backend](system, user, model or DEFAULT_MODELS[backend], timeout)
    if backend == "none":
        raise JudgeUnavailable("judge backend is 'none' (lint only)")
    raise JudgeUnavailable("unknown judge backend %r (use one of %s)" % (backend, ", ".join(BACKENDS)))


def call(backend, prompt, model="", timeout=240, command="", system=""):
    """send() plus JSON parsing, with one retry when the answer is not JSON."""
    last = None
    for _ in range(2):
        out = send(backend, system, prompt + JSON_SUFFIX, model, timeout, command)
        try:
            return parse_json(out)
        except ValueError as e:
            last = e
    raise JudgeUnavailable("judge did not return valid JSON: %s" % last)
