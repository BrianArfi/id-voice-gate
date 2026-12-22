# Judges

[Back to the README](../README.md)

The tool has two parts. **Lint** is a set of fixed rules that run on your machine. The **judge** is a language model that hears if a sentence sounds native. Pick a judge with `--judge` or `IDGATE_JUDGE`.

## Backends

| Backend | Needs | Where the text goes |
| :--- | :--- | :--- |
| `auto` (default) | one of the backends below | to the backend it picks |
| `claude-cli` | Claude Code, logged in | Anthropic, on your login |
| `codex-cli` | Codex CLI, logged in | OpenAI, on your login |
| `anthropic-api` | `ANTHROPIC_API_KEY` | Anthropic, or `ANTHROPIC_BASE_URL` |
| `openai-compatible` | `IDGATE_BASE_URL`, `IDGATE_MODEL`, `IDGATE_API_KEY` if your server wants one | the server at `IDGATE_BASE_URL` |
| `gemini-cli` | Gemini CLI, logged in | Google, on your login |
| `command` | `--judge-cmd` or `IDGATE_JUDGE_CMD` | wherever your command sends it |
| `none` | nothing | nowhere. Lint only, never a pass to publish |

Run `idgate doctor` to see which backend `auto` picks. `idgate doctor --call` also sends one tiny test request.

The default model is `sonnet` for `claude-cli` and `claude-sonnet-5-5` for `anthropic-api`. Change it with `--model` or `IDGATE_MODEL`. `CLAUDE_BIN`, `CODEX_BIN` and `GEMINI_BIN` set the path of a CLI. `--timeout` sets the seconds to wait (default 240).

The `claude-cli` judge runs with no tools, no MCP servers, no settings and no slash commands, in an empty folder. Your project instructions do not reach it.

Every backend fails closed: if there is no answer, the exit code is 2 and you hold the text.

## Measured

The set is 48 made-up texts that ship in the repo: 24 translated and 24 natural.

| Setup | Tokens per text | Cost per text | Time per text | Translated caught | Natural blocked |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1.1.0, Sonnet 5.5, one text per call | 52,786 | $0.155 | 5.1 s | not measured | not measured |
| 2.0.0, Sonnet 5.5, up to 12 per call | about 870 | $0.0018 to $0.0041 | 0.2 to 0.3 s | 166 of 168 (7 runs) | 0 of 168 |
| 2.0.0, Sonnet 5.5, one text alone | about 8,050 | $0.0042 to $0.033 | 3.2 to 3.9 s | not measured | not measured |
| 2.0.0, Haiku 5.5 | about 1,150 | $0.0002 to $0.0003 | 0.4 to 0.5 s | 66 of 72 (3 runs) | 0 of 72 |
| Rules alone, no model | 0 | $0 | 0.005 s | 1 of 24, a warning on 7 more | 0 of 24, a warning on 1 |

- The 1.1.0 row is the average of 6 texts, through Claude Code. The row for one text alone is 3 runs.
- The Sonnet cost is lower with a warm prompt cache and higher with a cold one.
- The time per text is low because calls run in parallel.
- A cheaper model misses a little more. Haiku missed the same two texts in each run.
- Limits: the set is small, the runs were on one machine, and the same people wrote and labelled the texts.

## Test your own judge

```bash
idgate bench                                  # the 48 shipped texts
idgate bench --model haiku                    # a cheaper model
idgate bench --lint-only                      # the rules alone: free, offline
idgate bench --set my_texts.jsonl             # your own texts
```

`bench` calls the judge, so it costs tokens. It reports texts caught, false alarms, tokens and cost. One line of your own set is `{"id": "a1", "text": "...", "bad": [...]}`. A natural text has an empty `bad` list. Exit code 2 means some text got no verdict.

Do this before you trust a new model or a local model as a gate.

## Batches

The judge gets up to 12 texts or 6,000 characters in one call. Texts are grouped by register (casual or formal). A text over 2,500 characters is split into paragraph groups.

The system prompt is the style guide and the calque rules. A calque is an English idiom translated word for word. The user message is a JSON list:

```json
[{"i": 1, "kind": "post", "text": "Di penghujung hari, ini soal konsistensi."}]
```

The answer has one item per text. Each flag is a short list:

```json
{"r": [{"i": 1, "ok": false,
        "calque": [["Di penghujung hari", "at the end of the day", "Ujung-ujungnya"]],
        "stop": [],
        "nit": []}]}
```

| Field | Items | Effect |
| :--- | :--- | :--- |
| `calque` | `[quote, idiom, fix]` | the text fails |
| `stop` | `[quote, why, fix]` | the text fails |
| `nit` | `[quote, fix]` | never fails, shown with `--nits` |

A text missing from the answer is asked once more. If it is still missing, its result is "judge unavailable". The score comes from the flags. A batch answer has no full rewrite. `gate` asks for one only when putting the fixes in place is not enough.

## Command judge

By default a `command` judge gets one text per call. It reads the prompt on stdin and prints one JSON object:

```json
{"natural": false, "score": 2, "calques": [], "issues": [{"quote": "Tiga langkah, udah.", "why": "gaya slogan iklan", "fix": "Cuma tiga langkah."}], "rewrite": "Cuma tiga langkah."}
```

```bash
idgate check --judge command --judge-cmd "ollama run qwen3:32b" --file draft.md
```

Set `IDGATE_JUDGE_CMD_FORMAT=batch` if your command can read and answer the batch format above. [`tests/fake_judge.py`](../tests/fake_judge.py) is a full offline example.

## The judge is a model

Two runs can word their findings differently, and it can be wrong. The cache keeps a verdict stable for the same text, guide, model and settings. When you are sure a held sentence is natural, publish it by hand and add it to your own test set.
