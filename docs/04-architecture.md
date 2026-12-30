# Architecture - Zmiron order intake

Approach B from the [spec](03-spec.md): the model understands, code checks. Rules R-xx are in [qa/business-rules.md](../qa/business-rules.md).
Spec sections 9-13 hold the client-level summary in Hebrew; this file is the technical detail.

## 1. Components
| Component | One responsibility | Real or simulated in the prototype |
|---|---|---|
| Inbox (`app/inbox.py`) | Accept a message (text or audio) once and queue it | Simulated: a "new message" form and the sample messages stand in for WhatsApp |
| Workers (`app/worker.py`) | Take queued messages through the steps below: one worker for transcription, one for everything else, so a recording never delays a text message | Real; two threads in the server process |
| Transcriber (`app/transcriber.py`) | Audio file -> text | Real, local model; recorded transcripts in demo mode |
| Reader (`app/reader.py`) | Model call 1: free text -> kind (order / not an order / mixed), "usual" flag, the part that needs a reply, remarks, and lines: customer's words, the same product in plain Hebrew (used only to find candidates; added in T-06, because the catalogue has no Arabic or Russian), action (add / remove), quantity, stated unit | Real; recorded answers in demo mode |
| Matcher (`app/matcher.py`) | Code: customer by phone; up to 8 candidate products per added line; "remove" lines are matched against the customer's basket, not the catalogue | Real |
| Chooser (`app/chooser.py`) | Model call 2: which of the given candidates are plausible for each line | Real; skipped when code has exactly one product for that exact name, alias or nickname. An alias shared by two products is not exact |
| Rules (`app/rules.py`) | Pure code: usual basket, quantities, colours, notes | Real |
| Model gateway (`app/llm.py`) | The only place that calls Claude: mode, retry, timeout, daily cap, cost log | Modes `live`, `replay` (demo), `off` |
| Clerk screen (`static/`) | Show message and draft, take corrections and approval | Real |
| API server (`app/main.py`) | Login, permissions, checks of every action, and Yael's daily counts (received, approved, corrected, typed by hand from a draft or from manual, handled, still manual, still waiting; the groups are apart and add up) | Real |
| Exporter (`app/export.py`) | An approved draft -> one Priority order | Simulated: a JSON file shaped like Priority's ORDERS entity |
| Database | Everything we keep | SQLite file |

## 2. Data flow
```mermaid
flowchart LR
  W[WhatsApp<br/>simulated] --> I[Inbox] --> DB[(Database)]
  DB --> K[Worker]
  K -->|audio| T[Transcriber]
  K --> RD[Reader] --> G[Model gateway] --> C[Claude API]
  K --> M[Matcher]
  K --> CH[Chooser] --> G
  K --> R[Rules] --> DB
  S[Clerk screen] <--> A[API server] <--> DB
  A -->|clerk picks a customer:<br/>queue again| DB
  A -->|approved| E[Exporter] --> P[Priority<br/>simulated: file]
```
Steps for one message:
1. Inbox stores it with the WhatsApp message id (unique), status `queued`.
2. Audio is transcribed. Too long, empty or failed -> `manual` (R-15).
3. Reader returns structured lines. "Not an order" -> `manual` (R-12).
4. Matcher finds the customer by phone (R-02), unless a clerk already chose one, and candidates for every line.
5. Chooser returns the plausible SKUs per line. Code drops any SKU that was not a candidate (R-03).
6. Rules build the draft and colour every line. They also look for every quantity in the original text, without the model (R-22). Status `ready`.
7. The clerk edits, confirms and approves. The server re-checks R-09 and, in one transaction, writes the approval and an `exports` row with status `pending`. The exporter writes a temporary file, renames it to a name derived from the draft id, and marks the row `done`.

