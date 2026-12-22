# Rules and style guides

[Back to the README](../README.md)

Two files carry the language knowledge, and neither is code:

- **Style guides** in `skills/id-voice-gate/scripts/idgate/guides/` ([jakarta-casual](../skills/id-voice-gate/scripts/idgate/guides/jakarta-casual.md), [formal](../skills/id-voice-gate/scripts/idgate/guides/formal.md)). The judge reads the guide on every call. Change the guide to change what "natural" means. Written in Indonesian, for Indonesian writers.
- **Rules** in [`idgate/rules.json`](../skills/id-voice-gate/scripts/idgate/rules.json). Regexes for the patterns that are always wrong, derived from the guide, so they fail the text even when the judge is lenient.
- **Calque lexicon** in [`idgate/kalke_idiom.json`](../skills/id-voice-gate/scripts/idgate/kalke_idiom.json). Calques of English idioms, loaded as extra rules (see below). The judge covers the ones the lexicon does not.

## The shipped guides

| Guide | For | Pronouns |
| :--- | :--- | :--- |
| [`jakarta-casual`](../skills/id-voice-gate/scripts/idgate/guides/jakarta-casual.md) | social posts, captions, landing pages, chat | gw/lo |
| [`formal`](../skills/id-voice-gate/scripts/idgate/guides/formal.md) | legal pages, client email, product docs, app UI | Anda/kami |

Both guides have a section on calques of English idioms (6b in casual, 5b in formal): the back-translation test, fix the intent not the words, which English terms may stay English, and a table of common idioms. The judge reads it on every call.

Both open with the same diagnosis (a sentence thought in English, swapped word by word), then cover register, sentence rhythm, loanwords, the banned translation patterns, punctuation, headings and buttons, what a rewrite may never change, and before/after examples. Use your own with `--guide path/to/guide.md`; keep it in the same shape so the judge has examples to imitate.

## Other guides

`ui-microcopy` is for app screens. `customer-service` is for replies to customers. Pick one with `--guide`. `idgate guides` lists all of them. `idgate guide new NAME` writes a starter file for your own.

## The rules

The main rules are below. `rules.json` has the full list.

| Rule | Severity | Catches | Example |
| :--- | :--- | :--- | :--- |
| `dash_em_en` | block | em-dash and en-dash | `nakutin` + U+2014 + `gw pernah` |
| `dash_double` | block | ` -- ` as a typed dash | `3 hari lagi -- satu sesi` |
| `punch_x_udah` | block | "Three steps, done" | `Tiga langkah, udah.` |
| `punch_beres_alone` | block | "X. Done." | `Upload file. Beres.` |
| `punch_gak_ribet` | block | "No hassle." | `Gak ribet.` |
| `punch_itu_aja` | block in headings, warn in prose | "That's it." | `Itu aja.` |
| `heading_slogan` | block | one-word slogan headings | `Simpel.` |
| `kenalan_sama` | block in headings, warn in prose | "Meet X" | `Kenalan sama Notula` |
| `bukan_cuma_tapi` | warn | "Not just X but Y" | `Bukan cuma teori, tapi praktik` |
| `satu_tempat_buat` | block | "One place for everything" | `Satu tempat buat semua kerjaan lo` |
| `yang_lo_butuhin` | block in headings, warn in prose | "What you need" | `Yang lo butuhin` |
| `heading_kenapa_x` | block | "Why X?" as a section heading | `Kenapa Notula?` |
| `heading_fragment` | warn | verbless "X, Y." heading | `Prototype, hari yang sama.` |
| `formal_keras` | block, casual only | stiff formal words next to gw/lo | `tersebut`, `merupakan`, `bagi para` |
| `formal_ringan` | warn, casual only | softer formal words next to gw/lo | `melakukan`, `sedang`, `menggunakan` |
| `calque_nempel` | block | "pinned to" | `nempel di bagian yang dimaksud` |
| `calque_dikerjain_ai` | block | "done by AI" | `Laporan mingguan dikerjain AI` |
| `calque_di_mana` | warn | "where" as a connector | `platform di mana pengguna...` |
| `label_colon` | block | slide labels in prose | `Hasilnya: satu file rapi` |
| `imperatif_formal` | block | template imperatives and buttons | `Bayangkan...`, `Pelajari lebih lanjut` |
| `opener_klise` | warn | cliché openers and closers | `Di era digital...`, `Yuk simak` |
| `serapan_hindari` | warn | loanwords that read translated | `seamless`, `unlock`, `journey` |
| `register_campur` | warn, casual only | kamu or Anda mixed into gw/lo | `Gw bantu kamu biar lo bisa` |
| newer rules such as `penghujung_hari` | warn | English idioms translated word for word | `Di penghujung hari, yang penting hasil.` |
| `lo_density` | warn, casual only | "lo" in almost every sentence | `Lo buka. Lo baca. Lo tulis.` |

