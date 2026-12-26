# Evals

`expected.json` holds the right answer for every message in `data/messages.json`. It was written before the product ran on any message. It changes only in its own commit, with the reason.

| Field | Meaning |
|---|---|
| `customer` | Priority code when the phone maps to one customer, else `null` |
| `then_choose` | the customer the clerk picks when `customer` is `null`; lines are the answer after that choice |
| `message_kind` | `order`, `mixed` (order plus something else) or `not_order` |
| `status`, `reason` | `ready` for a draft, `manual` when there is none, and why |
| `usual` | the customer asked for the usual basket. |
| `basket_lines` | the rest of the usual basket after `remove`, without the products that `lines` already shows |
| `remove` | what "בלי" did: `removed`, `not_in_basket`, or `several` (matches two or more, nothing removed) |
| `lines` | products named in the message. `said_quantity` and `said_unit` are the customer's, `quantity` is what the draft must show (`null` when the clerk has to type it) |
| `why` | the reason for a colour that is not green |
| `candidates` | products the clerk must be offered |
| `inactive_sku`, `suggest_category` | the inactive product that was asked for, and the category of the active suggestions (R-14) |
| `notes` | `confirm: ...` blocks approval until ticked; `customer note` is information only |
| `must_pass` | one failure here fails the whole eval |

## Running the reader eval
`python -m evals.run` scores the 58 messages; `python -m evals.run --set fresh` scores 25 more. Both call Claude and cost about 0.4 and 0.2 USD. Results are saved in `evals/results/`.

- **Fresh set:** an independent reviewer agent (also Claude) wrote these messages and answers before opening the prompt. They were first run after the prompt was final. If the prompt is changed because of them, they stop being a blind test, and this file must say so.
- **What is compared:** product words must be the same, apart from a leading ה or של. A lost line also fails action, quantity and unit. `note_kept` checks that a question or an instruction reaches the clerk; `keep` in the answer key lists words that it must contain.
- **Token counts** are averages of successful calls. A failed call has no known count, so it is reported apart.
- **Limit:** all messages are invented by an AI. The scores show direction and do not prove how it will do on Zmiron's real messages; the pilot does that.

| Run, 2026-12-25, Sonnet 5.6, low effort | Main (58) | Fresh (25), first run |
|---|---|---|
| Kind | 58/58 | 25/25 |
| Product words | 108/109 | 50/50 |
| Quantity | 103/103 | 44/44 |
| Unit | 102/103 | 44/44 |
| Must-pass, kind | 16/16 | 10/10 |

Misses in the main set: in m12 "פחיות" stayed in the product words and the unit is empty, which is a real mistake. In m47 the reader took "בקבוקי" as the unit, as the prompt asks; the answer key is stricter.

**The main set is not blind.** The same author wrote the messages and the prompt, and one prompt rule ("a unit without a number is 1") was added after an early run missed m13. The early result files, scored with an older and softer score, were not kept. `keep` was added to six rows of the answer key together with the score change; no answer was changed.

**After T-06** the reader also returns the product in plain Hebrew, so that code can find Arabic and Russian words in the catalogue, and "pack size" was added to the prompt because of m48. Same day, same model:

| | Main (58) | Fresh (25), no longer a first run |
|---|---|---|
| Kind; must-pass | 58/58; 16/16 | 25/25; 10/10 |
| Product words | 107/109 | 49/50 |
| Quantity; unit | 103/103; 103/103 | 44/44; 44/44 |
| The right product is among those that code offers | 101/101 | not measured, no SKUs in this set |

Before the Hebrew name was added, code offered the right product for no Arabic line and for one Russian line of six. The three wording misses are a container word (m12, m47) and a missing Arabic article (f10).

## Running the chooser eval
`python -m evals.run --step chooser` starts from the latest saved reader answers and costs about 0.05 USD. Connections that drop are charged a guess on top: up to 0.06 USD in one run that day. 2026-12-25, Sonnet 5.6, low effort, 12 of 58 messages needed a call:

| Check | Result |
|---|---|
| Exactly the right products | 101/103 |
| Two or more when the answer key says "unclear" | 8/8 |
| Nothing for a product that is not in the catalogue | 2/2 |
| Never one wrong product | 103/103 |
| When products are named, a right one is among them | 101/101 |
| Must-pass lines | 20/20 |

