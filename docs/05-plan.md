# Build plan

Input: [spec](03-spec.md), [architecture](04-architecture.md), [rules](../qa/business-rules.md). The working rules are in [CONTRIBUTING.md](../CONTRIBUTING.md).

**Goal:** wrong orders per day from 10 to 5 or fewer (spec section 12). The prototype proves the part that can be proved without Zmiron: that messages like theirs become correct drafts and that doubt is flagged.

**Epic:** by 2026-12-26 evening, an examiner runs the prototype in demo mode and performs the 14 checks of spec section 7. Out: everything in spec section 3.

**Feature 1:** as a clerk I open a message and see a draft with the doubtful lines marked, so I check three lines instead of typing ten.
**Feature 2:** as a clerk I correct and approve, and exactly one order goes to Priority.
**Feature 3:** as a clerk I handle a recording the same way as a text.
**Feature 4:** as Yael I see how many messages were received, approved, corrected and sent to manual.

Order: the riskiest unknown first (does the model understand these messages?), and the app starts after every ticket.

Every ticket also has these two lines, not repeated below. **Do not change:** the business rules, and behaviour outside the ticket. **Stop and ask if:** the ticket needs a change to the spec, the rules or the architecture, or costs money beyond the build budget.

**Needed from Oz:** an Anthropic API key typed into `.env` before T-05 (build budget about 12 USD); at least 5 short recordings before T-15, from the scripts of T-03. First decision (2026-12-24): AI voices, so that no real voice is in a public repo. **Changed by Oz on 2026-12-26:** he recorded them himself in WhatsApp, after he was told that the repo is public.

**Deferred to production, on purpose:** the nightly 90-day deletion, backups, personal clerk accounts, the WhatsApp webhook and Priority REST. All data in the prototype is invented, except the voices in the five recordings, which were made for this project.

## Tickets
Listed in build order. The numbers are names, so T-19 and T-20 sit where they are built.

### Before T-01: transcription speed check (part of this plan, not a ticket)
Done; the result and the decision are in "Transcription speed check" below.

### T-01: Start the server with a health check
**Why:** every later ticket needs a running app and a CI gate. **Rule:** none.
**Change:** FastAPI app on 127.0.0.1, SQLite schema from architecture section 3, `/health`; CI runs tests, the secret scan and the forbidden-files check.
**Done when:** `/health` returns 200 with database and mode; a missing database is created at start; CI is green and becomes a required check on `main`; a planted fake key makes the secret scan fail in a test.

### T-02: Generate the catalogue, customers and order history
**Why:** the data is a deliverable, and "כרגיל" needs history. **Rule:** R-06, R-07.
**Change:** a seeded script writes `data/` and loads the database.
**Done when:** at least 150 products with SKU, name, unit, price; 20 customers with 3 months of orders; running twice gives identical files; phones use a range that cannot belong to a person; tests assert the data holds: a customer without tahini in the basket, one with exactly 3 cartons of tahini, exactly one hummus product in both baskets, one customer with fewer than 3 orders, one phone with two branches, inactive products, a kg product, and an alias shared by two products.

### T-03: Write 40 order messages with expected answers
**Why:** the answers must exist before the product runs on them. **Rule:** R-02..R-08, R-12..R-16.
**Change:** `data/messages.json` and `evals/expected.json`, with the expected customer, lines, colours and notes. Messages for recordings are written here as scripts; the audio comes in T-15.
**Done when:** at least 40 messages, in Hebrew slang with typos and nicknames, including 3 or more with Arabic and 3 or more with Russian; every rule listed above has a message; `must_pass` marks ambiguous, unknown-product, inactive-product and instruction-injection cases; a test checks that every expected SKU exists; the file is committed before T-05 starts.

### T-04: Route every model call through one gateway
**Why:** one place for the cap, the cost and demo mode. **Rule:** R-18, R-19.
**Change:** `app/llm.py` with modes `live`, `replay`, `off`; timeout 60 s, one retry, cost log, US inference.
**Done when:** tests with a fake client show: spend at the cap (5.00) makes no call and just below it does; one retry and then a clear failure; `replay` without a recording fails with "no recorded answer"; `off` never calls; every live call is logged with tokens and cost; eval runs count against their own cap of 5 USD per run and not the app's.

### T-05: Turn a message into structured lines
**Why:** the riskiest unknown. **Rule:** R-12, R-13, R-16.
**Change:** the reader prompt and schema, and `evals/run.py --step reader`.
**Done when:** the reader eval on the T-03 messages reports kind, "usual", action, words, quantity and unit separately; every `must_pass` case passes on kind; measured tokens per message replace the estimate in spec section 10 if they differ by more than 20%.

