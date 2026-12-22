"""Core of id-voice-gate: lint, judge, check, gate.

Three layers per check:

1. lint:  regex rules from rules.json. A `block` finding fails the text. A `warn`
          finding is a hint passed to the judge.
2. judge: an LLM reads the texts against a style guide and returns, per text,
          {ok, natural, score 1-5, calques, issues, nits}. Many texts share one call
          (idgate.batch). The backend is pluggable (see idgate.judges). A Python hook or a
          `command` judge gets one text per call and may also return a rewrite.
3. extra: optional checkers you register yourself (Python functions or a shell
          command). Their `block` findings fail the text too.

PASS = no lint block, no extra block, no calque, judge.natural is true and judge.score >= 4.
A calque of an English idiom (the judge lists them in `calques`) fails the text whatever the score.

Fail-closed: a judge that is down, times out, is not logged in or returns
broken JSON means NOT passed (exit 2 on the CLI). Never publish on a judge outage.
Standard library only.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time

from . import batch as _batch
from . import cache as _cache
from . import judges as _judges

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
GUIDES_DIR = os.path.join(PKG_DIR, "guides")
DEFAULT_RULES = os.path.join(PKG_DIR, "rules.json")
KALKE_PATH = os.path.join(PKG_DIR, "kalke_idiom.json")

KINDS = ("post", "caption", "page", "heading", "message")
REGISTERS = ("casual", "formal")
PASS_SCORE = 4
# Bump when the meaning of the judge prompt changes, so old cache entries are not reused.
# 2 = the judge must list every calque of an English idiom (1.1.0).
JUDGE_PROMPT_VERSION = "2"
MODES = ("enforce", "shadow")

GUIDE_BY_REGISTER = {"casual": "jakarta-casual", "formal": "formal"}

# Python hook for tests or callers that bring their own judge. Signature:
#   fn(text, kind, context, lint_findings, guide_text) -> dict {natural, score, issues, rewrite}
# Raise = judge unavailable (fail-closed).
JUDGE_FN = None

# Extra checkers: fn(text, kind, context) -> list of findings
# {rule, severity: block|warn, why, fix, match}. Raise = ignored with a warn finding.
EXTRA_CHECKS = []


class Settings:
    """Runtime settings. Read from the environment once, overridable per call."""

    def __init__(self):
        self.data_dir = os.environ.get("IDGATE_DATA_DIR") or ".idgate"
        self.rules_path = os.environ.get("IDGATE_RULES") or DEFAULT_RULES
        self.guide = os.environ.get("IDGATE_GUIDE") or ""  # path or name; "" = by register
        self.backend = os.environ.get("IDGATE_JUDGE") or "auto"
        self.model = os.environ.get("IDGATE_MODEL") or ""
        self.timeout = int(os.environ.get("IDGATE_TIMEOUT") or 240)
        self.judge_cmd = os.environ.get("IDGATE_JUDGE_CMD") or ""
        self.extra_cmd = os.environ.get("IDGATE_EXTRA_CHECK") or ""


SETTINGS = Settings()


def register_checker(fn):
    """Add an extra checker. Returns fn, so it works as a decorator."""
    EXTRA_CHECKS.append(fn)
    return fn


# ───────────────────────────── mode ─────────────────────────────
# enforce (default): failures are held. shadow: the verdict is still computed and
# logged, but the ORIGINAL text always passes and is never rewritten. Use it during
# a judge outage instead of ripping the gate out. Order: env IDGATE_MODE, then the
# file <data_dir>/mode, then enforce.

def mode():
    m = (os.environ.get("IDGATE_MODE") or "").strip().lower()
    if not m:
        try:
            with open(os.path.join(SETTINGS.data_dir, "mode"), encoding="utf-8") as fh:
                m = fh.read().strip().lower()
        except OSError:
            m = ""
    return m if m in MODES else "enforce"


# ───────────────────────────── files ─────────────────────────────

def _ensure_data_dir():
    os.makedirs(SETTINGS.data_dir, exist_ok=True)
    gi = os.path.join(SETTINGS.data_dir, ".gitignore")
    if not os.path.exists(gi):
        try:
            with open(gi, "w", encoding="utf-8") as fh:
                fh.write("# id-voice-gate cache and logs hold draft text: never commit them\n*\n")
        except OSError:
            pass


def log_path():
    return os.path.join(SETTINGS.data_dir, "decisions.jsonl")


_RULES = {}


def _load_kalke():
    """The calque lexicon (kalke_idiom.json) as ordinary regex rules. IDGATE_KALKE=0 turns it
    off. A missing or broken file means no calque rules; the rest of the lint still runs."""
    if (os.environ.get("IDGATE_KALKE") or "").strip() == "0":
        return []
    try:
        with open(KALKE_PATH, encoding="utf-8") as fh:
            entries = json.load(fh).get("rules") or []
    except (OSError, ValueError):
        return []
    return [dict(e, type="regex") for e in entries if e.get("pattern")]


def load_rules(path=None):
    path = path or SETTINGS.rules_path
    kalke_on = (os.environ.get("IDGATE_KALKE") or "").strip() != "0"
    key = (os.path.getmtime(path),
           os.path.getmtime(KALKE_PATH) if kalke_on and os.path.exists(KALKE_PATH) else None, kalke_on)
    hit = _RULES.get(path)
    if hit and hit[0] == key:
        return hit[1]
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    have = {r["id"] for r in data["rules"]}
    data["rules"] = list(data["rules"]) + [r for r in _load_kalke() if r["id"] not in have]
    for r in data["rules"]:
        if r.get("type", "regex") == "regex":
            fl = re.IGNORECASE if "i" in (r.get("flags") or "") else 0
            r["_re"] = re.compile(r["pattern"], fl)
    _RULES[path] = (key, data)
    return data


def list_guides():
    return sorted(n[:-3] for n in os.listdir(GUIDES_DIR) if n.endswith(".md"))


def guide_path(register="casual", guide=None):
    """Resolve a guide: explicit path, a shipped guide name, or the default for the register."""
    g = guide or SETTINGS.guide
    if g:
        if os.path.exists(g):
            return g
        p = os.path.join(GUIDES_DIR, g if g.endswith(".md") else g + ".md")
        return p
    return os.path.join(GUIDES_DIR, GUIDE_BY_REGISTER.get(register, "jakarta-casual") + ".md")


def guide_text(register="casual", guide=None):
    try:
        with open(guide_path(register, guide), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def guide_version(text):
    if text is None:
        return "missing"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# ───────────────────────────── preprocessing ─────────────────────────────

_FRONTMATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)
_FENCE = re.compile(r"^```.*?^```\s*$", re.S | re.M)
_INLINE_CODE = re.compile(r"`[^`\n]+`")
_URL = re.compile(r"https?://\S+|www\.\S+")
_PRONOUN = re.compile(r"\b(gw|gue|gua|lo|lu|elo|elu)\b", re.I)
_CASUAL = re.compile(
    r"\b(gw|gue|gua|lo|lu|elo|elu|gak|nggak|enggak|udah|aja|banget|kayak|gimana|bikin|kalo|soalnya|"
    r"makanya|emang|cuma|biar|dong|sih|kok|deh|nih|tuh|yuk|ngasih|nentuin|kelar|pake|nyari|ngerti|"
    r"nanya|ngomong|ngecek|ngirim|nunggu|ngerjain|nyusun|nulis|nyoba|ngobrol|ngubah)\b", re.I)
# Bapak and Ibu count only with a capital: "ibu gw" is not a polite address.
_FORMAL = re.compile(r"\b((?i:anda|kami|mohon|apabila|tersebut|telah|merupakan|berkenan|silakan)|Bapak|Ibu)\b")
_HEADING_MD = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_HEADING_BOLD = re.compile(r"^\s*\*\*([^*]{1,120})\*\*\s*$")
_JSX_TAG = re.compile(r"</?\d+>")


def strip_frontmatter(text):
    """Without the front matter. Its lines stay, empty, so a line number is still the line in the file."""
    return _FRONTMATTER.sub(lambda m: "\n" * m.group(0).count("\n"), text or "", count=1)


def _lint_lines(text, kind):
    """-> list of (lineno, line, scope). Drops frontmatter, code, URLs and '>' quote lines."""
    body = strip_frontmatter(text)
    body = _FENCE.sub(lambda m: "\n" * m.group(0).count("\n"), body)
    out = []
    for i, raw in enumerate(body.split("\n"), 1):
        line = _JSX_TAG.sub("", _URL.sub(" ", _INLINE_CODE.sub(" ", raw))).rstrip()
        if not line.strip() or line.lstrip().startswith(">"):
            continue
        if kind == "heading":
            out.append((i, line.strip().strip("#*").strip(), "heading"))
            continue
        m = _HEADING_MD.match(line) or _HEADING_BOLD.match(line)
        if m:
            out.append((i, m.group(1).strip().strip("*").strip(), "heading"))
        else:
            out.append((i, line.strip(), "prose"))
    return out


def detect_register(text, context=None):
    """The register from the context, else by counting markers: more casual markers than
    formal ones is casual; more formal ones, or a tie, is formal."""
    reg = (context or {}).get("register")
    if reg in REGISTERS:
        return reg
    text = text or ""
    return "casual" if len(_CASUAL.findall(text)) > len(_FORMAL.findall(text)) else "formal"


_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_LO = re.compile(r"\b(lo|lu|elo)\b", re.I)


def _severity(rule, scope):
    sev = rule.get("severity", "warn")
    if isinstance(sev, dict):
        return sev.get(scope) or sev.get("any") or "warn"
    return sev


# ───────────────────────────── lint ─────────────────────────────

def lint(text, kind="post", context=None, rules_path=None):
    """Deterministic lint. -> list of findings {rule, severity, scope, line, match, why, fix}."""
    context = context or {}
    rules = load_rules(rules_path)["rules"]
    skip = set(context.get("skip_rules") or ())
    # gw/lo inside a mostly formal text is still a mix-up the casual-only rules must see.
    casual = detect_register(text, context) == "casual" or (
        context.get("register") not in REGISTERS and bool(_PRONOUN.search(text or "")))
    lines = _lint_lines(text, kind)
    findings = []
    for r in rules:
        if r["id"] in skip:
            continue
        if r.get("requires") == "casual" and not casual:
            continue
        scope = r.get("scope", "any")
        if r.get("type") == "metric":
            findings += _metric(r, [ln for ln in lines if scope in ("any", ln[2])])
            continue
        for lineno, line, lscope in lines:
            if scope != "any" and scope != lscope:
                continue
            m = r["_re"].search(line)
            if m:
                findings.append({
                    "rule": r["id"], "severity": _severity(r, lscope), "scope": lscope,
                    "line": lineno, "match": m.group(0).strip()[:80],
                    "why": r.get("why", ""), "fix": r.get("fix", ""),
                })
    return findings


def _metric(rule, lines):
    if rule["id"] != "lo_density":
        return []
    sents = []
    for _, line, _ in lines:
        sents += [s for s in _SENT_SPLIT.split(line) if len(s.split()) >= 2]
    out = []
    if not sents:
        return out
    per = [len(_LO.findall(s)) for s in sents]
    worst = max(per)
    if worst > int(rule.get("max_per_sentence", 2)):
        s = sents[per.index(worst)]
        out.append({"rule": rule["id"], "severity": _severity(rule, "prose"), "scope": "prose",
                    "line": None, "match": s[:80], "why": rule["why"], "fix": rule["fix"],
                    "detail": "%d x 'lo' in one sentence" % worst})
    share = sum(1 for n in per if n) / len(per)
    if len(sents) >= int(rule.get("min_sentences", 4)) and share > float(rule.get("max_share", 0.6)):
        out.append({"rule": rule["id"], "severity": _severity(rule, "prose"), "scope": "prose",
                    "line": None, "match": "", "why": rule["why"], "fix": rule["fix"],
                    "detail": "'lo' in %.0f%% of sentences" % (share * 100)})
    return out


def blocking(findings):
    return [f for f in findings if f["severity"] == "block"]


def run_extra_checks(text, kind, context):
    """Registered Python checkers plus the optional shell command (IDGATE_EXTRA_CHECK).
    The command gets JSON {text, kind, register} on stdin and prints a JSON list of findings."""
    out = []
    for fn in list(EXTRA_CHECKS):
        try:
            for f in fn(text, kind, context) or []:
                out.append(_norm_finding(f, getattr(fn, "__name__", "extra")))
        except Exception as e:  # noqa: BLE001
            out.append({"rule": "extra_error", "severity": "warn", "scope": "any", "line": None,
                        "match": "", "why": "%s: %s" % (type(e).__name__, str(e)[:200]), "fix": ""})
    cmd = context.get("extra_cmd") or SETTINGS.extra_cmd
    if cmd:
        payload = json.dumps({"text": text, "kind": kind, "register": context.get("register")},
                             ensure_ascii=False)
        try:
            p = subprocess.run(cmd, shell=True, input=payload, capture_output=True, text=True,
                               encoding="utf-8", timeout=SETTINGS.timeout)
            if p.returncode != 0:
                raise RuntimeError("exit %s: %s" % (p.returncode, (p.stderr or "").strip()[:200]))
            data = json.loads(p.stdout or "[]")
            for f in data if isinstance(data, list) else []:
                out.append(_norm_finding(f, "extra_cmd"))
        except Exception as e:  # noqa: BLE001
            out.append({"rule": "extra_error", "severity": "warn", "scope": "any", "line": None,
                        "match": "", "why": "extra check command: %s" % str(e)[:200], "fix": ""})
    return out


def _norm_finding(f, default_rule):
    f = dict(f or {})
    sev = f.get("severity") if f.get("severity") in ("block", "warn") else "warn"
    return {"rule": str(f.get("rule") or default_rule), "severity": sev, "scope": f.get("scope", "any"),
            "line": f.get("line"), "match": str(f.get("match", ""))[:80],
            "why": str(f.get("why", ""))[:300], "fix": str(f.get("fix", ""))[:300], "extra": True}


# ───────────────────────────── protected tokens ─────────────────────────────

_HASHTAG = re.compile(r"(?<![\w&])#\w+")
_MENTION = re.compile(r"(?<![\w.])@[\w.]+\w")
_PLACEHOLDER = re.compile(r"\{\{[^}]+\}\}|<\d+>|</\d+>|\{[a-z_]+\}")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")


def protected_tokens(text):
    t = text or ""
    return {
        "url": sorted(set(u.rstrip(".,)") for u in _URL.findall(t))),
        "hashtag": sorted(set(h.lower() for h in _HASHTAG.findall(t))),
        "mention": sorted(set(_MENTION.findall(t))),
        "placeholder": sorted(_PLACEHOLDER.findall(t)),
        "number": sorted(set(_NUMBER.findall(_URL.sub(" ", t)))),
        "emoji": sorted(set(_EMOJI.findall(t))),
    }


def _paragraphs(text):
    return len([p for p in re.split(r"\n\s*\n", (text or "").strip()) if p.strip()])


# Quotes from other people: the content must stay exactly as written.
_QUOTED = re.compile("\"([^\"\\n]{6,})\"|\u201c([^\u201d\\n]{6,})\u201d")
# Negations: the count must stay the same. A dropped "bukan" flips the meaning.
_NEGATION = re.compile(r"\b(tidak|tak|bukan|bukannya|gak|ga|nggak|ngga|enggak|engga|kagak|"
                       r"ndak|gk|tdk|belum|blm|jangan|jgn|no|not|never)\b", re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9'\-]*[A-Za-z0-9]|[A-Za-z]")
_SENT_START = re.compile(r"(?:^|[.!?:;]\s+|\n)\W*([A-Za-z][A-Za-z0-9'\-]*)")


def _clean_for_entities(text):
    t = _URL.sub(" ", text or "")
    t = _HASHTAG.sub(" ", t)
    t = _PLACEHOLDER.sub(" ", t)
    return _MENTION.sub(" ", t)


def entities(text):
    """Names, products and models: mixed-case or digit words (ChatGPT, GPT-5, iPhone),
    all-caps abbreviations (AI, PM, WA), and Capitalised words that do NOT start a
    sentence. -> lowercase set. Sentence starts are skipped: that capital is grammar."""
    t = _clean_for_entities(text)
    starts = {m.start(1) for m in _SENT_START.finditer(t)}
    out = set()
    for m in _WORD.finditer(t):
        w = m.group(0).strip("'-")
        if len(w) < 2:
            continue
        mixed = any(c.isupper() for c in w[1:]) or any(c.isdigit() for c in w)
        caps = w.isupper()
        if mixed or caps or (w[0].isupper() and m.start() not in starts):
            out.add(w.lower())
    return out


def _words_lower(text):
    return {w.lower().strip("'-") for w in _WORD.findall(_clean_for_entities(text))}


def calque_negation_delta(calques, rewrite):
    """Negation words a rewrite may add or drop because a calque fix itself says so
    ("cut through the noise" -> "biar gak tenggelam"). Counted only for fixes that are really
    in the rewrite, once per quote. -> int, can be negative."""
    d, seen = 0, set()
    for c in calques or ():
        fx, q = (c.get("fix") or "").strip(), c.get("quote") or ""
        if q in seen or not fx or fx.lower() not in (rewrite or "").lower():
            continue
        seen.add(q)
        d += len(_NEGATION.findall(fx)) - len(_NEGATION.findall(q))
    return d


def rewrite_problems(original, rewrite, neg_allow=0):
    """What a rewrite broke: tokens lost or added, paragraph count, edited quotes,
    names lost or added, negation count. [] = safe to use.
    neg_allow = negation change that a calque fix allows (see calque_negation_delta);
    any other change is rejected."""
    if not rewrite or not rewrite.strip():
        return ["empty rewrite"]
    a, b = protected_tokens(original), protected_tokens(rewrite)
    probs = []
    for k in a:
        if a[k] != b[k]:
            lost = [x for x in a[k] if x not in b[k]]
            added = [x for x in b[k] if x not in a[k]]
            probs.append("%s changed (lost %s, added %s)" % (k, lost[:5], added[:5]))
    if _paragraphs(original) != _paragraphs(rewrite):
        probs.append("paragraph count changed (%d -> %d)" % (_paragraphs(original), _paragraphs(rewrite)))
    rw_flat = " ".join(rewrite.split())
    edited = [q for m in _QUOTED.finditer(original) for q in m.groups() if q
              and " ".join(q.split()) not in rw_flat]
    if edited:
        probs.append("quote edited: %s" % [q[:40] for q in edited[:3]])
    ea, eb = entities(original), entities(rewrite)
    wa, wb = _words_lower(original), _words_lower(rewrite)
    lost = sorted(e for e in ea if e not in wb)
    added = sorted(e for e in eb if e not in wa)
    if lost or added:
        probs.append("names or products changed (lost %s, added %s)" % (lost[:5], added[:5]))
    na, nb = len(_NEGATION.findall(original)), len(_NEGATION.findall(rewrite))
    if nb - na != neg_allow:
        probs.append("negation count changed (%d -> %d): the meaning may reverse" % (na, nb))
    return probs


# ───────────────────────────── anything to judge? ─────────────────────────────

_ENGLISH = frozenset("the a an of to is are and or for with your you our we this that in on at be it from "
                     "by not can will how what why get all more".split())
_INDONESIAN = frozenset("yang dan di ke dari untuk buat ada akan bisa tidak bukan ini itu dengan pada juga "
                        "sudah belum lagi jadi mau kita saya aku kamu dia mereka apa siapa kapan cara "
                        "atau tapi karena kalau sama sampai saat baru semua lebih paling tiap setiap hari "
                        "bagi oleh dalam harus boleh coba lihat cek pakai kirim buka tutup simpan hapus "
                        "masuk keluar daftar mulai selesai gratis bayar beli".split())


def has_indonesian_prose(text):
    """False for a string with nothing to judge: under two words, only acronyms, or English.
    When in doubt: True."""
    body = _FENCE.sub(" ", strip_frontmatter(text))
    words = _WORD.findall(_clean_for_entities(_INLINE_CODE.sub(" ", body)))
    if len(words) < 2 or all(w.isupper() for w in words):
        return False
    low = [w.lower() for w in words]
    if any(w in _INDONESIAN or w.endswith("nya") or _CASUAL.fullmatch(w) or _FORMAL.fullmatch(w.title())
           for w in low):
        return True
    return not any(w in _ENGLISH for w in low)


# ───────────────────────────── judge ─────────────────────────────

KIND_LABEL = {
    "post": "a social media post (LinkedIn, Threads, Instagram), line-per-phrase layout",
    "caption": "a short social media caption",
    "page": "website page copy (markdown). '## ' marks a heading",
    "heading": "a heading or button label",
    "message": "a chat message (WhatsApp, DM)",
}


CALQUE_BLOCK = """Idiom calque check (do this first, phrase by phrase, before scoring):
A calque here is an English idiom, metaphor or fixed collocation translated word for word into Indonesian: the Indonesian words exist, but a Jakarta native would never put them together to mean that. Test every phrase: translate it back to English word for word. If you land on an English idiom (double down, my bet is, the stakes are high, that's a signal, cut through the noise, unpack, lean into, show up for, it pays off, at the end of the day, this is where X comes in, hit a wall, the real question is, ...) AND a native speaker would say the same intent with different words, it is a calque. The guide section "Kalke idiom Inggris" lists common ones; the list is not complete, so apply the test to every phrase, including metaphors you have not seen before.
NOT calques: English words kept in English the way Jakarta office people code-mix ("gw skip dulu", "make sense sih", "worth it gak?", "deadline", "double down", "new bet"); a quote written in English words is never a calque, only Indonesian words translated from English can be; native Indonesian idioms that happen to match an English one ("taruhan nyawa", "dipertaruhkan", "sinyal HP" meaning phone reception, "pada akhirnya" as plain narration of what finally happened); expressions that came from English long ago and are now common in Indonesian media or daily talk ("bagian dari masalah", "mencuri perhatian", "memberi sinyal", "jatuh cinta sama"). Flag only when a typical Jakarta reader would stumble or need to translate back to English to get the meaning. When in doubt, do not flag.
For each calque give: "quote" = the shortest exact substring of the text that must change; "english_idiom" = the English source idiom; "intent" = what the writer means, in short Indonesian; "fix" = the words a native would use for that intent, written as a drop-in replacement for "quote" so the sentence keeps its clauses, order and punch and stays grammatical. Before you answer, read the whole sentence with your fix in place: it must be grammatical and mean the same thing, with no new nuance. Do not translate the idiom again with a synonym (menggandakan -> melipatgandakan is still a calque). Keep the register (gw/lo stays casual, Anda/kami stays formal).
Any calque means natural = false. List calques only in "calques", never also in "issues". Your rewrite must apply every calque fix."""


def build_judge_prompt(text, kind, context, findings, guide, feedback=None):
    context = context or {}
    lint_lines = []
    for f in findings:
        lint_lines.append("- [%s] %s: \"%s\" (%s) Fix: %s" % (
            f["severity"].upper(), f["rule"], f.get("match") or f.get("detail", ""),
            f.get("why", ""), f.get("fix", "")))
    lint_block = "\n".join(lint_lines) or "(none)"
    register = detect_register(text, context)
    reg_label = "casual Jakarta gw/lo" if register == "casual" else "formal Indonesian (Anda/kami)"
    extra = ""
    if context.get("audience"):
        extra += "Audience: %s\n" % context["audience"]
    if context.get("author"):
        extra += "Written in the voice of: %s\n" % context["author"]
    if feedback:
        extra += ("Your previous rewrite was rejected because: %s. This time keep those items "
                  "exactly as in the original.\n" % "; ".join(feedback))
    tester = ("A friendly Jakarta office colleague reading it out loud" if register == "casual"
              else "A polite native Indonesian professional reading it out loud")
    return f"""You are a strict native Indonesian editor from Jakarta. You check Indonesian text that an AI wrote, before it is published.

Question: does this text read like a native speaker wrote it, or like it was thought in English and translated? Readers complain that AI copy sounds "aneh", like a translation. Be strict. {tester} is the test.

Style guide (single source of truth, follow it exactly):
<guide>
{guide}
</guide>

Text type: {KIND_LABEL.get(kind, kind)}
Register: {reg_label}
{extra}
Deterministic lint findings. BLOCK items must be gone from your rewrite. WARN items are hints only; ignore them when the line is natural:
{lint_block}

Text to judge:
<text>
{text}
</text>

{CALQUE_BLOCK}

Scoring (score everything else; calques are handled by the calque list above):
5 = native, nothing to change.
4 = native, only tiny nits.
3 = noticeably translated or stiff in places.
2 = mostly translated.
1 = machine translation.
natural = true only when a native speaker would say every sentence as it is.

Rewrite rules (the rewrite is used automatically, so follow them exactly):
- Change wording only. Keep every fact, number, date, price, name, product name, URL, hashtag, @mention, emoji and placeholder ({{{{x}}}}, {{expr_a}}, <0>...</0>) exactly as written.
- Fix a calque by replacing only the calqued phrase with its fix; keep the rest of that sentence as it is.
- Change only what you listed in "calques" and "issues". Every sentence you did not flag stays exactly as written, word for word.
- Keep every negation (bukan, tidak, gak, belum, jangan): same meaning, same number of negation words. The only exception is a calque fix that itself contains a negation.
- Keep the same paragraphs (blank lines in the same places) and the same layout: one phrase per line stays one phrase per line, headings stay headings.
- No new claims, no new facts, no new sentences that add meaning.
- No em-dash, no en-dash, no " -- ".
- Keep the register: gw/lo stays gw/lo; a formal Anda/kami text stays formal.
- Do not rewrite quoted material from other people (testimonials, text inside quotation marks).
- If nothing needs to change, return the text unchanged.

Every "fix" (calques and issues) must be a drop-in replacement for its "quote": the text is first repaired by swapping each quote for its fix and nothing else, so each fix must read grammatically in place. Quote the shortest span that must change.

Return ONLY one JSON object, no code fence, no other text:
{{"natural": true|false, "score": 1-5, "calques": [{{"quote": "exact substring of the text", "english_idiom": "source idiom", "intent": "maksud", "fix": "drop-in replacement"}}], "issues": [{{"quote": "exact substring of the text", "why": "short reason in Indonesian", "fix": "drop-in replacement"}}], "rewrite": "full corrected text"}}"""


def normalize_verdict(v):
    """Validate the judge's answer. Raises JudgeUnavailable when the shape is broken (fail-closed)."""
    if not isinstance(v, dict):
        raise _judges.JudgeUnavailable("judge answer is not a JSON object")
    nat = v.get("natural")
    if isinstance(nat, str):
        nat = nat.strip().lower() == "true"
    if not isinstance(nat, bool):
        raise _judges.JudgeUnavailable("judge gave no boolean 'natural'")
    try:
        score = int(round(float(v.get("score"))))
    except (TypeError, ValueError):
        raise _judges.JudgeUnavailable("judge gave no numeric 'score'")
    score = max(1, min(5, score))
    issues = []
    for it in v.get("issues") or []:
        if isinstance(it, dict):
            issues.append({k: str(it.get(k, ""))[:400] for k in ("quote", "why", "fix")})
    # `calques` is new in 1.1.0. A judge that does not know it (an older command judge, a
    # fake in a test) simply has none: natural and score still decide.
    calques = []
    for it in v.get("calques") or []:
        if isinstance(it, dict) and str(it.get("quote", "")).strip():
            idiom = it.get("english_idiom", it.get("english", ""))
            calques.append({"quote": str(it.get("quote", ""))[:300], "english_idiom": str(idiom)[:300],
                            "intent": str(it.get("intent", ""))[:300], "fix": str(it.get("fix", ""))[:300]})
    rw = v.get("rewrite")
    return {"natural": nat, "score": score, "issues": issues, "calques": calques,
            "rewrite": rw if isinstance(rw, str) else None}


def apply_fixes(text, items):
    """Surgical patch: replace each flagged phrase (`quote`) with its `fix` and touch nothing
    else. Works for calques and for judge issues, which have the same quote + fix shape.
    -> the patched text, or None when a quote is not found exactly or a fix is empty (the
    caller then falls back to the judge's full rewrite). A fix equal to its quote is skipped.
    Longer quotes go first so overlapping ones do not break. A capital at the start of the
    quote is carried over to the fix."""
    items = [c for c in items or () if (c.get("fix") or "").strip() != (c.get("quote") or "")]
    if not items:
        return None
    out = text
    for c in sorted(items, key=lambda c: -len(c.get("quote") or "")):
        q, fx = c.get("quote") or "", (c.get("fix") or "").strip()
        if not q or not fx or q not in text:
            return None
        if q not in out:
            continue  # already swallowed by a longer quote
        if q[0].isupper() and fx[0].islower():
            fx = fx[0].upper() + fx[1:]
        out = out.replace(q, fx)
    return out if out != text else None


def _backend(context):
    return (context or {}).get("judge") or SETTINGS.backend


def _single(context, judge_fn=None):
    """True for a judge that takes one text per call with the old prompt and answer: a Python
    hook, or a `command` judge unless IDGATE_JUDGE_CMD_FORMAT=batch."""
    if judge_fn or JUDGE_FN:
        return True
    return _backend(context) == "command" and \
        (os.environ.get("IDGATE_JUDGE_CMD_FORMAT") or "").strip().lower() != "batch"


def _unavailable(backend, error):
    return {"status": "unavailable", "backend": backend, "error": str(error)[:400]}


def _no_guide(backend, register, context):
    return _unavailable(backend, "style guide not found: %s" % guide_path(register, context.get("guide")))


def run_judge(text, kind, context, findings, judge_fn=None, use_cache=True, feedback=None):
    """One text to a single-format judge. -> verdict dict + {status, cached, model, backend}.
    status ok | unavailable. Never raises."""
    context = context or {}
    register = detect_register(text, context)
    guide = guide_text(register, context.get("guide"))
    fn = judge_fn or JUDGE_FN
    backend = "custom" if fn is not None else _backend(context)
    if guide is None:
        return _no_guide(backend, register, context)
    model = "" if fn is not None else _judges.model_for(backend, context.get("model") or SETTINGS.model)
    command = context.get("judge_cmd") or SETTINGS.judge_cmd
    key = _batch.cache_key(text, kind, guide_version(guide), register, JUDGE_PROMPT_VERSION, backend, model,
                           command, context.get("audience"), context.get("author"))
    cacheable = use_cache and fn is None
    if cacheable and not feedback:
        hit = _cache.get(SETTINGS.data_dir, key)
        if hit:
            hit.update(status="ok", cached=True)
            return hit
    t0 = time.time()
    try:
        ctx = dict(context, rewrite_feedback=feedback) if feedback else context
        if fn is not None:
            raw = fn(text, kind, ctx, findings, guide)
        else:
            prompt = build_judge_prompt(text, kind, context, findings, guide, feedback)
            raw = _judges.call(backend, prompt, model=model, timeout=SETTINGS.timeout, command=command)
        v = normalize_verdict(raw)
    except _judges.JudgeUnavailable as e:
        return _unavailable(backend, e)
    except Exception as e:  # noqa: BLE001  (a broken fake judge = same thing, fail-closed)
        return _unavailable(backend, "%s: %s" % (type(e).__name__, str(e)[:300]))
    v["ok"] = v["natural"] and v["score"] >= PASS_SCORE and not v["calques"]
    v["nits"] = []
    v["backend"] = backend
    v["model"] = model or backend
    v["latency_s"] = round(time.time() - t0, 2)
    if cacheable:
        _ensure_data_dir()
        _cache.put(SETTINGS.data_dir, key, v)
    v.update(status="ok", cached=False)
    return v


def _judge_batch(jobs, use_cache, workers):
    """Judge many prepared texts with a batch-format judge. Sets job["jv"] on each."""
    groups = {}
    for job in jobs:
        ctx = job["context"]
        backend = _backend(ctx)
        try:
            backend = _judges.resolve(backend)
        except _judges.JudgeUnavailable as e:
            job["jv"] = _unavailable(backend, e)
            continue
        guide = guide_text(job["register"], ctx.get("guide"))
        if guide is None:
            job["jv"] = _no_guide(backend, job["register"], ctx)
            continue
        command = (ctx.get("judge_cmd") or SETTINGS.judge_cmd) if backend == "command" else ""
        item = {"text": job["text"], "kind": job["kind"], "register": job["register"], "guide": guide,
                "backend": backend, "model": _judges.model_for(backend, ctx.get("model") or SETTINGS.model),
                "audience": ctx.get("audience"), "author": ctx.get("author")}
        groups.setdefault(command, []).append((job, item))
    for command, pairs in groups.items():
        try:
            _ensure_data_dir()
            out = _batch.judge_many([i for _, i in pairs], SETTINGS.data_dir, use_cache=use_cache,
                                    workers=workers, timeout=SETTINGS.timeout, command=command)
        except Exception as e:  # noqa: BLE001  fail closed
            out = [_unavailable(i["backend"], "%s: %s" % (type(e).__name__, str(e)[:300])) for _, i in pairs]
        for (job, _), jv in zip(pairs, out):
            job["jv"] = jv


# ───────────────────────────── check / gate ─────────────────────────────

_LOG_LOCK = threading.Lock()


def _log(row):
    if os.environ.get("IDGATE_NO_LOG"):
        return
    try:
        _ensure_data_dir()
        with _LOG_LOCK, open(log_path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as e:
        sys.stderr.write("[idgate] could not write log: %s\n" % e)


def check(text, kind="post", context=None, judge=True, judge_fn=None, use_cache=True,
          log=True, full=False, _feedback=None, _meta=None):
    """One check. -> {pass, reason, lint, blocking, judge, ...}. Never raises.

    judge=False (or backend 'none') = lint only. That result is an audit, not
    permission to publish (pass_kind='lint'). full=True judges a text even when lint blocks it.
    """
    return check_many([{"text": text, "kind": kind, "context": context}], judge=judge, judge_fn=judge_fn,
                      use_cache=use_cache, log=log, full=full, _feedback=_feedback, _meta=_meta)[0]


def check_many(items, judge=True, judge_fn=None, use_cache=True, log=True, workers=4, full=False,
               _feedback=None, _meta=None):
    """Check many texts in few judge calls. items: [{"text", "kind", "context"}] (kind and
    context optional). -> one result per item, in order, same shape as check(). Never raises."""
    jobs = []
    for it in items:
        context = dict(it.get("context") or {})
        kind = it.get("kind") if it.get("kind") in KINDS else "post"
        text = it.get("text") if isinstance(it.get("text"), str) else ""
        findings = lint(text, kind, context) + run_extra_checks(text, kind, context)
        job = {"text": text, "kind": kind, "context": context, "findings": findings,
               "blocks": blocking(findings), "register": detect_register(text, context), "jv": None}
        if not judge or (not (judge_fn or JUDGE_FN) and _backend(context) == "none"):
            job["jv"] = {"status": "skipped", "backend": "none"}
        elif job["blocks"] and not full:
            job["jv"] = {"status": "skipped", "why": "lint block"}
        elif not has_indonesian_prose(text):
            job["jv"] = {"status": "skipped", "why": "nothing to judge"}
        jobs.append(job)

    todo = [j for j in jobs if j["jv"] is None]
    single = [j for j in todo if _single(j["context"], judge_fn)]
    many = [j for j in todo if not _single(j["context"], judge_fn)]

    def one(j):
        j["jv"] = run_judge(j["text"], j["kind"], j["context"], j["findings"], judge_fn, use_cache, _feedback)
    if len(single) > 1 and workers > 1 and not (judge_fn or JUDGE_FN):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(one, single))
    else:
        for j in single:
            one(j)
    if many:
        _judge_batch(many, use_cache, workers)
    return [_result(j, log, _meta) for j in jobs]


def _result(job, log, meta):
    text, kind, context, jv = job["text"], job["kind"], job["context"], job["jv"]
    findings, blocks, register = job["findings"], job["blocks"], job["register"]
    why = jv.get("why")  # set only when the judge was skipped on purpose
    judged = jv.get("status") != "skipped"

    if not text.strip():
        passed, reason = False, "empty text"
    elif blocks:
        passed, reason = False, "lint block: " + ", ".join(sorted({f["rule"] for f in blocks}))
    elif why == "nothing to judge":
        passed, reason = True, "skipped: nothing to judge"
    elif not judged:
        passed, reason = True, "lint clean (lint only, no judge: not a pass to publish)"
    elif jv.get("status") != "ok":
        passed, reason = False, "judge_unavailable: " + str(jv.get("error", ""))[:200]
    elif jv.get("calques"):
        # One calque of an English idiom fails the text, whatever the score.
        passed, reason = False, "judge: calque of English idiom (%s)" % ", ".join(
            sorted({c.get("english_idiom") or c.get("quote") for c in jv["calques"]}))[:200]
    elif not jv.get("natural") or jv.get("score", 0) < PASS_SCORE:
        passed, reason = False, "judge: natural=%s score=%s" % (jv.get("natural"), jv.get("score"))
    else:
        passed, reason = True, "natural"
    if blocks and jv.get("status") == "ok":
        reason += " (judge: natural=%s score=%s)" % (jv.get("natural"), jv.get("score"))
    gate_mode = mode()
    verdict = {"pass": passed, "reason": reason}
    if gate_mode == "shadow" and not passed and text.strip():
        passed, reason = True, "shadow (real verdict: %s)" % reason

    res = {
        "pass": passed, "reason": reason, "kind": kind, "mode": gate_mode,
        "verdict": verdict, "register": register,
        "judge_available": (jv.get("status") == "ok") if judged else None,
        "pass_kind": "full" if judged or why == "nothing to judge" else "lint",
        "lint": findings, "blocking": [f["rule"] for f in blocks],
        "judge": jv,
        "guide": os.path.basename(guide_path(register, context.get("guide"))),
        "guide_version": guide_version(guide_text(register, context.get("guide"))),
        "text_sha": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
    }
    if log:
        row = {"ts": round(time.time(), 3), "event": "check", "source": context.get("source"),
               "item_id": context.get("item_id"), "kind": kind, "chars": len(text),
               "text_sha": res["text_sha"], "guide_version": res["guide_version"],
               "passed": passed, "reason": reason, "pass_kind": res["pass_kind"],
               "mode": gate_mode, "verdict_pass": verdict["pass"],
               "lint_block": res["blocking"],
               "lint_warn": sorted({f["rule"] for f in findings if f["severity"] == "warn"}),
               "judge_calques": [c.get("english_idiom") or c.get("quote") for c in jv.get("calques") or []],
               "judge": {k: jv.get(k) for k in ("status", "natural", "score", "cached", "backend",
                                                "model", "latency_s", "error", "why") if k in jv}}
        if meta:
            row.update(meta)
        _log(row)
    return res


def gate(text, kind="post", context=None, rewrite=True, max_rounds=2, judge_fn=None,
         use_cache=True, log=True, full=False):
    """Check; on failure repair the text, check again, at most max_rounds times.

    -> {final_text, passed, rounds, report}. passed False = HOLD the item. final_text is
    then only the last candidate, never permission to publish.
    """
    context = dict(context or {})
    gid = hashlib.sha256(("%s%s" % (time.time(), text)).encode("utf-8")).hexdigest()[:12]
    single = _single(context, judge_fn)
    history = []

    def run(candidate, rounds, meta=None, **kw):
        r = check(candidate, kind, context, judge_fn=judge_fn, log=log, full=full or single,
                  _meta=dict({"gate_id": gid, "round": rounds}, **(meta or {})), **kw)
        history.append(_slim(r, candidate))
        return r

    res = run(text, 0, use_cache=use_cache)
    current, rounds, down = text, 0, False
    if rewrite and mode() != "shadow":
        repair = _repair_single if single else _repair_batch
        current, res, rounds, down = repair(text, res, history, run, max_rounds, use_cache, context)

    passed = bool(res["pass"])
    report = {
        "gate_id": gid, "kind": kind, "reason": res["reason"],
        "judge_available": False if down and not passed else res.get("judge_available"),
        "pass_kind": res.get("pass_kind"),
        "changed": current != text, "original_text": text,
        "history": history, "guide": res["guide"], "guide_version": res["guide_version"],
        "mode": res.get("mode"), "verdict": res.get("verdict"),
    }
    if log:
        _log({"ts": round(time.time(), 3), "event": "gate_final", "gate_id": gid,
              "source": context.get("source"), "item_id": context.get("item_id"),
              "kind": kind, "passed": passed, "rounds": rounds, "reason": res["reason"],
              "changed": current != text, "final_sha": res["text_sha"]})
    return {"final_text": current, "passed": passed, "rounds": rounds, "report": report}


def _neg_allow(history, candidate):
    """A calque fix may add or drop negation words exactly as its own text does, no more."""
    return calque_negation_delta(
        [c for h in history for c in ((h.get("judge") or {}).get("calques") or ())], candidate)


def _repair_single(text, res, history, run, max_rounds, use_cache, context):
    """A judge that sends a rewrite with its verdict. -> (text, result, rounds, judge_down)."""
    current, rounds = text, 0
    while not res["pass"] and rounds < max_rounds:
        jv = res["judge"]
        if jv.get("status") != "ok":
            break  # judge down or nothing judged: no rewrite, fail-closed
        cand = jv.get("rewrite")
        patch, patch_mode = _surgical_candidate(res, current, allow_issues=(rounds == 0))
        if patch:
            # Replace only the flagged phrases; every other sentence stays as written.
            # The judge's full rewrite is the fallback: score <= 2, a quote not found, round 2.
            cand = patch
            history[-1]["fix_mode"] = patch_mode
        if not cand or cand.strip() == current.strip():
            history[-1]["note"] = "judge returned no different rewrite"
            break
        rounds += 1
        probs = rewrite_problems(text, cand, neg_allow=_neg_allow(history, cand))
        if probs:
            # The rewrite broke a fact or token: drop it, ask the judge again with the reason.
            history[-1]["rewrite_rejected"] = probs
            res = run(current, rounds, use_cache=False, _feedback=probs, meta={"retry_after_reject": True})
            continue
        current = cand
        res = run(current, rounds, use_cache=use_cache)
    return current, res, rounds, False


def _repair_batch(text, res, history, run, max_rounds, use_cache, context):
    """A batch judge sends quotes and fixes only. Put each fix in place of its quote; ask for
    a full rewrite of this one text when that is not possible or was not enough.
    -> (text, result, rounds, judge_down)."""
    current, rounds, patched, feedback = text, 0, False, None
    while not res["pass"] and rounds < max_rounds:
        jv = res["judge"]
        if jv.get("status") != "ok" and jv.get("why") != "lint block":
            break  # judge down: fail-closed
        calques, issues = jv.get("calques") or [], jv.get("issues") or []
        cand = None
        if not patched and not feedback:
            cand = apply_fixes(current, calques + issues)
            if cand and (blocking(lint(cand, res["kind"], context)) or
                         rewrite_problems(text, cand, neg_allow=_neg_allow(history, cand))):
                cand = None
        if cand:
            history[-1]["fix_mode"] = "patch" if issues else "patch_calque"
            patched = True
        else:
            patched = False
            try:
                cand = _full_rewrite(current, res, context, feedback)
            except _judges.JudgeUnavailable as e:
                history[-1]["note"] = "rewrite failed: %s" % str(e)[:300]
                return current, res, rounds, True
            if not cand or cand.strip() == current.strip():
                history[-1]["note"] = "judge returned no different rewrite"
                break
        rounds += 1
        probs = rewrite_problems(text, cand, neg_allow=_neg_allow(history, cand))
        if probs:
            history[-1]["rewrite_rejected"] = probs
            feedback = probs
            continue
        current, feedback = cand, None
        res = run(current, rounds, use_cache=use_cache)
    return current, res, rounds, False


def _full_rewrite(current, res, context, feedback):
    """Ask for a rewrite of one text, with the one-text prompt. The judge's flags go in as
    findings that must be gone."""
    kind, register, jv = res["kind"], res["register"], res["judge"]
    findings = list(res["lint"]) + [
        {"severity": "block", "rule": "judge", "match": f.get("quote", ""),
         "why": f.get("why") or f.get("english_idiom", ""), "fix": f.get("fix", "")}
        for f in (jv.get("calques") or []) + (jv.get("issues") or [])]
    guide = guide_text(register, context.get("guide"))
    if guide is None:
        raise _judges.JudgeUnavailable("style guide not found: %s" % guide_path(register, context.get("guide")))
    backend = _judges.resolve(_backend(context))
    prompt = build_judge_prompt(current, kind, dict(context, register=register), findings, guide, feedback)
    raw = _judges.call(backend, prompt, model=_judges.model_for(backend, context.get("model") or SETTINGS.model),
                       timeout=SETTINGS.timeout, command=context.get("judge_cmd") or SETTINGS.judge_cmd)
    rw = raw.get("rewrite") if isinstance(raw, dict) else None
    return rw if isinstance(rw, str) else None


SURGICAL_MIN_SCORE = 3  # score 1-2 = mostly translated: patching phrases is not enough


def _calque_only_failure(res):
    """True when the check failed only because of calques: apart from them the score is high
    enough and any lint block is a kalke_* rule."""
    j = res.get("judge") or {}
    if j.get("status") != "ok" or not j.get("calques") or j.get("score", 0) < PASS_SCORE:
        return False
    return all(str(b).startswith("kalke_") for b in res.get("blocking") or ())


def _surgical_candidate(res, current, allow_issues=True):
    """-> (patched text, mode) or (None, None).
    patch_calque: failed only because of calques, allowed in every round.
    patch: calques plus the judge's issues, first round only, score >= 3, lint blocks (if
    any) only kalke_* rules."""
    j = res.get("judge") or {}
    if j.get("status") != "ok":
        return None, None
    if _calque_only_failure(res):
        t = apply_fixes(current, j.get("calques"))
        return (t, "patch_calque") if t else (None, None)
    if not allow_issues or j.get("score", 0) < SURGICAL_MIN_SCORE:
        return None, None
    if any(not str(b).startswith("kalke_") for b in res.get("blocking") or ()):
        return None, None
    t = apply_fixes(current, list(j.get("calques") or []) + list(j.get("issues") or []))
    return (t, "patch") if t else (None, None)


def _slim(res, text):
    j = res.get("judge") or {}
    return {"pass": res["pass"], "reason": res["reason"], "blocking": res["blocking"],
            "warn": sorted({f["rule"] for f in res["lint"] if f["severity"] == "warn"}),
            "judge": {k: j.get(k) for k in ("status", "why", "natural", "score", "calques", "issues", "nits",
                                            "error", "cached")
                      if k in j},
            "text": text}