Both misses offer the can and the bottle of cola where the customer named one of them (m12, m47). The first run (its file was not kept) had four more, all in Arabic and Russian: "بصل" offered two kinds of onion although "בצל" is one product in the catalogue. Now code takes the catalogue's own meaning of the Hebrew name when the model agrees that it fits and every other product it named is a kind of the same thing. This change was made because of these messages, so the score on them is not a blind test.

## Scoring the drafts
`python -m evals.draft` builds every draft from the latest saved model answers and compares it with the answer key. It is free, and a test runs it. 2026-12-25, 58 messages, 145 expected lines:

| Check (target in spec section 12) | Result |
|---|---|
| Product (90%) | 102/103 |
| Quantity (95%) | 102/103 |
| Colour | 103/103 |
| Silent mistakes: green and wrong, lost or invented (at most 2%) | 0 of 145 |
| Needless flags (at most 20%) | 0 of 76 green lines |
| Must-pass messages (100%) | 16/16 |

The note about another message (R-10) is computed from the times, not taken from the key. An unknown phone is judged alone: once a clerk chooses customer 2 for m06, it does get that note, because m02 came from the same customer.

The one difference is m47, "2 בקבוקי קולה": red as it should be, but with a choice between the can and the bottle. The customer of the answer key is used, as if the clerk had already chosen one where the phone is unknown. The same author wrote the messages, the rules and the answer key, so this shows that the code follows the rules and not how it will do on real messages.

## Three models
`python -m evals.compare` puts the saved runs of three models beside the targets of spec section 12; it is free. A test fails if the model in use is not the cheapest one that meets every target (D-04). All runs 2026-12-25, low effort:

| Check (target) | Haiku 5.5 | Sonnet 5.6 | Opus 5.6 |
|---|---|---|---|
| Product (at least 90%) | 100/103 | 102/103 | 102/103 |
| Quantity (at least 95%) | 101/103 | 102/103 | 102/103 |
| Silent mistakes (at most 2%) | 0 of 145 | 0 of 145 | 0 of 145 |
| Needless flags (at most 20%) | 5 of 76 | 0 of 76 | 0 of 76 |
| Must-pass messages (100%) | 16/16 | 16/16 | 16/16 |
| Must-pass, 25 fresh messages, first step only (100%) | **9/10** | 10/10 | 10/10 |
| Seconds for 95% of messages (at most 15) | 4.7 | 4.3 | 4.0 |
| USD per 1,000 messages | 0.38 | 7.97 | 15.25 |

**Sonnet stays.** Haiku is about 20 times cheaper and misses one thing, twice in two runs: f07 asks what a crate of olive oil costs and whether there is tofu, and Haiku makes it an order with a question. The clerk would get a needless draft in which every line must be checked, not a silent mistake. On the 58 messages alone, which is what spec section 12 asks for, Haiku passes too: the fresh messages are our own stricter addition, and this one message decides.

**Read with care:** the prompt was tuned with Sonnet, so the other two had no fair chance to be tuned. The 58-message numbers come from one full run per model. On the fresh messages Haiku and Sonnet ran twice (Sonnet's second run was after a small change of the prompt) and Opus once. So a difference of one or two lines may be chance. "Seconds" is the waiting time for Claude with six messages at once; it leaves out the queue. If the price ever matters, tuning Haiku is the first thing to try.

## The five recordings
Added on 2026-12-26: WhatsApp voice messages of 4 to 10 seconds, read from the scripts in `data/messages.json`. The tables above use the scripts. Here the product got only what the local transcription heard:

| Message | Product words heard differently | Draft against the answer key |
|---|---|---|
| r01 | "תחינה" for "טחינה" | the same |
| r02 | "בצר סגור" for "בצל סגול" | right product and quantity; yellow where the key is green |
| r03 | "מוצר אלה" for "מוצרלה", "אורגן הוא" for "אורגנו" | the same |
| r04 | nothing that matters | the same: not an order |
| r05 | "קבבה" for "קבב" | the same |

All 11 products that were named, or left open where the script is unclear, are right, and nothing is green and wrong. Five short messages are an example and not a measurement. `tests/test_demo_mode.py` checks them on every change.
