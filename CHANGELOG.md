# Changelog

All notable changes to id-voice-gate are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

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

[1.1.0]: https://github.com/BrianArfi/id-voice-gate/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/BrianArfi/id-voice-gate/releases/tag/v1.0.0