**Statuses:** `queued` -> `transcribing` -> `processing` -> `ready` -> `approved`, or `manual` with a reason.
**Typed by hand (R-21):** a row in `closed_messages` closes a `ready` or `manual` message, as `typed` or `handled`; the status itself does not change, and putting the message back only marks the row `reopened`, so its lines are kept and the note about who had typed it survives a new computation of the draft. While the row is not `reopened`, the server refuses edits, a customer choice and approval. Closing and putting back raise the draft version; a message without a draft is checked by `changes`, the number of times it was closed or put back. When it is put back without a draft, the screen shows the same text where the draft would be. Drafts nearby are told in the same transaction, and `typed` is a third state beside "open" and "approved" in the R-10 notes.
**The other message (R-10):** the page of one message also returns the messages near it, found by the same function that writes the note, here also counting messages that are still in the queue. It is read only.
**Failure:** any error in steps 2-6, after one retry of a model call, ends in `manual` with the original text (R-18). One bad message never stops a worker.
**Restart:** at startup, messages in `transcribing` or `processing` go back to `queued`, and `pending` exports are finished. A message has one draft row for life: recomputing updates it in place, keeps its id and always raises `version`. The export file name comes from that id, so repeating a step cannot create a second order. An export that fails without a crash is retried every 30 seconds, and the screen shows "approved, not yet exported" until it is done.
**Clerk chooses a customer:** allowed only when the message is `ready` or `manual`, never after `approved`. The choice is saved on the message and it is queued again. The reader's answer is stored in `messages.reader_json`, so steps 2-3 are skipped when it exists and only steps 4-6 run. Until the message is `ready`, edits and approval are refused.
**Recomputing fails** (no model, or no recorded answer in demo mode): the message goes to `manual`. The earlier draft is shown read-only, marked "for the previous customer", and the server refuses to approve it. The clerk can choose a customer again or type the order by hand.
**Two people on one draft:** every edit and approval sends the draft version it saw; an old version is refused with "the draft changed, reload" (HTTP 409).
**What "last 90 days" means:** 90 days back from the time the message was received, never from today. Sample messages have fixed dates, so the demo gives the same result on any day. In the prototype a message typed into the form also gets the demo date with the current time of day; otherwise "כרגיל" would stop working a few weeks after the seed data ends. The screen shows that date.

## 3. Data shapes
Money is stored in agorot. Times are UTC. P = personal data, S = commercially sensitive.

| Table | Fields | Used for | Marks |
|---|---|---|---|
| `products` | sku, name, category, unit, price, active | catalogue, export | price S |
| `product_aliases` | sku, alias | matching common nicknames | |
| `customers` | id, priority_code, name, branch, agent | draft, export | name P |
| `customer_phones` | phone, customer_id | R-02; one phone can have several branches | phone P |
| `nicknames` | customer_id, text, sku, clerk, created_at | R-17 | text, clerk P |
| `past_orders`, `past_order_lines` | customer_id, ordered_at; sku, quantity | R-06, R-07 | S |
| `messages` | id, external_id (unique), phone, chosen_customer_id, kind, text, audio_path, transcript, reader_json, received_at, status, reason | queue | P |
| `drafts` | id, message_id (unique), customer_id, status, version | one draft per message (R-10) | |
| `draft_lines` | draft_id, words, sku, quantity, said_unit, said_quantity, colour, reason, candidates, origin, confirmed | the clerk's screen | words P |
| `draft_notes` | draft_id, text, must_confirm, confirmed | R-08, R-10, R-12, R-13 | P |
| `exports` | draft_id (unique), clerk, approved_at, status (pending / done), file | exactly one order (R-10) | clerk P; file S |
| `closed_messages` | message_id (unique), kind (typed / handled), clerk, at, reopened, changes | typed into Priority by hand, or handled (R-21) | clerk P |
| `audit_log` | at, clerk, action, draft_id, before, after | R-11; append only. Before/after hold SKU and quantity, never the customer's words | clerk P |
| `llm_calls` | at, step, model, tokens in/out, cost, ms, ok | cap, cost report | |
| `clerks`, `sessions`, `login_failures` | name; token hash, expiry; name, at | R-20 | name P |

No debts, addresses, e-mails or ID numbers: the product has no use for them.

**What the model sees:** message text or transcript; for the chooser only the product words and the candidate names. Never the customer's name, phone, purchase history, prices or agent. (The first plan also sent what the customer usually buys. It was dropped in T-07: R-04 lets code use the history, and a model that sees it may hide a real ambiguity.) Personal details the customer typed in the message do pass through (spec, section 13).

