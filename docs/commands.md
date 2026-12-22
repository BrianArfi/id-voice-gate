# Commands, flags and exit codes

[Back to the README](../README.md)

`idgate` after `pip install`, or `python skills/id-voice-gate/scripts/idgate.py` from a clone. Same thing.

## Exit codes

| Code | Meaning | What to do |
| :--- | :--- | :--- |
| `0` | Pass | Publish (for `gate`: publish the text it printed) |
| `1` | Fail: a lint block, or the judge said not natural | Hold it. Fix the text, or use the rewrite |
| `2` | Judge unavailable: CLI missing or logged out, API error, broken answer, missing guide | Hold it. Never publish on an outage |

`--lint-only` and `--judge none` never return 2. Their 0 means "no rule fired", which is an audit, not a pass to publish.

## check

Lint and judge one text or many. Prints the findings and the judge's fixes. A text that lint blocks is not sent to the judge, unless you add `--full`.

```bash
idgate check --text "Tiga langkah, udah."
idgate check --file draft.md --kind post
idgate check --file - < caption.txt --kind caption --json
idgate check "docs/**/*.md"                      # many files, one report
idgate check --jsonl < texts.jsonl               # {"id","text","kind","register","audience"} per line
```

`--all` prints every failing text, not only the first 20. `--nits` also prints nits (taste, never a fail). `--workers N` sets how many judge calls run at once.

## fix

Checks text and markdown files and puts the judge's fixes in place. It refuses a fix that changes a number, URL, mention, hashtag or placeholder.

```bash
idgate fix --dry-run "docs/**/*.md"     # show the changes, write nothing
idgate fix draft.md
```

## gate

Check. On a failure, put the judge's fixes in place (or ask for a full rewrite) and check again, up to `--max-rounds` (default 2). The final text goes to **stdout**, the status line to **stderr**, so it fits in a pipe:

```bash
idgate gate caption.txt --kind caption > final.txt && publish final.txt
idgate gate approved.md --no-rewrite     # a human already approved it: check only
```

## lint

Rules only. No model, no network, instant. Each finding is one line: where, the words, the fix, the rule. Exit 1 on any `block` finding.

```bash
idgate lint draft.md "posts/**/*.md"
idgate lint --text "Gak ribet."
```

## sweep

One file is one text. Frontmatter is stripped first.

```bash
idgate sweep content/blog --glob "*.md"
idgate sweep content/blog --lint-only --limit 20
```

## site

Every Indonesian string in a project: markdown and text files, JSON locale files, HTML (text, `alt`, `title`, `aria-label`, `placeholder`, meta descriptions), Android `strings.xml`, `.arb`, `.po`, YAML, `.strings`, `.xcstrings`, `.properties`, CSV, `.srt` and `.vtt`. With `--include-ts` also string literals and JSX text in `.ts .tsx .js .jsx .mjs`.

```bash
idgate site src/locales public --lint-only            # fast, offline, for every commit
idgate site src/locales public --include-ts           # judge in batches, report only
idgate site src/locales public --include-ts --fix     # rewrite failing batches into the files
idgate site . --plan                                  # how many batches, no judge call
idgate site . --dump units.json                       # the extracted strings, nothing else
```

How it decides what to read:

- **JSON**: a file named `id.json`, `id-ID.json`, `*.id.json`, or inside an `id/` folder is all Indonesian. In other JSON files a string counts when it reads as Indonesian, or when it is the `id` value next to an `en` value. Keys starting with `$` or `_`, URLs, paths and emails are skipped. `en.json` and `/en/` folders are skipped.
- **HTML**: text inside block elements. Inline tags stay in place as `<0>..</0>`, other markup as `{expr_a}`. `script`, `style`, `pre`, `code` and `svg` are skipped.
- **TS/TSX/JS**: string literals only. Imports, object keys, `className`, `href` and similar attributes, template strings with `${}`, and keys ending in `En` are skipped. JSX text split by inline tags or `{}` comes as separate pieces.
- **Limits**: YAML multi-line scalars, flow lists, anchors and some folded blocks are skipped. In `.po` only a filled `msgstr` is read. In `.xcstrings` only the `id` language is read.
- **Scope**: a key or tag that looks like a title, label, button or CTA is judged as a heading. Everything else is prose.
- **Register**: per file. A file with gw/lo anywhere is casual; a string with Anda or kami and no gw/lo stays formal inside it.

Batches: strings are grouped per file (per top-level section in JSON), split by register, and cut at about 6,000 characters. A string that appears in four or more files (navigation, footer) is judged once. Grouping is deterministic, so an unchanged batch hits the cache.

