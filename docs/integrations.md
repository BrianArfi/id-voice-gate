# Integrations

[Back to the README](../README.md)

Put the gate where text leaves your hands: a commit, a pull request, a publish script, an agent. Lint is free and local, so run it everywhere. The judge costs tokens, so run it where text is final.

## Agent skill

The skill is [`skills/id-voice-gate/SKILL.md`](../skills/id-voice-gate/SKILL.md).

```
Claude Code        claude plugin install id-voice-gate --marketplace BrianArfi/id-voice-gate
Codex, Cursor and 40+ agents      npx skills add BrianArfi/id-voice-gate
claude.ai          download id-voice-gate.zip from the latest release and upload it at claude.ai/customize/skills
```

Then ask in plain words: "cek caption ini pakai id-voice-gate sebelum dipost", or "cek semua teks di src/locales/id.json, terus benerin yang gagal".

## pre-commit

Lint only, so a commit never waits on a model:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/BrianArfi/id-voice-gate
    rev: v2.0.0
    hooks:
      - id: idgate-site     # Indonesian strings in JSON, HTML, markdown, TS/TSX
      # - id: idgate-lint   # or: markdown and text files only
```

`idgate init` writes this entry for you.

## GitHub Actions

Copy [`examples/github/id-voice-gate.yml`](../examples/github/id-voice-gate.yml) to `.github/workflows/`. It lints every pull request. When the repository has an `ANTHROPIC_API_KEY` secret, it also runs the judge and uploads a JSON report. A judge outage (exit 2) fails the job, the same as a failed text.

## A publish script

```bash
if idgate gate --file caption.txt --kind caption > final.txt; then
  publish final.txt
else
  echo "held: see the reason above" >&2
fi
```

```python
import idgate

g = idgate.gate(caption, kind="caption", context={"source": "ig_queue", "item_id": slot_id})
if not g["passed"]:
    hold(slot_id, reason="id-voice-gate: " + g["report"]["reason"])
else:
    publish(g["final_text"])
```

Text a human already approved: `gate --no-rewrite` (or `rewrite=False`). Showing a person one text and publishing another is worse than holding it.

## A website or app

```bash
idgate site src/locales public --lint-only                 # in the build, fails on a block rule
idgate site src/locales public --include-ts --fix --workers 4   # by hand, before a release
git diff                                                   # review what the judge changed
```

Exclude quotes from the scan with `--exclude`: testimonials and quoted posts are archive, not copy.

## Testing your own pipeline

Do not call a real model in unit tests. Either pass `judge_fn=` in Python, or use the `command` backend with a fake judge such as [`tests/fake_judge.py`](../tests/fake_judge.py):

```bash
IDGATE_JUDGE=command IDGATE_JUDGE_CMD="python3 tests/fake_judge.py" pytest
```

Set `IDGATE_DATA_DIR` to a temporary folder so the tests do not share a cache with real runs.