### Calque lexicon

On top of the rules above, [`idgate/kalke_idiom.json`](../skills/id-voice-gate/scripts/idgate/kalke_idiom.json) holds calques of English idioms, loaded as extra lint rules whose ids start with `kalke_`. Each entry is an English idiom translated word for word: `english` is the source idiom, `pattern` the Indonesian forms to catch, `fix` the intent in natural words, plus `example_bad` and `example_good`.

| Rule | Severity | English | Catches |
| :--- | :--- | :--- | :--- |
| `kalke_my_bet_is` | block | my bet is, I bet | `taruhan gw`, `gw bertaruh kalau` |
| `kalke_skip_lompat` | block | skip (a meal, a meeting) | `melompati sarapan` |
| `kalke_double_down` | block | double down | `gandain komitmen` |
| `kalke_cut_through_noise` | block | cut through the noise | `nembus kebisingan` |
| `kalke_low_hanging_fruit` | block | low-hanging fruit | `buah yang menggantung rendah` |
| `kalke_double_down_luas` | warn | double down | `menggandakan usaha` |
| `kalke_it_pays_off` | warn | it pays off | `usahanya membayar` |

Rules of the lexicon:

- **block** only for forms that a native almost never writes. **warn** for forms that are usually a calque but sometimes fine, so they reach the judge as a hint.
- English terms left in English ("skip", "double down", "new bet") are never in the lexicon. The point is the word-for-word translation, not the English word.
- Some idioms (for example "the stakes are high") are ambiguous in Indonesian, so they have no pattern and are caught by the judge's back-translation test instead.
- The lexicon is a floor, not the whole check. A new metaphor that is not in it is still caught by the judge. When the judge finds a calque often, add its exact form to the lexicon.
- Set `IDGATE_KALKE=0` to run without the lexicon. A custom `--rules` file gets the lexicon too, unless a rule with the same id is already in your file.

Each rule in the file carries its own `why`, `fix`, `example_bad` and `example_good`. The tests check that every `example_bad` triggers its own rule, in `rules.json` and in the lexicon.

## Adding or changing a rule

1. **Put the pattern in the guide first.** The rules are derived from the guide, never the other way round.
2. **Add an object to `rules.json`**: `id`, `pattern` (a Python regex, matched per line), `flags` (`i` for case-insensitive), `scope` (`heading`, `prose` or `any`), `severity` (`block`, `warn`, or a dict per scope), `requires: "casual"` when it is only wrong next to gw/lo, plus `why`, `fix`, `example_bad`, `example_good`. Write dashes as `\\u2014`, never as the character.
3. **Calibrate on human writing.** Run the rule over text that native speakers wrote by hand, for example your own old posts:
   ```bash
   idgate sweep --dir my-hand-written-posts --glob "*.txt" --lint-only
   ```
   A `block` rule should fire on almost none of them. If it fires on natural human writing, make it a `warn` or narrow the regex. (The shipped rules were tested this way. `melakukan` showed up in hand-written posts, so it is a `warn`.)
4. **Add the bad example to `BAD` in [`tests/test_idgate.py`](../tests/test_idgate.py)** and run the tests.

To ship your own rules without forking, point `--rules` or `IDGATE_RULES` at your file.
