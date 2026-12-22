# id-voice-gate

**Your AI writes Indonesian that reads like a translation. This catches it, rewrites it safely, and holds what it cannot fix, before anyone reads it.**

For Indonesian creators, marketers, PMs and developers who publish AI-written Indonesian: posts, captions, landing pages, app strings. Runs as a CLI or as a Claude Code skill.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Version 2.0.0](https://img.shields.io/badge/version-2.0.0-green.svg)](CHANGELOG.md)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
[![Made for Claude Code](https://img.shields.io/badge/made%20for-Claude%20Code-orange.svg)](docs/integrations.md#claude-code-agent-skill)

![Animated illustration. Headline: "AI wrote it in English first. Readers can tell." A draft post written by AI in Indonesian slides in. A lime underline draws under "dikerjain AI" and a tag pops up: calque, "done by AI". A second underline draws under "Tiga langkah, udah." with the tag: ad punchline, "Three steps, done". The footer reads FAIL, 2 lint blocks, judge natural=false, score 2. An arrow labelled idgate gate appears, and the "What gets published" card slides in: "AI yang nyusun notulen, daftar tugas, dan laporan mingguan" and "Cuma tiga langkah." light up as the changed words, a note says facts, numbers, names, links and negations must stay the same or the rewrite is rejected, and the footer reads PASS, 1 rewrite round, real Claude judge.](docs/hero.gif)

*Illustration of a run with version 1.*

## The problem

Dina runs marketing for a small Jakarta startup. She asks her AI for an Instagram caption about the new meeting-notes feature and gets this:

> Notulen, daftar tugas, dan laporan mingguan, dikerjain AI.
> Lo tinggal review.
>
> Rekam meeting, upload, kirim.
> Tiga langkah, udah.

Every word is Indonesian and the grammar is fine. But "dikerjain AI" is "done by AI" swapped word by word, and "Tiga langkah, udah." is the English ad line "Three steps, done." A native reader hears the English underneath. The first comment is "kok kayak terjemahan ya" ("why does this sound like a translation?").

- **A grammar checker finds nothing**, because there is no grammar mistake. The sentence was built in English, then translated.
- **The patterns repeat.** "Kenalan sama X" (Meet X), "Satu tempat buat semua..." (One place for everything), "Pelajari lebih lanjut" (Learn more). Readers learn to spot them fast.
- **Someone has to read everything.** The one native speaker on the team checks every caption, page and app string by hand, and becomes the bottleneck.
- **Asking the AI to "make it sound natural" is a gamble.** It may change a price, drop a link, or turn "bukan" (not) into its opposite while it smooths the wording.
- **One slip ships to every user.** A translated button label in `id.json` sits on every screen until somebody notices.

## What it does

It checks Indonesian text with fixed rules and a language model, fixes what it can safely fix, and holds the rest.

## Install

<!-- install:start -->
```text
Claude Code                   claude plugin install id-voice-gate --marketplace BrianArfi/id-voice-gate
Codex, Cursor and 40+ agents  npx skills add BrianArfi/id-voice-gate
claude.ai                     download id-voice-gate.zip from https://github.com/BrianArfi/id-voice-gate/releases/latest and upload it at claude.ai/customize/skills
```
<!-- install:end -->

Then ask your agent in plain words: "cek caption ini pakai id-voice-gate sebelum dipost".

## 60 second start

You need Python 3.9 or later. There are no other packages.

```bash
git clone https://github.com/BrianArfi/id-voice-gate
cd id-voice-gate
pip install .
idgate doctor
idgate check --lint-only --text "Tiga langkah, udah."
idgate site examples/site --lint-only --include-ts
```

The last two commands use no model. Both find problems, so they end with exit code 1.

Now use a judge (a language model). `idgate doctor` shows which one it found, for example Claude Code with your own login:

```bash
idgate check --full --file examples/draft-bad.md
idgate gate --file examples/draft-bad.md
```

`check` reports. `--full` asks the judge even when lint already blocks. `gate` also fixes, checks again and prints the text. Exit codes: 0 pass, 1 fail, 2 no judge answer, so hold the text.

## New in 2.0

- One judge call checks up to 12 texts, so it costs much less.
- `check` takes many files. `fix` puts small fixes into your files.
- `site` reads app string files and subtitles.
- New commands: `bench`, `doctor`, `init`, `guide new`.

Coming from 1.x? Read [what to type now](CHANGELOG.md#200---2026-12-22).

## Measured

On 48 made-up texts that ship in the repo (24 translated, 24 natural):

| Setup | Tokens per text | Cost per text | Time per text | Translated caught | Natural blocked |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1.1.0, Sonnet 5.5, one text per call | 52,786 | $0.155 | 5.1 s | not measured | not measured |
| 2.0.0, Sonnet 5.5, up to 12 per call | about 870 | $0.0018 to $0.0041 | 0.2 to 0.3 s | 166 of 168 (7 runs) | 0 of 168 |
| 2.0.0, Haiku 5.5 | about 1,150 | $0.0002 to $0.0003 | 0.4 to 0.5 s | 66 of 72 (3 runs) | 0 of 72 |
| Rules alone, no model (`idgate bench --lint-only`) | 0 | $0 | 0.005 s | 1 of 24, a warning on 7 more | 0 of 24, a warning on 1 |

With the same model that is about 60 times fewer tokens and 37 to 85 times cheaper per text. The set is small, the runs were on one machine, and the same people wrote and labelled it. Repeat it with `idgate bench`. More in [judges](docs/judges.md).

## Before and after

Lines from the rules file, with English meanings in italics.

| What the AI wrote | Reads like a person |
| :--- | :--- |
| Laporan mingguan dikerjain AI.<br>*"Weekly report, done by AI."* | AI yang nyusun laporan mingguan.<br>*"AI drafts the weekly report."* |
| Tiga langkah, udah.<br>*"Three steps, done."* | Cuma tiga langkah.<br>*"Just three steps."* |
| Kenalan sama Notula<br>*"Meet Notula"* | Begini cara kerja Notula<br>*"Here is how Notula works"* |
| Pelajari lebih lanjut<br>*"Learn more"* | Lihat harganya<br>*"See the price"* |

![Animated illustration titled "Same point. Reads like a person wrote it." Four rows, each with a rule name on the left: calque_dikerjain_ai, punch_x_udah, kenalan_sama, imperatif_formal. First the AI-written lines appear with an English gloss, and a red underline draws under the translated part of each: "dikerjain AI.", "Tiga langkah, udah.", "Kenalan sama", "Bayangkan". Then a lime bar wipes across each row, left to right, and leaves the fixed line with the new words highlighted: "AI yang nyusun laporan mingguan.", "Cuma tiga langkah.", "Begini cara kerja Notula", "Bayangin laporan lo jadi sendiri."](docs/before-after.gif)

*Illustration. The "after" lines are fixes that ship with the rules.*

## Use cases

| You have | Type |
| :--- | :--- |
| A social post or caption | `idgate gate --file caption.md` |
| A chat reply | `idgate check --kind message --text "Siap, nanti gw kabarin ya."` |
| A landing page | `idgate site public` |
| Android app strings | `idgate site app/src/main/res/values-in` |
| iOS `.strings` or `.xcstrings` | `idgate site ios` |
| Flutter `.arb` files | `idgate site lib/l10n` |
| Subtitles (`.srt`, `.vtt`) | `idgate site subtitles` |
| Docs | `idgate check "docs/**/*.md"`, then `idgate fix --dry-run "docs/**/*.md"` |
| Every commit, or CI | `idgate init --github-action` |

`idgate site` reads md, txt, HTML, JSON, `strings.xml`, `.arb`, `.po`, YAML, `.strings`, `.xcstrings`, `.properties`, CSV and subtitles. Add `--include-ts` for TS, TSX and JS. It skips some rare YAML forms, and in `.po` it reads only filled translations.

![A terminal runs "idgate site examples/site --lint-only --include-ts" on the bundled sample site. It prints seven BLOCK lines, each with the file, line, rule and string key: id.json line 3 kenalan_sama on "Kenalan sama Notula", line 4 satu_tempat_buat on "Satu tempat buat semua catatan meeting lo.", line 5 imperatif_formal on the button "Pelajari lebih lanjut", line 11 calque_dikerjain_ai, line 12 punch_x_udah, and in Pricing.tsx punch_gak_ribet on a title attribute "Gak ribet." and imperatif_formal on an aria-label "Mulai sekarang juga". Each has the fix from the rule. It ends with "[idgate] 17 Indonesian strings checked: 7 block, 1 warn (lint only)" and exit 1.](docs/demo-site.gif)

*Real output of `site` on [examples/site](examples/site), lint only, no model.*

## How it works

1. **Lint.** Fixed rules and a list of calques run on your machine. A calque is an English idiom translated word for word, such as "melompati sarapan" for "skip breakfast". A `block` rule fails the text. A `warn` rule is a hint for the judge.
2. **Judge.** A model reads the text against a style guide: casual (gw/lo) or formal (Anda/kami). It returns short flags with a fix for each. A text that lint blocks is not sent, unless you add `--full`.
3. **Fix.** `fix` and `gate` swap only the flagged words. A change to a number, link, mention, hashtag or placeholder is refused. `gate` can ask for a full rewrite of one text, with stricter checks.
4. **Fail closed.** No answer from the judge means exit code 2. The text does not pass.

Details: [how it works](docs/how-it-works.md), [commands](docs/commands.md), [rules and guides](docs/rules.md).

## Privacy: what it runs, sends and keeps

Lint runs on your machine. The judge is the only part that sends text out.

| Judge | Your text goes to |
| :--- | :--- |
| `claude-cli` | Anthropic, through your Claude Code login |
| `codex-cli` | OpenAI, through your Codex login |
| `gemini-cli` | Google, through your Gemini login |
| `anthropic-api` | Anthropic, or the address in `ANTHROPIC_BASE_URL` |
| `openai-compatible` | the server in `IDGATE_BASE_URL` |
| `command` | wherever your command sends it |
| `none`, `--lint-only` | nowhere |

- `auto`, the default, picks one of these. `idgate doctor` shows which.
- The tool runs the judge CLI or your command. `--extra-check` runs your command too, and it gets the text.
- The cache is `.idgate/cache.db` in your project. It holds verdicts with quoted phrases and fixes. A one-text `command` judge also stores its rewrite. The folder ignores itself in git. `idgate cache clear` empties it.
- The log is `.idgate/decisions.jsonl`. It holds a hash of the text, the verdict and the flagged phrases, not the full text. `IDGATE_NO_LOG=1` turns it off.
- A file you name with `--report` or `--dump` holds text from your project.
- The install commands download from GitHub.

## FAQ

**Is this a grammar checker?**
No. It looks for Indonesian that was thought in English. It does not check spelling or facts.

**Do I need an API key?**
No, if you have a logged-in Claude Code, Codex or Gemini CLI. You can also run lint only.

**What happens when the judge is down?**
The exit code is 2. To keep working during an outage, use shadow mode (`IDGATE_MODE=shadow`): the original text passes and each verdict is logged.

**Can a fix change my meaning?**
Numbers, links, names in mentions and placeholders are protected. A wording fix can still be wrong, so read the diff. `idgate fix --dry-run` shows it first.

**Can I use my own style?**
Yes. `idgate guide new my-brand` writes a starter guide. Shipped guides: `idgate guides`.

**Can I use a cheaper model?**
Yes. It misses a little more. Test it with `idgate bench --model haiku`.

## Related skills

- [deck-visuals](https://github.com/BrianArfi/deck-visuals): write about 100 short lines, get a slide deck that shows ideas as pictures
- [ai-prototype-kit](https://github.com/BrianArfi/ai-prototype-kit): describe screens in plain text, get a clickable prototype or a page to share
- [artifact-comments](https://github.com/BrianArfi/artifact-comments): pin comments to the exact spot on any HTML page
- [animated-readme](https://github.com/BrianArfi/animated-readme): a README people get in ten seconds, with GIFs rendered from HTML
- [gdoc-surgical](https://github.com/BrianArfi/gdoc-surgical): edit a live Google Doc without wiping other people's edits
- [voiceprint](https://github.com/BrianArfi/voiceprint): measure how you really write, hold every AI draft to it

All seven: https://github.com/BrianArfi/skills

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Changes are in [CHANGELOG.md](CHANGELOG.md).

More: [brianarfi.com/skills](https://brianarfi.com/skills)
