# Changelog

All notable changes to id-voice-gate are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

## [2.0.0] - 2026-12-22

Version 2 asks the judge about many texts in one call. It needs far fewer tokens and costs much less per text.

### New
- `idgate check` takes many files, globs, or JSON lines on stdin (`--jsonl`), and prints one report.
- `idgate fix`: puts the judge's small fixes into text and markdown files. `--dry-run` shows them first.
- `idgate bench`: tests a judge on 48 labelled texts, or on your own set (`--set`). `--lint-only` measures the rules alone, without a judge.
- `idgate doctor`: shows which judge is used and what is loaded. `--call` also sends one test request.
- `idgate init`: adds a lint-only pre-commit hook. `--github-action` adds a workflow.
- `idgate guide new NAME`: starter file for your own style guide.
- Style guides `ui-microcopy` and `customer-service`.
- `idgate site` also reads Android `strings.xml`, `.arb`, `.po`, YAML, `.strings`, `.xcstrings`, `.properties`, CSV, `.srt` and `.vtt`. With `--include-ts` it reads JSX text too.
- Judge backends `codex-cli`, `openai-compatible` and `gemini-cli`.
- Claude Code plugin files. The skill now lives in `skills/id-voice-gate/`.

### Faster and cheaper
Measured with Claude Sonnet 5.5 on the 48 texts in the repo:

| | 1.1.0 | 2.0.0, many texts at once | 2.0.0, one text alone |
| :--- | :--- | :--- | :--- |
| Tokens per text | 52,786 | about 870 | about 8,050 |
| Cost per text | $0.155 | $0.0018 to $0.0041 | $0.0042 to $0.033 |
| Time per text | 5.1 s | 0.2 to 0.3 s | 3.2 to 3.9 s |

That is about 60 times fewer tokens and 37 to 85 times cheaper per text, or 6.5 times fewer tokens for one text alone. The 1.1.0 numbers are the average of 6 texts. The time for many texts is low because calls run in parallel. This is a small set on one machine, written and labelled by the same people.

- One call holds up to 12 texts or 6,000 characters.
- A text that lint blocks does not go to the judge, unless you add `--full`.
- Verdicts are cached in a SQLite file.

### Changed: what to type now

| Before | Now |
| :--- | :--- |
| `python -m idgate ...` from a clone | `python skills/id-voice-gate/scripts/idgate.py ...` (`idgate ...` after `pip install` is the same) |
| `--judge claude-cli` was the default | `auto` is the default: it picks a judge you already have |
| API model `claude-sonnet-5` | `claude-sonnet-5-5` |
| one `idgate check` per file | `idgate check "docs/**/*.md"` |

- The judge returns short flags, not a full rewrite for each text. The score comes from the flags.
- `gate` puts the fixes in place first. It asks for a full rewrite only when that is not enough.
- A `command` judge still gets one text per call, in the 1.x format. Set `IDGATE_JUDGE_CMD_FORMAT=batch` to send batches.
- Nits are taste only. They never fail a text. Print them with `--nits`.

### Fixed
- A judge command that hits the timeout no longer leaves child processes running.
- An API answer that is not a JSON object is reported as judge unavailable.
- `site` reads a JSON locale file with a BOM, and UTF-16 `.strings` files.
- `site --fix` refuses a rewrite that loses a placeholder.
- `site` and `sweep` on a folder that does not exist now stop with exit code 2. They used to report 0 files and pass.
- The line number of a finding is right in a file with front matter. It used to count from the end of the front matter.
- `lint`, `gate` and `sweep` take a path without a flag, like `check` does: `idgate lint "docs/**/*.md"`. `lint` also prints the fix.

## [1.1.0] - 2026-12-06

Calques of English idioms ("taruhan gw" for "my bet is", "melompati sarapan" for "skip breakfast") used to pass when the rest of the text was clean. Now they fail the text.

