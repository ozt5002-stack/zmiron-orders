# Sample data

**Everything here is invented.** The business names are odd on purpose. Businesses, agents, products, prices and orders do not describe anyone real. Any likeness to a real business is a coincidence.

| File | What |
|---|---|
| `catalog.csv` | products: SKU, name, category, unit, price in agorot before VAT, active or not, nicknames separated by `;` |
| `customers.csv` | customers: Priority code, name, branch, field agent, phone |
| `orders.csv` | three months of past orders, one row per product, times in UTC |
| `messages.json` | 58 order messages: 53 texts and 5 recordings. For a recording, `text` is the script that was read; the product never sees it. The right answers are in `evals/expected.json` |
| `recorded_answers.json` | Claude Sonnet 5.6's real answers to the sample messages, for demo mode (no key, no network). The key is a hash of the prompt and the input, so a changed prompt needs a new recording: `python -m evals.record`. A test fails when one is missing |
| `recordings/` | five WhatsApp voice messages, recorded for this project by a real person reading our invented scripts. Not real customers, no real details |
| `recorded_transcripts.json` | what the local transcription heard in the sample recordings, by the content of the file |

**In demo mode** a message that you write yourself has no recorded answer, so it goes to "להקלדה ידנית". The same happens when you give one of the sample messages to a customer that is not the right one and the model has to choose among products again.

**Phones:** all start with `+97200000`. An Israeli number has no zero right after the country code, so these cannot ring at anyone.

**Dates:** the sample "today" is 2026-12-24. The history covers the 91 days before it, so the demo gives the same result on any day.

`python -m scripts.make_data` writes the three CSV files again, with the same content every time. The app loads them when it starts with an empty database.
To start over, stop the app and delete `zmiron.db`.

## Customers with a special case
| Code | Why it is there |
|---|---|
| C1001 | no tahini in the usual basket, one hummus product |
| C1002 | 3 cartons of tahini in the usual basket, one hummus product |
| C1001, C1006 | bought no cheese, or two kinds, in 90 days, so "תביאו גבינה" is red with candidates. A customer who bought exactly one kind (such as C1018) gets it proposed in yellow (R-04) |
| C1003, C1004 | one phone for two branches |
| C1021 | only 2 orders, so there is no usual basket yet |