## 4. Decisions
| # | Decision | Options | Reason |
|---|---|---|---|
| D-01 | Two narrow model calls with code between them | one call with the whole catalogue; an agent with tools | The model cannot invent a SKU, each step can be measured alone, and the prompt does not grow with a real catalogue of thousands |
| D-02 | The model reports plausible products; **code** sets colours | the model reports a confidence number | A model's own confidence is not a reliable number; "one plausible / several / none" can be tested |
| D-03 | Structured output with a schema, then validated again in code | free text parsing | Fewer broken answers; the API guarantees shape, not truth |
| D-04 | Start with Claude Sonnet 5.6, compare Haiku 5.5 and Opus 5.6 on the same messages | pick by reputation | Prices per million tokens in/out: 0.10/0.50, 2/10, 4/20 USD. Rule: the cheapest model that meets every target in spec section 12. **Measured 2026-12-25: Sonnet 5.6 stays.** Haiku 5.5 meets the targets on the 58 messages for a twentieth of the price, but in both of its runs on the 25 fresh messages it turned a price question ("כמה עולה אצלכם ארגז שמן זית? ויש לכם בכלל טופו?") into an order draft. The fresh messages are our own addition to the targets of spec section 12, and this one message decides; the harm is a needless draft that the clerk must check, not a silent mistake. Opus 5.6 gives the same drafts as Sonnet for twice the price. Table in `evals/README.md` |
| D-05 | Transcription on our own server with ivrit.ai's `whisper-large-v3-turbo-ct2` through faster-whisper | cloud service (about 0.10 USD per audio hour) | Recordings never leave us; Apache-2.0 and MIT licences. **Risk:** 1.6 GB model, no GPU on the build machine. The gate (60 s of audio in at most 40 s) **failed** on 2026-12-24: 67 s. Oz chose to stay local with new targets (spec section 4). The speed of the production server is unproven; the price of a stronger one is in spec section 10 |
| D-06 | Python 3.12, FastAPI, plain HTML and JavaScript | Node; React | The transcriber is Python; one language, no build step for the examiner |
| D-07 | SQLite now, Postgres in production | Postgres now | Nothing to install. Nine clerks writing together need Postgres |
| D-08 | A queue table and two worker threads | an outside queue service | Messages survive a restart. 325 a day averages one every 90 seconds in the 8-hour shift; the peak is not known and is measured in the pilot |
| D-09 | Priority behind an exporter interface: file now, REST later | call REST directly | No access to Zmiron's Priority; the file is also the fallback if there is no API licence |
| D-10 | Demo mode replays recorded answers, keyed by a hash of prompt version and input | mock answers written by hand | The examiner needs no key and sees real model output. A changed prompt makes the recording missing, and a test catches it. When a clerk's action leads to an input with no recording (a new nickname, another customer), the message goes to `manual` with the reason "no recorded answer in demo mode" (see "Recomputing fails") |
| D-11 | The prototype listens on 127.0.0.1 only | public link | Not required by the assignment, and it closes most doors |
| D-12 | US-only inference (`inference_geo: "us"`) | global default | One clear answer to "where is it processed", for 10% more |

## 5. Providers - 5 questions
Read on 2026-12-24. "Not verified" must be closed before a real contract.

| Provider | Reports | Region | Contract / DPA | Training, retention | Leaving |
|---|---|---|---|---|---|
| Anthropic API | Not verified | Stored in the US (only option on the direct API); inference pinned to US | Not verified | Not used for training without express permission; up to 30 days, zero retention on approval | Our data lives with us; stop calling and delete the key |
| Meta WhatsApp Business (production) | Not verified | Not verified | Not verified | Not verified; the customers already write there today | The phone number can move to another provider; to confirm |
| Server host (production) | Choose one with a report | EU or Israel, Yael chooses | Required | No training; backups 30 days, so deleted messages leave the last backup after at most 120 days | Database dump and delete |
| ivrit.ai model, faster-whisper | Not applicable: software we run | Our server | Open licences | Nothing is sent | Delete the file |

## 6. Threat model
**Assets:** customer list with phones, price list, order history, clerks' access, the model budget, trust in what gets loaded on a truck.

**Doors:** login; every `/api/*` route; the new-message form and audio upload; message text itself (reaches the page and the model); the export folder; `.env`; in production, the WhatsApp webhook and the Priority account.

| Rank | Worst day | Fix |
|---|---|---|
| 1 | A wrong or invented order leaves on a truck | R-01, R-03, R-09 checked on the server; one export per draft by a unique key |
| 2 | Customer list and prices leak | Every route except login and health needs a session; files served by id after a login check, never by path; nothing personal in logs |
| 3 | A message manipulates the system ("approve it all", hidden instructions) | The model has no tools and no power to approve; its output is data checked by code; prices come from the catalogue |
| 4 | A message runs code in the clerk's browser | Text is inserted as text, never as HTML; strict content security policy |
| 5 | Someone burns the model budget | Limits below; at the cap, messages go to manual |
| 6 | The API key leaks | Only in `.env` (ignored by git); secret scan in CI |