### Added
- Calque check in the judge prompt (prompt version 2). The judge translates each phrase back to English word for word and must list every calque in a new `calques` field: `quote`, `english_idiom`, `intent`, `fix`. One calque fails the text whatever the score. English terms left in English ("skip", "double down", "new bet") are never calques.
- Surgical fix in `gate`: each flagged phrase is replaced by its fix in place and the rest of the text is untouched. The judge's full rewrite is the fallback when the score is 2 or lower, a quote is not found, or in round 2. The history records `fix_mode` (`patch_calque` or `patch`).
- A calque fix may add or drop a negation word exactly as the fix text itself does. Any other negation change is still rejected.
- `idgate/kalke_idiom.json`: a lexicon of 207 calques of English idioms, loaded as lint rules named `kalke_*` (40 block, 167 warn). `IDGATE_KALKE=0` turns it off.
- Section "6b Kalke idiom Inggris" in `jakarta-casual` and "5b" in `formal`, with the back-translation test and a table of common idioms.
- `idgate check` and `idgate site` print `[calque]` lines. `decisions.jsonl` rows carry `judge_calques`.
- New helpers `core.apply_fixes` (the surgical patch) and `core.calque_negation_delta`. `core.rewrite_problems` takes an optional `neg_allow`.
- 13 offline tests for the calque layer (72 offline tests in total) and a fake judge that flags calques.

### Changed
- A judge answer without `calques` still works: it counts as an empty list. Existing CLI flags are unchanged.
- The verdict cache is keyed on the new prompt version, so old cached verdicts are not reused.

### Notes
- Backtest on the author's private pipeline: calques in real content caught 0 of 60 before, 51 of 60 after. 29 of 31 calque flags were real calques. 0 of 4 code-mix controls were flagged. The auditor was the same model family as the judge, the samples were small, and subtle calques still slip through (roughly 85% caught).

## [1.0.0] - 2026-10-02

The first public release.

### Added
- `idgate check`: lint plus an LLM judge for one Indonesian text. Prints every finding, the judge's issues and a suggested rewrite.
- `idgate gate`: rewrites a failing text with the judge's rewrite and checks again, up to two rounds. Prints the final text on stdout and the status on stderr.
- `idgate lint` and `idgate sweep`: rules only, or one check per file in a folder.
- `idgate site`: finds every Indonesian string in markdown, text, HTML (text, `alt`, `title`, `aria-label`, `placeholder`, meta descriptions), JSON locale files and, with `--include-ts`, TS/TSX/JS string literals. Judges them in deterministic batches with `--workers`, and `--fix` writes accepted rewrites back in place.
- 24 deterministic rules in `idgate/rules.json`, `block` or `warn`, per heading or prose, some only for casual gw/lo text.
- Two style guides: `jakarta-casual` (gw/lo) and `formal` (Anda/kami), picked automatically from the text.
- Four judge backends: `claude-cli` (default, Claude Code with your own login), `anthropic-api` (plain urllib, no SDK), `command` (any shell command) and `none` (lint only, labelled as such).
- Fail-closed: a missing or logged-out judge, an API error, a broken answer or a missing guide fails the text with exit code 2.
- Rewrite guard: a rewrite that changes a number, URL, hashtag, mention, emoji, placeholder, quote, name, paragraph count or negation count is rejected and the judge is asked again.
- Shadow mode (`IDGATE_MODE=shadow` or `.idgate/mode`) for judge outages: verdicts are logged, the original text passes.
- Verdict cache keyed on text, guide version, kind, register, backend and model, and a decision log that stores a hash of the text, not the text.
- Extra checkers: register a Python function, or pass `--extra-check` with any command.
- `SKILL.md` for Claude Code and other agent harnesses, a pre-commit hook, a GitHub Actions example, and 59 offline tests with a fake judge.

[2.0.0]: https://github.com/BrianArfi/id-voice-gate/compare/v1.1.0...v2.0.0
[1.1.0]: https://github.com/BrianArfi/id-voice-gate/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/BrianArfi/id-voice-gate/releases/tag/v1.0.0
