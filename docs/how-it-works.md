# How id-voice-gate works

[Back to the README](../README.md)

AI-written Indonesian often goes wrong in one way: the sentence is built in English, then each word is swapped for an Indonesian one. Grammar checkers do not catch it, because every word is correct.

## The flow

```mermaid
flowchart LR
  A["AI draft"] --> B["1. Lint<br/>fixed rules"]
  B -->|block| H(["HOLD"])
  B --> C["2. Judge<br/>style guide + model"]
  C -->|no flags| P(["Publish"])
  C -->|flags| D["3. Fix<br/>swap the flagged words"]
  D --> E["4. Check again"]
  E -->|pass| P
  E -->|still failing, or no answer| H
```

The diagram shows `gate`. With `check`, a lint block stops before the judge. With `gate`, the text can still be rewritten.

1. **Lint.** Fixed rules in [`rules.json`](../skills/id-voice-gate/scripts/idgate/rules.json) and [`kalke_idiom.json`](../skills/id-voice-gate/scripts/idgate/kalke_idiom.json), matched line by line on your machine. A `block` rule fails the text. A `warn` rule is a hint for the judge. Quoted lines (`>`), code and URLs are skipped.
2. **Judge.** A model gets the style guide, the calque rules and up to 12 texts in one call. It returns flags: `calque`, `stop` (another problem that fails the text) and `nit` (taste only). The score comes from the flags. See [judges](judges.md).
3. **Fix.** `gate` and `fix` swap each flagged quote for its fix and leave the rest alone. When that is not enough, `gate` asks the judge to rewrite that one text.
4. **Check again.** `gate` does at most two rounds.

## Calques

A calque is an English idiom translated word for word: "taruhan gw" for "my bet is", "melompati sarapan" for "skip breakfast". One calque fails the text.

The judge translates each phrase back to English word for word. If that gives an English idiom, and a native would say it another way, it is a calque. English words kept in English ("gw skip dulu", "double down") are not calques.

The calque list catches known ones without a model. `IDGATE_KALKE=0` turns it off.

## Fail closed

No answer from the judge means exit code 2: a missing or logged-out CLI, an API error, a timeout, a broken answer, or a missing style guide. Treat exit 2 like a fail and hold the text.

If an outage blocks your work, use shadow mode:

```bash
mkdir -p .idgate && echo shadow > .idgate/mode   # verdicts are logged, the ORIGINAL text passes
idgate mode                                      # prints the active mode
rm .idgate/mode                                  # back to enforce
```

`IDGATE_MODE=shadow` does the same for one command.

## What a fix may not change

The judge is told to change wording only. The tool checks that:

| Kept exactly | Example of a refused change |
| :--- | :--- |
| URLs, hashtags, @mentions, emoji | a link replaced by "link di bio" |
| Numbers, dates, prices | "3 hari" became "5 hari" |
| Placeholders `{{x}}`, `{expr_a}`, `<0>..</0>` | `{{price}}` dropped |
| Paragraph count | two paragraphs merged into one |
| Text inside quotation marks | a testimonial changed |
| Names and products | one product name became another |
| Number of negations (bukan, tidak, gak, belum, jangan) | "AI bukan pengganti PM" became "AI itu pengganti PM" |

A calque fix may add or drop a negation only when the fix text itself does.

## Register and style guides

| Register | Picked when | Guide |
| :--- | :--- | :--- |
| `casual` | the text uses gw or lo, or `--register casual` | [`jakarta-casual.md`](../skills/id-voice-gate/scripts/idgate/guides/jakarta-casual.md) |
| `formal` | everything else, or `--register formal` | [`formal.md`](../skills/id-voice-gate/scripts/idgate/guides/formal.md) |

`--guide` picks another guide, by name or file path.

## Cache and log

Both live in `.idgate/` in your project (`IDGATE_DATA_DIR` moves it). The folder ignores itself in git.

- `cache.db`: one verdict per text and settings. An unchanged text does not call the judge again.
- `decisions.jsonl`: one line per result, with a hash of the text, the verdict and the flagged phrases.
- `mode`: optional, see shadow mode.

## Extra checkers

Add a check that a fixed rule cannot express, such as a banned competitor name. A `block` finding fails the text.

```python
import idgate

@idgate.register_checker
def no_competitor(text, kind, context):
    if "KompetitorX" in text:
        return [{"rule": "no_competitor", "severity": "block", "why": "jangan sebut kompetitor"}]
    return []
```

From the command line, `--extra-check "cmd"` runs your command. It gets `{"text", "kind", "register"}` as JSON on stdin and prints a JSON list of findings.

## What it does not do

- Grammar or spelling checks.
- Fact checks. It tries to keep your facts unchanged. It does not check that they are true.
- Other languages. The rules and guides are for Indonesian.