`--fix` maps a batch rewrite back to its strings only when the paragraph count matches and every placeholder survives. Before writing, each file is read again and the string must still be where it was. Anything that does not map is left alone and printed as `SKIPPED`.

| Flag | Default | |
| :--- | :--- | :--- |
| `--workers N` | 4 | batches judged in parallel |
| `--rounds N` | 2 | rewrite rounds per batch with `--fix` |
| `--batch-chars N` | 6000 | batch size |
| `--only REGEX` | | files whose path matches |
| `--exclude GLOB` | | skip files (repeatable), for example quotes or testimonials |
| `--report FILE` | | per-batch results and every rewrite, as JSON |
| `--warn` | | with `--lint-only`, also print `warn` findings |

## bench, doctor, init

```bash
idgate bench                      # test the judge on the shipped texts (calls the judge)
idgate bench --set my.jsonl       # your own {"id","text","bad":[...]} lines
idgate bench --lint-only          # the rules alone: free, offline
idgate doctor                     # which judge, what is loaded
idgate doctor --call              # also send one test request
idgate init                       # add the lint-only pre-commit hook
idgate init --site --github-action
```

## cache, guide

```bash
idgate cache stats
idgate cache clear
idgate guide new my-brand         # starter file for your own style guide
```

## mode, guides

```bash
idgate mode     # enforce or shadow
idgate guides   # the shipped style guides and their paths
```

## Flags shared by check, gate, lint and sweep

| Flag | Meaning |
| :--- | :--- |
| `--kind` | `post` (default), `caption`, `page`, `heading`, `message`. With `heading` the whole text is a heading. With `page`, `#` lines and lines that are entirely `**bold**` are headings |
| `--register` | `casual` or `formal`. Default: casual when the text uses gw/lo |
| `--guide` | a shipped guide name or a path |
| `--rules` | another `rules.json` |
| `--skip-rule ID` | skip one rule (repeatable) |
| `--extra-check CMD` | your own checker, see [how it works](how-it-works.md#extra-checkers) |
| `--audience TEXT` | who reads it, passed to the judge |
| `--judge`, `--model`, `--judge-cmd`, `--timeout` | see [judges](judges.md) |
| `--no-cache` | ask the judge again |
| `--json` | full result as JSON |
| `--source`, `--id` | labels in the decision log |
| `--data-dir` | where cache, log and mode live (default `.idgate`) |

## Environment

| Variable | Default | |
| :--- | :--- | :--- |
| `IDGATE_JUDGE` | `auto` | judge backend |
| `IDGATE_MODEL` | per backend | judge model |
| `IDGATE_JUDGE_CMD` | | command for the `command` backend |
| `IDGATE_JUDGE_CMD_FORMAT` | one text | `batch` sends batches to the command |
| `IDGATE_BASE_URL`, `IDGATE_API_KEY` | | for `openai-compatible` |
| `IDGATE_MAX_TOKENS` | | cap on the API answer |
| `CODEX_BIN`, `GEMINI_BIN` | on PATH | Codex and Gemini binaries |
| `IDGATE_TIMEOUT` | `240` | seconds per judge call |
| `IDGATE_DATA_DIR` | `.idgate` | cache, log, mode |
| `IDGATE_MODE` | `enforce` | `shadow` lets the original text pass and logs the verdict |
| `IDGATE_GUIDE` | by register | style guide |
| `IDGATE_RULES` | shipped | rules file |
| `IDGATE_KALKE` | on | `0` turns off the calque lexicon (`kalke_idiom.json`) |
| `IDGATE_EXTRA_CHECK` | | extra checker command |
| `IDGATE_NO_LOG` | | `1` writes no decision log |
| `CLAUDE_BIN` | `claude` on PATH | Claude Code binary |
| `ANTHROPIC_API_KEY` | | for `anthropic-api` |
| `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` | for a proxy |

## Python API

```python
import idgate

r = idgate.check(text, kind="post", context={"register": "casual", "source": "blog", "item_id": "42"})
r["pass"], r["reason"], r["blocking"], r["judge"]["issues"]

g = idgate.gate(text, kind="caption", rewrite=True, max_rounds=2)
g["passed"], g["final_text"], g["rounds"], g["report"]["history"]

idgate.lint(text, kind="heading")                       # findings only
idgate.rewrite_problems(original, rewrite)              # [] when a rewrite is safe
idgate.check(text, judge_fn=my_judge)                   # bring your own judge function
```

`judge_fn(text, kind, context, lint_findings, guide_text)` returns `{natural, score, issues, rewrite}` (plus `calques`, optional) and raises when it cannot answer.