### T-19: Compute the usual basket
**Why:** "כרגיל" and "בלי X" both need it. **Rule:** R-07.
**Change:** a pure function from past orders and the message time to a basket.
**Done when:** both sides are tested: a product in 3 and in 2 of the last 5 orders, an order 90 and 91 days old, 3 and 2 orders in the window, a quantity tie takes the most recent, enough orders but no product three times gives no basket.

### T-06: Find the customer and candidate products
**Why:** the model may only choose from what code offers. **Rule:** R-02, R-03, R-04, R-17.
**Change:** `app/matcher.py`.
**Done when:** tests show 0, 1 and 2 customers for a phone; at most 8 candidates; the expected SKU is among the candidates for at least 95% of the expected lines; a shared alias is not exact; a saved nickname is exact for that customer only; inactive products are returned as inactive; a "remove" line is matched against the basket only.

### T-07: Choose plausible products from the candidates
**Why:** slang and typos need judgement that string matching lacks. **Rule:** R-03, R-04.
**Change:** `app/chooser.py` and its eval step.
**Done when:** a SKU outside the candidates is dropped (test); no call is made when all lines are exact (test); the eval reports SKU accuracy per line; every ambiguous `must_pass` case returns two or more.

### T-08: Build and colour the draft
**Why:** the rules must hold whatever the model says. **Rule:** R-04..R-06, R-08, R-10, R-12..R-14, R-16.
**Change:** `app/rules.py`, pure functions.
**Done when:** both sides of every limit are tested: exactly 3x and above, 2:00 and 2:01 hours, kg 0.5 and 0.25; two plausible products are red, and yellow with a proposal when exactly one was bought in 90 days; a missing quantity is yellow with a usual one and red without; an inactive product is red with suggestions; a different unit is red with an empty quantity; the rest of a mixed message is a note to confirm; "50% הנחה" is a note and changes nothing; "בלי" not in the basket and matching two; tahini absent gives 2 and tahini at 3 gives 5 in yellow with "3 רגיל + 2"; the worst colour wins.

### T-09: Process queued messages in the background
**Why:** the clerk never waits and nothing is lost. **Rule:** R-10, R-12, R-18.
**Change:** inbox, worker, statuses, restart recovery.
**Done when:** the same message id twice gives one draft; a message left in `processing` returns to the queue at start; an exception in any step gives `manual` and the next message still runs; `/health` reports whether the workers are alive; recomputing keeps the draft id and raises the version.

### T-10: Require a clerk login
**Why:** every approval needs a name. **Rule:** R-20.
**Done when:** every route except login, static files and `/health` returns 401 without a session (a test lists all routes); the 5th wrong password in 15 minutes locks that name for 15 minutes while another name still works; a wrong Origin is refused.

### T-11: Show the queue and a coloured draft
**Why:** this is what the clerk learns in ten minutes. **Rule:** R-03..R-09 texts, R-13.
**Done when:** the message is on one side and the draft on the other, right to left; every yellow and red line shows its reason in words, not by colour only; a message containing HTML appears as text (test); a new message can be typed into the form and gets the demo date, which the screen shows; the 60th message in an hour from one clerk is accepted and the 61st refused; an open draft appears within 1 second; checked in a real browser.

### T-12: Let the clerk correct a draft
**Why:** she decides. **Rule:** R-02, R-05, R-09, R-10, R-11.
**Done when:** change product, quantity, remove and add a line, confirm a yellow line or a note, choose a customer; quantity 0 is refused and 1 accepted; choosing a customer computes the draft again and is refused after approval; when that computation fails, the earlier draft is read-only and the server refuses to approve it; a stale version gets 409; every change is in the audit log without the customer's words.

### T-13: Export an approved order once
**Why:** the only door to Priority. **Rule:** R-01, R-09, R-10, R-11.
**Done when:** a red line, an unconfirmed yellow line, an unconfirmed note or an empty order is refused by the server; two approvals at the same moment give one file; a crash between approval and file is finished at the next start; a failed write is retried; the file uses Priority's field names with the clerk and the time, and the same order with and without "50% הנחה" exports the same lines.

### T-14: Remember a nickname for a customer
**Why:** the same doubt should not return every day. **Rule:** R-17.
**Done when:** after a correction the clerk is asked; saving makes the same words green for that customer and changes nothing for another; saving again replaces it; a nickname to an inactive product is ignored.