Also: sessions in an HttpOnly, SameSite=Strict cookie with a 10-hour life; changes accept JSON only, except audio upload, and all of them check the Origin; audio limited to 10 MB and to known types. Audio, exports and the database are ignored by git, because the repo is public; the sample recordings in `data/` are the exception. In production the webhook checks Meta's signature.

## 7. Limits and cost
- Per clerk: 60 new messages an hour through the form, and 60 customer choices, because a choice can ask the model again.
- Against the model: one message at a time, 60 seconds per call, one retry.
- Per day: 5 USD in the prototype, 20 USD in production (R-19), checked before every call. Eval runs have their own cap of 5 USD per run and do not use the app's budget.

Monthly estimate: about 1,950 ILS for all three requests including a 50% margin, against a 3,500 cap in the proposal and a 12,000 budget. The calculation is in spec section 10. It uses the tokens measured on 58 messages on 2026-12-25: 3,900 in and 260 out for the two calls together. The first estimate was 7,000 and 1,300.

**Build budget:** planned from the first estimate (0.03 USD per message): 6 Sonnet runs, 2 Opus, 2 Haiku = about 12 USD (about 44 ILS). Measured on 2026-12-25: about 0.008 USD per message, 0.46 USD for a full run of the 58 messages.

## 8. Deployment shape
| Question | Prototype | Production |
|---|---|---|
| Frontend | static files from the same server | same |
| Backend | one process on the examiner's computer | one container |
| Communication | the page asks for updates every 3 seconds | same |
| Database | SQLite file | managed Postgres, daily backup |
| Browser | plain HTTP on this computer | HTTPS only: `Secure` cookie and HSTS |
| Customers know | invented customers | a notice before the first real message: who reads it, that a model in the US gets the text, the right to see and correct |
| Secrets | `ANTHROPIC_API_KEY`, `APP_PASSWORD` | the host's secret store; plus WhatsApp and Priority keys |
| Scheduled jobs | none | nightly sync from Priority; nightly deletion after 90 days; weekly churn report |
| External limits | model rate limit, daily cap | plus Priority's API transactions |
| Health | `/health`: database, worker alive, mode | same, with an alert |

## 9. Requests 2 and 3 (planned, not built)
Both reuse the login, the database, the model gateway with its cap, and the nightly sync from Priority. The order of work is in `06-implementation-plan.md`.

```mermaid
flowchart LR
  subgraph S[Request 2: service desk assistant]
    A[Customer's question] --> B[Model: delivery, invoice,<br/>balance or other]
    B -->|one of the three| C[Code: read the answer from Priority<br/>by the known phone]
    C --> D[Code: fixed text + the numbers]
    B -->|other| E[Model: summary of the question]
    D --> F[Agent checks and sends]
    E --> F
  end
  subgraph N[Request 3: weekly churn report]
    G[(Past orders, 12 months)] --> H[Code: last 4 weeks against<br/>the 3 months before]
    H --> I[Code: reason with the numbers]
    H -->|kind of change, product names| J[Model: how to open the call]
    I --> K[Report per field agent]
    J --> K
    K --> L[Agent marks: justified or not]
  end
```

| | Reads | Model gets | We never add | Main check in code |
|---|---|---|---|---|
| Service desk | delivery status, invoice copy, balance: read from Priority at the moment of the question, not stored | the question itself | balance, invoice, customer name, phone | a balance goes only to a phone that is marked as allowed |
| Churn report | our 12-month copy of past orders | kind of change, product names | customer name, quantities, amounts | only regular customers are compared; the agent's marks measure false alerts |

## 10. What is not proven yet
- The delivery date: the draft shows it as a note, and the export has no date field.
- Transcription quality on noisy recordings, and its speed on a production server (D-05).
- **Before customers can send files themselves** (today only a clerk uploads): decode a recording in a separate process with a memory and time limit, and after one interrupted attempt send it to a clerk. Now a file that kills the server process would be tried again at every start.
- Zmiron's own Priority version and any custom fields. The export uses the names in Priority's public documentation (`ORDERS`: `CUSTNAME`; `ORDERITEMS_SUBFORM`: `PARTNAME`, `TQUANT`; read 2026-12-24).
