# python-ok: public skill, runs on strangers' machines with no build step; plugin directories reject binaries
"""`idgate init`: add the pre-commit hook and, on request, a GitHub Action. Lint only, so
both are free and need no network or login to check a text."""
import os
import re

from . import __version__, many

REPO = "https://github.com/BrianArfi/id-voice-gate"
CONFIG = ".pre-commit-config.yaml"
WORKFLOW = os.path.join(".github", "workflows", "idgate.yml")


def _entry(site, indent):
    hooks = ["idgate-lint"] + (["idgate-site"] if site else [])
    pad = " " * indent
    lines = ["%s- repo: %s" % (pad, REPO), "%s  rev: v%s" % (pad, __version__), "%s  hooks:" % pad]
    return lines + ["%s    - id: %s" % (pad, h) for h in hooks]


def _workflow(site):
    run = 'idgate sweep --lint-only --dir . --glob "*.md"'
    if site:
        run = "idgate site --lint-only --include-ts ."
    return "\n".join([
        "name: id-voice-gate",
        "on: [pull_request]",
        "jobs:",
        "  lint:",
        "    runs-on: ubuntu-latest",
        "    steps:",
        "      - uses: actions/checkout@v4",
        "      - uses: actions/setup-python@v5",
        "        with:",
        '          python-version: "3.12"',
        "      - run: pip install git+%s@v%s" % (REPO, __version__),
        "      - run: " + run,
        ""])


def _write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def pre_commit(folder, site=False):
    """-> one line saying what happened. An existing file only gains the new entry."""
    path = os.path.join(folder, CONFIG)
    shown = path.replace(os.sep, "/")
    if not os.path.exists(path):
        _write(path, "\n".join(["repos:"] + _entry(site, 2)) + "\n")
        return "wrote %s" % shown
    with open(path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    if "BrianArfi/id-voice-gate" in text:
        return "%s already has id-voice-gate, left as it is" % shown
    m = re.search(r"^repos:[ \t]*(?:#[^\r\n]*)?(\r?\n|\Z)", text, re.M)
    if not m:
        raise many.InputError("cannot add to %s (no plain `repos:` line). Paste this under repos:\n%s"
                              % (shown, "\n".join(_entry(site, 2))))
    nl = "\r\n" if "\r\n" in text else "\n"
    first = re.search(r"^([ \t]*)- ", text[m.end():], re.M)
    entry = nl.join(_entry(site, len(first.group(1)) if first else 2))
    head = text[:m.end()]
    _write(path, head + ("" if m.group(1) else nl) + entry + nl + text[m.end():])
    return "added id-voice-gate to %s" % shown


def action(folder, site=False):
    path = os.path.join(folder, WORKFLOW)
    shown = path.replace(os.sep, "/")
    if os.path.exists(path):
        return "%s exists, left as it is" % shown
    _write(path, _workflow(site))
    return "wrote %s" % shown


STARTER = """# Panduan suara: %s

Isi tiap bagian dengan aturan dan contoh dari tulisan sendiri. Hapus yang tidak perlu, jaga tetap pendek.

## 1. Register dan kata ganti
- Pembaca disapa: (lo, kamu, Kak, atau Anda). Penulis menyebut diri: (gw, saya, atau kami).

## 2. Ritme kalimat
-

## 3. Kata yang dipakai dan yang dihindari
-

## 4. Pola yang DILARANG
-

## 5. Yang TIDAK BOLEH diubah
Angka, nama, tautan, mention, hashtag, dan placeholder.

## 6. Contoh
| Jelek | Bagus |
|---|---|
|  |  |
"""


def guide_new(a):
    if not re.match(r"^[\w-]+$", a.name):
        raise many.InputError("a guide name has only letters, digits, - and _")
    path = os.path.join(a.dir, a.name + ".md")
    if os.path.exists(path):
        raise many.InputError("%s exists, left as it is" % path)
    _write(path, STARTER % a.name)
    print("wrote %s. fill it in, then: idgate check FILE --guide %s" % (path, path))
    return 0


def init(a):
    if not os.path.isdir(a.dir):
        raise many.InputError("no folder %r" % a.dir)
    print(pre_commit(a.dir, a.site))
    if a.github_action:
        print(action(a.dir, a.site))
    print("lint only (free, offline). next: pre-commit install")
    return 0