### T-15: Turn a recording into a draft
**Why:** the client named recordings explicitly. **Rule:** R-15.
**Done when:** a recording up to 3:00 is transcribed and 3:01 goes to manual; an empty transcript goes to manual; 10 MB is accepted and above it refused, as is an unknown file type; the transcript is beside the player; text messages are processed while a recording is being transcribed; at least 5 recordings are in `data/recordings/` (two voices and background noise are preferred, not required, since the change of 2026-12-26 to real voice messages); the README says who made them, that real kitchen recordings will be harder, and that the pilot must test real ones; on the build machine a 30 s recording becomes a draft within 60 seconds and a 60 s one within 90; PyAV is pinned to a version that works.

### T-16: Compare three models on all messages
**Why:** the model choice must rest on scores. **Rule:** spec section 12.
**Done when:** the full eval reports every metric of section 12 for Haiku 5.5, Sonnet 5.6 and Opus 5.6 with cost and time; the cheapest one that meets every target is chosen in D-04, or the gap is written down; 95% of text messages take at most 15 seconds, or the gap is written down.

### T-20: Record the answers for demo mode
**Why:** an examiner without a key must see the real behaviour. **Rule:** none.
**Done when:** recorded answers of the chosen model exist for every sample message, the recorded transcripts, and check 8's chosen customer; the whole set runs with no network; a test fails when a recording is missing; the screen says "מצב הדגמה".

### T-17: Show Yael the daily counts
**Why:** she decides whether the pilot works. **Rule:** none.
**Done when:** received, approved without change, corrected and manual for a chosen day; the four numbers match a hand count in a test.

### T-18: Write the README an examiner can follow
**Why:** a deliverable, and done-check 1. **Rule:** none.
**Done when:** a reviewer who sees only the README installs from a fresh clone, runs demo mode without a key and performs the 14 checks; a person who has not seen the screen handles one order within ten minutes of opening it (Oz or someone he asks); it lists what works, what does not, the assumptions, what is simulated, and every AI tool and service used.

## Transcription speed check
Measured 2026-12-24 on the build machine (i5-10210U, 8 GB RAM with about 1-2 GB free, no GPU), model `ivrit-turbo`, int8, 4 threads, one run each. The audio is a clean computer voice (Windows, Hebrew), so this measures speed and is not an accuracy result.

| Audio | Time to transcribe |
|---|---|
| 12 s | 30 s |
| 29 s | 43 s |
| 60 s | 67 s |

**The gate of D-05 (60 s in at most 40 s) failed.** With default settings a 64 s file did not finish in about 220 s, so T-15 must use the faster settings: beam 1, temperature 0, no timestamps, no conditioning on earlier text.
Recordings of up to about 30 s leave roughly 17 s for the rest of the 60 s target; a full minute does not fit.
Seen in the text: products and numbers were right, but "שק אחד" came out twice as "שכאחד". T-03 gets a message with this error.
faster-whisper 1.2.1 does not open files with PyAV 19.1.0, so T-15 pins a version that works.

Decision by Oz, 2026-12-24: "תמלול במחשב, ותמזג". Local transcription stays, with the targets now in spec section 4.

## Coverage
| Spec done-check | Tickets |
|---|---|
| 1 install and run | T-01, T-20, T-18 |
| 2 client's example | T-02, T-03, T-19, T-08 |
| 3 nickname or typo | T-06, T-07 |
| 4 ambiguous product | T-07, T-08, T-13 |
| 5 unknown product | T-06, T-08 |
| 6 red blocks approval | T-13 |
| 7 double click | T-13 |
| 8 unknown phone | T-06, T-12, T-20 |
| 9 Arabic or Russian | T-03, T-05, T-07 |
| 10 recording | T-15, T-20 |
| 11 not an order | T-05, T-09 |
| 12 no model | T-04, T-09 |
| 13 export content | T-13 |
| 14 tests and scores | T-01, T-16 |

Rules: R-01 T-13; R-02 T-06, T-12; R-03 T-06, T-07; R-04 T-07, T-08; R-05, R-06, R-08 T-08; R-07 T-19; R-09 T-13; R-10 T-08, T-09, T-13; R-11 T-12, T-13; R-12 T-05, T-08, T-09; R-13 T-05, T-08, T-11, T-13; R-14 T-06, T-08; R-15 T-15; R-16 T-05, T-08; R-17 T-06, T-14; R-18 T-04, T-09; R-19 T-04; R-20 T-10.

## If time runs short
Cut in this order, and say so in the README: T-17, T-14, the Opus and Haiku runs of T-16. Never cut T-13, T-20, the reviews or the README.
The build block is 24 hours. Checkpoints: T-08 merged by 2026-12-25 18:00, T-13 merged by 2026-12-26 09:00. Missing either one starts the cuts.
