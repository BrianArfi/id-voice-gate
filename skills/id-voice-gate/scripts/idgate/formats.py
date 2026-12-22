# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""App and subtitle formats for `site`: Android strings.xml, .arb, gettext .po, YAML,
iOS .strings and .xcstrings, .properties, CSV, .srt and .vtt, and JSX text.

Nothing is parsed and written out again. A unit is a span of the source (start, end) plus
the text a reader sees. Only that span is replaced, so every other byte stays as it was:
comments, BOM, line endings, order, indentation.
"""
import html
import json
import os
import re
import textwrap
from collections import Counter

EXT = (".xml", ".arb", ".po", ".yml", ".yaml", ".strings", ".xcstrings", ".properties", ".csv", ".srt", ".vtt")
JSX_EXT = (".tsx", ".jsx", ".js")

# ─────────────────────────── files and placeholders ───────────────────────────


def read_src(path):
    """-> (text, encoding). A BOM stays in the text as U+FEFF, so writing restores it."""
    with open(path, "rb") as fh:
        data = fh.read()
    enc = {b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}.get(data[:2], "utf-8")
    return data.decode(enc), enc


def write_src(path, text, encoding):
    with open(path, "wb") as fh:
        fh.write(text.encode(encoding))


_PLACEHOLDER = re.compile(
    r"%(?:\d+\$)?[-#+0,(]*\d*(?:\.\d+)?(?:hh|ll|[hlzq])?[@sdifuxXeEgGcbo%]"  # printf, iOS
    r"|%\([A-Za-z_]\w*\)[sdif]|%\{[^}]*\}"                                     # python, ruby
    r"|\$\{[^}]*\}|\{\{[^}]*\}\}|\{[\w.]*(?::[^{}]*)?\}"                      # js, mustache, braces
    r"|</?[A-Za-z][^<>]*>|</?\d+>|@string/\w+")
_ICU = re.compile(r"\{\s*\w+\s*,\s*(?:plural|select|selectordinal)\s*,")
_ICU_TOKEN = re.compile(r"\{\s*\w+\s*,\s*\w+\s*,|(?:=\d+|\b(?:zero|one|two|few|many|other|male|female))\s*\{|[{}#]")


def placeholders(text):
    found = Counter(_PLACEHOLDER.findall(text))
    if _ICU.search(text):
        found.update(re.sub(r"\s+", "", t) for t in _ICU_TOKEN.findall(text))
    return found


# ─────────────────────────── which strings ───────────────────────────

_ID_DIR = re.compile(r"^(id|id-id|id_id|id\.lproj|id-id\.lproj|values-(in|id)(-r?id)?)$", re.I)
_ID_NAME = re.compile(r"(^|[_.\-])(id|in)([_\-]id)?$", re.I)


def is_id_file(file):
    parts = file.replace("\\", "/").split("/")
    return any(_ID_DIR.match(p) for p in parts[:-1]) or bool(_ID_NAME.search(os.path.splitext(parts[-1])[0]))


def _unit(src, file, kind, start, end, text, key, is_id, **extra):
    from . import site

    if not site._has_letters(text) or re.match(r"^(https?:|mailto:|@[a-z]+/)\S*$", text.strip()):
        return None
    if not (is_id or site.looks_indonesian(text)):
        return None
    u = {"kind": kind, "file": file, "start": start, "end": end, "line": src.count("\n", 0, start) + 1,
         "key": key, "scope": site.scope_for_key(key.split(".")[-1]), "group": file,
         "text": text, "judgeText": text, "raw": src[start:end]}
    u.update(extra)
    return u


def _nl(src):
    return "\r\n" if "\r\n" in src else "\n"


# ─────────────────────────── Android strings.xml ───────────────────────────

_XML_TOK = re.compile(r"<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|<\?[\s\S]*?\?>|<!DOCTYPE[^>]*>"
                      r"|<(/?)([\w:.-]+)((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
_XML_TAG = re.compile(r"(<!--[\s\S]*?-->|</?[A-Za-z][^<>]*>)")


def _android_unescape(s):
    def one(m):
        e = m.group(1)
        if e[0] == "u" and len(e) == 5:
            return chr(int(e[1:], 16))
        return {"n": "\n", "t": "\t"}.get(e, e)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|[\s\S])", one, s)


def _android_decode(raw):
    body = raw.strip()
    if body.startswith("<![CDATA[") and body.endswith("]]>"):
        return _android_unescape(body[9:-3]), "cdata"
    quoted = len(body) > 1 and body[0] == '"' and body[-1] == '"' and body[-2] != "\\"
    if quoted:
        body = body[1:-1]
    out = []
    for i, part in enumerate(_XML_TAG.split(body)):
        if i % 2:
            out.append(part)
        else:
            if not quoted:
                part = re.sub(r"\s+", " ", part)
            out.append(_android_unescape(html.unescape(part)))
    return "".join(out), "quoted" if quoted else "plain"


def _android_encode(new, raw, style):
    def esc(s):
        s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
        return s if style != "plain" else s.replace("'", "\\'")

    lead, trail = raw[:len(raw) - len(raw.lstrip())], raw[len(raw.rstrip()):]
    if style == "cdata":
        return None if "]]>" in new else lead + "<![CDATA[" + esc(new) + "]]>" + trail
    tags = set(_XML_TAG.findall(raw))
    out = ""
    for part in _XML_TAG.split(new):
        if part in tags:
            out += part
        else:
            out += esc(part.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    if style == "quoted":
        return lead + '"' + out + '"' + trail
    if out[:1] in ("@", "?"):
        out = "\\" + out
    return lead + out + trail


def android_units(file, src):
    if "<resources" not in src:
        return []
    is_id, units, group, open_el, seen = is_id_file(file), [], "", None, Counter()
    for m in _XML_TOK.finditer(src):
        tag = m.group(2)
        if not tag:
            continue
        closing, attrs, empty = m.group(1), m.group(3), m.group(4)
        if open_el:
            if closing and tag == open_el[0]:
                text, style = _android_decode(src[open_el[1]:m.start()])
                u = _unit(src, file, "android", open_el[1], m.start(), text, open_el[2], is_id, style=style)
                units.extend([u] if u else [])
                open_el = None
            continue
        name = re.search(r"\bname\s*=\s*[\"']([^\"']*)", attrs)
        if tag in ("plurals", "string-array"):
            group = "" if closing else (name.group(1) if name else tag)
            if 'translatable="false"' in attrs:
                group = None
        elif not closing and not empty and (tag == "string" or (tag == "item" and group)):
            if 'translatable="false"' in attrs:
                continue
            if tag == "string":
                key = name.group(1) if name else ""
            else:
                q = re.search(r"\bquantity\s*=\s*[\"']([^\"']*)", attrs)
                key = "%s.%s" % (group, q.group(1) if q else seen[group])
                seen[group] += 1
            open_el = (tag, m.end(), key)
    return units


# ─────────────────────────── .arb and .xcstrings (JSON) ───────────────────────────


def _json_strings(src):
    from . import site

    body = src.lstrip("\ufeff")
    try:
        parsed = json.loads(body)
    except ValueError:
        return None, []
    return parsed, site.json_strings(body, len(src) - len(body))


def arb_units(file, src):
    parsed, strings = _json_strings(src)
    if not isinstance(parsed, dict):
        return []
    locale = str(parsed.get("@@locale") or "").lower()
    is_id = locale.startswith(("id", "in")) if locale else is_id_file(file)
    units = []
    for s in strings:
        if any(str(k).startswith("@") for k in s["path"]):
            continue
        u = _unit(src, file, "json", s["start"], s["end"], s["value"], ".".join(map(str, s["path"])), is_id)
        units.extend([u] if u else [])
    return units


def xcstrings_units(file, src):
    units = []
    for s in _json_strings(src)[1]:
        p = s["path"]
        if len(p) > 4 and p[0] == "strings" and p[2] == "localizations" and p[3] in ("id", "in", "id-ID") \
                and p[-1] == "value":
            u = _unit(src, file, "json", s["start"], s["end"], s["value"], str(p[1]), True)
            units.extend([u] if u else [])
    return units


# ─────────────────────────── gettext .po ───────────────────────────

_PO_LINE = re.compile(r'^\ufeff?[ \t]*(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?)?[ \t]*("(?:[^"\\\r\n]|\\.)*")[ \t]*\r?$')


def _c_unescape(s):
    def one(m):
        e = m.group(1)
        if e[0] in "uU" and len(e) > 1:
            return chr(int(e[1:], 16))
        return {"n": "\n", "r": "\r", "t": "\t"}.get(e, e)
    return re.sub(r"\\([uU][0-9a-fA-F]{4}|[\s\S])", one, s)


def _c_escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def po_units(file, src):
    fields, cur, pos = [], None, 0
    for line in src.split("\n"):
        m = _PO_LINE.match(line)
        if not m:
            cur = None
        else:
            if m.group(1):
                cur = {"name": m.group(1), "text": "", "start": pos + m.start(2), "lines": 0}
                fields.append(cur)
            if cur:
                cur["text"] += _c_unescape(m.group(2)[1:-1])
                cur["end"] = pos + m.end(2)
                cur["lines"] += 1
        pos += len(line) + 1
    lang = re.search(r"Language:\s*([A-Za-z_]+)", "".join(f["text"] for f in fields[:2]))
    is_id = lang.group(1).lower().startswith("id") if lang else is_id_file(file)
    units, msgid = [], ""
    for f in fields:
        if f["name"] == "msgid":
            msgid = f["text"]
        elif f["name"].startswith("msgstr") and msgid:
            u = _unit(src, file, "po", f["start"], f["end"], f["text"], msgid[:60], is_id, lines=f["lines"])
            if u:
                u["scope"] = "prose"
                units.append(u)
    return units


def _po_encode(new, unit, nl):
    if unit["lines"] == 1:
        return '"%s"' % _c_escape(new)
    out = ['""']
    for para in new.splitlines(True):
        out += ['"%s"' % _c_escape(c) for c in textwrap.wrap(
            para.rstrip("\n"), 76, drop_whitespace=False, replace_whitespace=False,
            expand_tabs=False, break_long_words=False, break_on_hyphens=False) or [""]]
        if para.endswith("\n"):
            out[-1] = out[-1][:-1] + '\\n"'
    return nl.join(out)


# ─────────────────────────── iOS .strings ───────────────────────────

_STRINGS_TOK = re.compile(r'/\*[\s\S]*?\*/|//[^\n]*|"((?:[^"\\]|\\[\s\S])*)"|([=;])|([\w.$-]+)')


def strings_units(file, src):
    is_id, units, key, value_next = is_id_file(file), [], "", False
    for m in _STRINGS_TOK.finditer(src):
        if m.group(2):
            value_next = m.group(2) == "="
        elif m.group(1) is not None:
            text = _c_unescape(m.group(1).replace("\\U", "\\u"))
            if not value_next:
                key = text
                continue
            u = _unit(src, file, "cstr", m.start(1), m.end(1), text, key, is_id)
            units.extend([u] if u else [])
            value_next = False
        elif m.group(3):
            key = m.group(3)
    return units


# ─────────────────────────── .properties ───────────────────────────


def _prop_logical(src):
    """-> (start, end) of every logical line: continuation lines are joined."""
    pos, start = 0, None
    for line in src.split("\n"):
        body = line.rstrip("\r")
        if start is None:
            start = pos
        more = (len(body) - len(body.rstrip("\\"))) % 2 == 1
        if not more or re.match(r"^\ufeff?\s*[#!]", src[start:start + 200]):
            yield start, pos + len(body)
            start = None
        pos += len(line) + 1


def properties_units(file, src):
    is_id, units = is_id_file(file), []
    for start, end in _prop_logical(src):
        line = src[start:end]
        if re.match(r"^\ufeff?\s*([#!]|$)", line):
            continue
        m = re.match(r"^\ufeff?[ \t\f]*((?:\\.|[^\\=:\s])+)[ \t\f]*[=:]?[ \t\f]*", line)
        if not m:
            continue
        value = re.sub(r"\\\r?\n[ \t\f]*", "", line[m.end():])
        u = _unit(src, file, "prop", start + m.end(), end, _c_unescape(value), m.group(1), is_id,
                  ascii=all(ord(c) < 128 for c in src.lstrip("\ufeff")))
        units.extend([u] if u else [])
    return units


def _prop_encode(new, unit):
    out = new.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    if out.startswith(" "):
        out = "\\" + out
    if unit["ascii"]:
        out = "".join(c if ord(c) < 128 else json.dumps(c)[1:-1] for c in out)
    return out


# ─────────────────────────── YAML ───────────────────────────

_Y_KEY = re.compile(r"""^([ ]*)((?:-[ ]+)*)(?:("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s#'"\[{&*!|>-][^#]*?|-[^ ][^#]*?)[ ]*:(?=[ \t]|$))?[ \t]*""")
_Y_DQ = re.compile(r'"((?:[^"\\]|\\.)*)"[ \t]*(#.*)?$')
_Y_SQ = re.compile(r"'((?:[^']|'')*)'[ \t]*(#.*)?$")


def yaml_units(file, src):
    lines, pos = [], 0
    for line in src.split("\n"):
        lines.append((pos, line.rstrip("\r").lstrip("\ufeff"), len(line.rstrip("\r")) - len(line.rstrip("\r").lstrip("\ufeff"))))
        pos += len(line) + 1
    file_id, units, stack, i = is_id_file(file), [], [], 0

    def indent_of(s):
        return len(s) - len(s.lstrip(" "))

    def add(start, end, text, path, **extra):
        keys = [k for k in path if k]
        if "en" in keys[:1]:
            return
        u = _unit(src, file, "yaml", start, end, text, ".".join(keys), file_id or keys[:1] == ["id"], **extra)
        units.extend([u] if u else [])

    while i < len(lines):
        start, line, bom = lines[i]
        start += bom
        i += 1
        if not line.strip() or line.lstrip().startswith("#") or line.startswith(("---", "...", "%")):
            continue
        m = _Y_KEY.match(line)
        if not m:
            continue
        indent = len(m.group(1)) + len(m.group(2))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        key = (m.group(3) or "").strip("\"'")
        path = [k for _, k in stack] + [key]
        value, at = line[m.end():], start + m.end()
        if key:
            stack.append((indent, key))
        elif not m.group(2):
            continue
        # where a continuation of this value would have to start
        parent = indent if key else len(m.group(1))
        if not value or value.startswith("#"):
            continue
        block = re.match(r"^([|>])[+-]?\d*[+-]?[ \t]*(#.*)?$", value)
        if block:
            body = []
            while i < len(lines) and (not lines[i][1].strip() or indent_of(lines[i][1]) > parent):
                body.append(lines[i])
                i += 1
            while body and not body[-1][1].strip():
                body.pop()
            while body and not body[0][1].strip():
                body.pop(0)
            if not body:
                continue
            pad = indent_of(body[0][1])
            rows = [b[1][pad:] for b in body]
            if block.group(1) == "|":
                text = "\n".join(rows)
            elif any(r[:1] in (" ", "\t") for r in rows):
                continue  # folded with deeper lines: folding rules differ, leave it
            else:
                text = re.sub(r"(?<=[^\n])\n(?=[^\n])", " ", "\n".join(rows))
                text = re.sub(r"\n(\n+)", r"\1", text)
            add(body[0][0], body[-1][0] + len(body[-1][1]), text, path, style=block.group(1), pad=pad)
            continue
        if value[0] in "\"'":
            q = (_Y_DQ if value[0] == '"' else _Y_SQ).match(value)
            if q:
                text = _c_unescape(q.group(1)) if value[0] == '"' else q.group(1).replace("''", "'")
                add(at, at + q.end(1) + 1, text, path, style=value[0])
            else:  # quoted over several lines: skip it whole
                while i < len(lines) and value[0] not in lines[i][1]:
                    i += 1
                i += 1
            continue
        if value[0] in "[{&*!":
            continue
        plain = re.split(r"[ \t]#", value)[0].rstrip()
        more = False
        while i < len(lines) and (not lines[i][1].strip() or indent_of(lines[i][1]) > parent):
            s = lines[i][1].strip()
            if s and not s.startswith("#"):
                more = True
            i += 1
        if not more:
            add(at, at + len(plain), plain, path, style="plain")
    return units


def _yaml_encode(new, unit, nl):
    style = unit["style"]
    if style in "|>" and len(style) == 1:
        sep = nl if style == "|" else nl + nl
        pad = " " * unit["pad"]
        return sep.join(pad + row if row else "" for row in new.split("\n"))
    if style == "'" and "\n" not in new:
        return "'%s'" % new.replace("'", "''")
    plain_ok = (style == "plain" and "\n" not in new and new == new.strip() and new
                and new[0] not in "-?:,[]{}#&*!|>'\"%@`" and ": " not in new and " #" not in new
                and not new.endswith(":") and not re.match(r"^(true|false|yes|no|null|~|on|off|[\d.+-]+)$", new, re.I))
    return new if plain_ok else json.dumps(new, ensure_ascii=False)


# ─────────────────────────── CSV ───────────────────────────


def _csv_rows(src, delim):
    """-> rows of (start, end, value, quoted)."""
    field = re.compile(r'"((?:[^"]|"")*)"|([^%s\r\n]*)' % re.escape(delim))
    pos, row = (1 if src.startswith("\ufeff") else 0), []
    while pos < len(src):
        m = field.match(src, pos)
        quoted = m.group(1) is not None
        row.append((m.start(), m.end(), m.group(1).replace('""', '"') if quoted else m.group(2), quoted))
        pos = m.end()
        if src.startswith(delim, pos):
            pos += 1
            if pos == len(src):
                row.append((pos, pos, "", False))
            continue
        nl = re.compile(r"[^\n]*\n?").match(src, pos)
        pos = nl.end()
        yield row
        row = []
    if row:
        yield row


def csv_units(file, src):
    first = src.lstrip("\ufeff").split("\n", 1)[0]
    delim = max(",;\t", key=first.count)
    rows = _csv_rows(src, delim)
    header = [f[2].strip().lower() for f in next(rows, [])]
    col = next((header.index(n) for n in ("indonesia", "indonesian", "bahasa indonesia", "id-id", "id")
                if n in header), None)
    if col is None:
        return []
    # a column called `id` is often a row number or a key, so its values must look Indonesian
    is_id = header[col] != "id" or any(h in ("en", "english") for h in header)
    units = []
    for n, row in enumerate(rows, 2):
        if col < len(row):
            start, end, value, quoted = row[col]
            key = row[0][2] if col else "row%d" % n
            u = _unit(src, file, "csv", start, end, value, key, is_id, quoted=quoted, delim=delim)
            if u:
                u["scope"] = "prose"
                units.append(u)
    return units


def _csv_encode(new, unit):
    if unit["quoted"] or any(c in new for c in (unit["delim"], '"', "\n", "\r")):
        return '"%s"' % new.replace('"', '""')
    return new


# ─────────────────────────── subtitles ───────────────────────────


def subtitle_units(file, src):
    is_id, units = is_id_file(file), []
    cue = re.compile(r"^[^\r\n]*-->[^\r\n]*\r?\n((?:[^\r\n]*\S[^\r\n]*(?:\r?\n|\Z))+)", re.M)
    for n, m in enumerate(cue.finditer(src), 1):
        raw = m.group(1).rstrip("\r\n")
        rows = [r.rstrip() for r in raw.split("\n")]
        dialog = len(rows) > 1 and all(r.lstrip().startswith("-") for r in rows)
        text = ("\n" if dialog else " ").join(r.strip() for r in rows)
        u = _unit(src, file, "subtitle", m.start(1), m.start(1) + len(raw), text, "cue%d" % n, is_id,
                  width=max(len(r.strip()) for r in rows), count=len(rows), dialog=dialog)
        if u:
            u["scope"] = "prose"
            units.append(u)
    return units


def _subtitle_encode(new, unit, nl):
    """No line longer than the longest line this cue had (or 42, the usual limit)."""
    width = max(unit["width"], 42)
    if unit["dialog"]:
        return nl.join(new.split("\n"))

    def wrap(w):
        return textwrap.wrap(new, w, break_long_words=False, break_on_hyphens=False)

    rows = wrap(width)
    if unit["count"] > 1 and len(rows) <= unit["count"]:
        w = max(len(new) // unit["count"], 1)
        while w < width and len(wrap(w)) > unit["count"]:
            w += 1
        rows = wrap(w)
    return nl.join(rows)


# ─────────────────────────── JSX text ───────────────────────────

_ATTRS = r"(?:\s(?:[^<>{}\"']|\"[^\"]*\"|'[^']*'|\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\})*)?"
_JSX = re.compile(r"(?P<before><[A-Za-z][\w.:-]*%s>|</[\w.:-]*\s*>|<>|/>|\})(?P<text>[^<>{}]+)(?=(?P<after></|<[A-Za-z>]|\{))"
                  % _ATTRS)


def jsx_units(file, src):
    # comments are blanked, same length, so positions stay true
    code = re.sub(r"/\*[\s\S]*?\*/|(?<![:\"'])//[^\n]*", lambda m: re.sub(r"[^\n]", " ", m.group(0)), src)
    units, pos = [], 0
    while True:
        m = _JSX.search(code, pos)
        if not m:
            return units
        pos = m.end("before")
        raw = m.group("text")
        if m.group("before") == "}" and not m.group("after").startswith("<"):
            continue
        body = raw.strip()
        if not body or re.search(r";|=>|&&|\|\||\b(return|const|function)\b|^[),\]=:?]", body):
            continue
        start = m.start("text") + len(raw) - len(raw.lstrip())
        tag = re.match(r"<([\w.:-]+)", m.group("before"))
        u = _unit(src, file, "jsx", start, start + len(body), re.sub(r"\s+", " ", html.unescape(body)), "", False)
        if u:
            if tag and re.match(r"(?i)^(h[1-6]|title|button|label|th|option|summary)$", tag.group(1)):
                u["scope"] = "heading"
            units.append(u)
        pos = m.end("text")


# ─────────────────────────── dispatch and write back ───────────────────────────

_READERS = {".xml": android_units, ".arb": arb_units, ".po": po_units, ".yml": yaml_units, ".yaml": yaml_units,
            ".strings": strings_units, ".xcstrings": xcstrings_units, ".properties": properties_units,
            ".csv": csv_units, ".srt": subtitle_units, ".vtt": subtitle_units}


def units(file, src):
    reader = _READERS.get(os.path.splitext(file)[1].lower())
    return reader(file, src) if reader else []


def render(unit, new, src):
    """-> the replacement for src[start:end], or None when a placeholder would be lost."""
    old = unit["judgeText"]
    if placeholders(old) != placeholders(new):
        return None
    new = old[:len(old) - len(old.lstrip())] + new.strip() + old[len(old.rstrip()):]
    kind, nl = unit["kind"], _nl(src)
    if kind == "android":
        return _android_encode(new, unit["raw"], unit["style"])
    if kind == "po":
        return _po_encode(new, unit, nl)
    if kind == "cstr":
        return _c_escape(new)
    if kind == "prop":
        return _prop_encode(new, unit)
    if kind == "yaml":
        return _yaml_encode(new, unit, nl)
    if kind == "csv":
        return _csv_encode(new, unit)
    if kind == "subtitle":
        return _subtitle_encode(new, unit, nl)
    if kind == "jsx":
        return html.escape(new, quote=False).replace("{", "&#123;").replace("}", "&#125;")
    return None
