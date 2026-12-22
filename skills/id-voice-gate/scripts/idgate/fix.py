# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`idgate fix`: put the judge's drop-in fixes into a file and change nothing else.

Never changed: frontmatter, code blocks, inline code, quotes, HTML tags, link targets, URLs
and placeholders. The file keeps its line endings, its BOM and every byte outside a fix.
"""
import os
import re
import shutil
import tempfile

from . import core

BOM = b"\xef\xbb\xbf"
NOT_PROSE = (".json", ".yaml", ".yml", ".toml", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".py", ".xml",
             ".arb", ".po", ".strings", ".xcstrings", ".properties", ".csv")

# Whole blocks: a fix may never overlap one.
_BLOCKS = [re.compile(p, f) for p, f in (
    (r"\A---[ \t]*\r?\n.*?^---[ \t]*\r?$", re.S | re.M),
    (r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[`~]*[ \t]*\r?$|\Z)", re.S | re.M),
    (r"^[ \t]{0,3}>[^\n]*", re.M),
    (r"(?:\A|(?<=\n\n)|(?<=\n\r\n))(?:(?: {4}|\t)[^\n]*(?:\n|\Z))+", 0),
    (r"<(pre|code|blockquote|script|style|q)\b[^>]*>.*?</\1\s*>", re.S | re.I),
    (r"<!--.*?-->", re.S),
)]
# Short spans: a fix may hold one only when it carries it over unchanged.
_SPANS = [re.compile(p) for p in (
    r"(`+)(?:(?!\1).)+?\1",                                  # inline code
    r'"[^"\n]*"', "\u201c[^\u201d\n]*\u201d", "\u00ab[^\u00bb\n]*\u00bb",  # quotes
    r"(?<![\w])'[^'\n]+'(?![\w])", "\u2018[^\u2019\n]*\u2019",
    r"\]\([^)\n]*\)", r"(?m)^[ \t]*\[[^\]\n]+\]:[^\n]*",    # link targets
    r"https?://[^\s)>\]\"']+|www\.[^\s)>\]\"']+",
    r"[\w.+-]+@[\w-]+\.[\w.-]+",
    r"</?[A-Za-z0-9][^>\n]*>",                               # tags, <0>
    r"\{\{[^}\n]*\}\}|\$\{[^}\n]*\}|\{[^{}\s]*\}",           # placeholders
    r"%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?[sdif@]|%\([^)\n]+\)[sdif]|\[\[[^\]\n]*\]\]",
)]


def protected(text):
    """-> (blocks, spans): lists of (start, end) in `text` that stay as they are."""
    return ([m.span() for p in _BLOCKS for m in p.finditer(text)],
            [m.span() for p in _SPANS for m in p.finditer(text)])


def prose(text):
    """What the judge reads: no frontmatter, code blocks or quoted lines."""
    text = text.replace("\r\n", "\n")
    for p in _BLOCKS:
        text = p.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pattern(quote):
    """The quote as a regex: any line ending, and never a match inside a word."""
    body = r"\r?\n".join(re.escape(part) for part in quote.split("\n"))
    head = r"(?<!\w)" if quote[:1].isalnum() else ""
    tail = r"(?!\w)" if quote[-1:].isalnum() else ""
    return head + body + tail


def _allowed(start, end, fix, text, blocks, spans):
    if any(start < b and a < end for a, b in blocks):
        return False
    for a, b in spans:
        if start < b and a < end:
            kept = text[a:b]
            if not (start <= a and b <= end) or fix.count(kept) < text[start:end].count(kept):
                return False
    return True


def plan(text, found):
    """found: [{quote, fix}] from the judge. -> (edits, left): edits are (start, end, new text)
    sorted by position, left are the findings that could not be put in."""
    blocks, spans = protected(text)
    newline = "\r\n" if "\r\n" in text else "\n"
    edits, left = [], []
    for f in sorted(found, key=lambda f: -len(f.get("quote") or "")):
        quote = (f.get("quote") or "").replace("\r\n", "\n")
        fix = (f.get("fix") or "").replace("\r\n", "\n").strip()
        if not quote.strip() or not fix or fix == quote:
            left.append(f)
            continue
        before, after = core.protected_tokens(quote), core.protected_tokens(fix)
        if any(before[k] != after[k] for k in ("url", "number", "mention", "hashtag", "placeholder")):
            left.append(f)
            continue
        hit = False
        for m in re.finditer(_pattern(quote), text):
            start, end = m.span()
            new = fix.replace("\n", newline)
            if quote[0].isupper() and new[0].islower():
                new = new[0].upper() + new[1:]
            if any(start < b and a < end for a, b, _ in edits):
                hit = True  # a longer fix already covers it
            elif _allowed(start, end, new, text, blocks, spans):
                edits.append((start, end, new))
                hit = True
        if not hit:
            left.append(f)
    return sorted(edits), left


def apply(text, edits):
    out, at = [], 0
    for start, end, new in edits:
        out += [text[at:start], new]
        at = end
    return "".join(out + [text[at:]])


def diff(name, old, edits):
    """-> one (header, minus, plus) per changed line."""
    lines = {}
    for start, end, new in edits:
        a = old.rfind("\n", 0, start) + 1
        b = old.find("\n", end)
        b = len(old) if b < 0 else b
        lines.setdefault((a, b), []).append((start, end, new))
    out = []
    for (a, b), group in sorted(lines.items()):
        changed = apply(old[a:b], [(s - a, e - a, n) for s, e, n in group])
        out.append(("%s:%d" % (name, old.count("\n", 0, a) + 1),
                    "- " + " ".join(old[a:b].split()), "+ " + " ".join(changed.split())))
    return out


def read(path):
    """-> (text with its own line endings, had a BOM). Raises OSError, UnicodeDecodeError."""
    with open(path, "rb") as fh:
        data = fh.read()
    bom = data.startswith(BOM)
    return data[len(BOM) if bom else 0:].decode("utf-8"), bom


def write(path, text, bom):
    """Replace the file in one step, so a crash never leaves half a file."""
    real = os.path.realpath(path)
    fd, tmp = tempfile.mkstemp(prefix=".idgate-", dir=os.path.dirname(real))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write((BOM if bom else b"") + text.encode("utf-8"))
        shutil.copymode(real, tmp)
        os.replace(tmp, real)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
