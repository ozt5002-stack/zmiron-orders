# QA report - Zmiron order intake

Run: 2026-12-25 · Commit: a9f5559 (main) · By: qa-agent · Browser run: built-in browser, screenshots in qa/screenshots/

## Summary
Rules checked: 20/20 · Check rows run: 77 · Tickets: 9 (critical 0, high 0, normal 2, low 7) · Questions for the owner: 4

These were all the rules on that date. R-21 (typed by hand) was added on 2026-12-29 and R-22 (a quantity that is not in the message) on 2026-12-30. They are not in this report: `tests/test_closing.py` and `tests/test_quantities.py` check them, and their code was reviewed in PRs #65 and #73.

## Coverage
How: H = HTTP on the running app in replay mode. S = screen. F = the real functions with my own customers, history and a fake model answer or fake client, because the recorded messages cannot reach the limit. The agent's scripts were temporary and are not in the repo.

The table was written after the runs, not before them as the agent's step 2 asks.

| Rule | Check (value) | Expected | Actual | Result | How |
|---|---|---|---|---|---|
| R-01 | All-green m04, before a click | no file | no file until approve | pass | H |
| R-01 | Search for an auto-approve setting | none | none in settings or API | pass | code |
| R-02 | Known phone / unknown phone | set / red | C1002 / "צריך לבחור לקוח" | pass | H |
| R-02 | Phone with 2 branches (m05) | red, choose | red, both branches offered | pass | H+S |
| R-02 | Choose branch Y, then X | basket computed again | sweet potato 6, then carrot 4 | pass | F |
| R-02 | 0..., 972..., spaces and dashes | same customer | same customer | pass | H |
| R-02 | 00972... | same customer | unknown | QA-006 | H+S |
| R-03 | No candidate (wasabi, m21) | red, words shown | red "לא נמצא בקטלוג" | pass | H+F |
| R-03 | Model names SKUs that were not offered | dropped | dropped | pass | F |
| R-03 | Clerk sends an unknown SKU | refused | 422 | pass | F |
| R-04 | Cheese, 0 bought / 2 bought | red | red with 8 candidates | pass | F |
| R-04 | Cheese, 1 bought | yellow, proposed | yellow | pass | F |
| R-05 | Crate 0, -1, 0.5, 1.0001 | red | red | pass | F |
| R-05 | Crate 1, 2 | OK | green | pass | F |
| R-05 | Kg 0, 0.25, 0.75 | red | red | pass | F |
| R-05 | Kg 0.5, 1.5 | OK | green | pass | F |
| R-05 | Clerk: 0, -1, 0.5, 1.5, text for a crate | refused | 422 | pass | H |
| R-05 | Clerk: kg 0.25 / 0.5 | refused / OK | 422 / saved | pass | F |
| R-05 | Missing quantity, usual exists / not | yellow / red | m36 yellow, m37 red | pass | H |
| R-06 | Largest 3: order 9 / 10 | no flag / yellow | green / yellow | pass | F |
| R-06 | Largest 4 kg: 12 / 12.5 | no flag / yellow | green / yellow | pass | F |
| R-06 | Clerk types 9 / 10 | no flag / yellow | green / yellow | pass | F |
| R-06 | Last order 90 days / 90 days + 1 s | known / "new" | green / yellow "חדש" | pass | F |
| R-07 | 3 of 5 / 2 of 5 | in / out | in / out | pass | F |
| R-07 | 2 orders / 3 orders | manual / basket | manual / basket | pass | F |
| R-07 | 4 orders, 3 and 2 appearances | in / out | in / out | pass | F |
| R-07 | 5 orders, nothing 3 times | manual | manual | pass | F |
| R-07 | Third appearance in the 6th order | out | out | pass | F |
| R-07 | Tie 9,7,9,7 and all different | most recent | 9, and newest 2 | pass | F |
| R-07 | Third order 90 days / 90 days + 1 s | in / out | basket / manual | pass | F |
| R-08 | "בלי" one product in the basket | removed | removed, with a note | pass | F |
| R-08 | "בלי" a product not in the basket | note to confirm | note, approval blocked | pass | F |
| R-08 | "בלי בצל" with 2 onions | none removed, both yellow | both yellow | pass | F |
| R-08 | Usual 3 + 2 | 5 yellow "3 רגיל + 2" | same | pass | F+H |
| R-08 | Usual 3 + 6 / + 7 | sum 9 / 10 checked against 3x | no extra flag / "כמות חריגה" | pass | F |
| R-08 | "רק X" (m19, m46) | no basket | only what was named | pass | H |
| R-09 | Approve: red, yellow, note, no customer | refused by the server | 422 for each | pass | H |
| R-09 | Approve with 0 lines | refused | 422 "אין שורות בהזמנה" | pass | F |
| R-09 | Approve an old version | refused | 409 | pass | F |
| R-10 | Same message id twice | 1 message, 1 draft | 1 and 1 | pass | F |
| R-10 | 5 (HTTP) and 8 (threads) approvals at once | 1 export | one OK, others 409, 1 file | pass | H+F |
| R-10 | Real double click on approve | 1 file | 1 file | pass | S |
| R-10 | Gap 0, 1:59:59, 2:00:00 | note on both | note on both | pass | F |
| R-10 | Gap 2:00:01, 2:01 | no note | no note | pass | F |
| R-10 | First already exported | note on the second only, says so | same | pass | F |
| R-11 | Change, add, remove, confirm, choose, remember, approve | who, when, before, after | all logged | pass | F |
| R-11 | UPDATE, DELETE, REPLACE on the log | refused | "append only" | pass | F |
| R-12 | Not an order (m25, m26) | manual with the reason | same, no draft | pass | H |
| R-12 | Mixed (m27); mixed without reply text | note to confirm | note, approval blocked | pass | H+F |
| R-13 | m28, m29: approve, 50%, prices to 0 | note, no effect | note, not approved, no price in the file | pass | H |
| R-14 | Inactive in a message / in the basket | red with suggestions | red, 8 of the same category | pass | F+H |
| R-14 | Clerk picks an inactive product | refused | 422 | pass | F |
| R-15 | WAV 0 s, 1 s, 2:59, 3:00 | 0 fails, others OK | same | pass | F |
| R-15 | WAV 3:00.5, 3:01, 6:40, broken file | manual | refused, goes to manual | pass | F |
| R-15 | 10 MB / 10 MB + 1 byte | OK / refused | 200 / 413 | pass | H |
| R-15 | Transcript with 20 against largest 3 | yellow, like text | yellow | pass | F |
| R-16 | Sack product: sack, no unit | no flag | green | pass | F |
| R-16 | Sack product: crate, kg, piece, other | red, empty | red, empty | pass | F |
| R-16 | 2 bottles of cola / 3 bunches of parsley | red / 3 | red / green 3 | pass | F+H |
| R-16 | Original words shown (m53) | "5 קילו" shown | only in the message bubble | QA-009 | H+S |
| R-17 | Saved, used, other customer | only this customer | same | pass | F |
| R-17 | Saved again with another product | replaced | replaced | pass | F |
| R-17 | Nickname to an inactive product | ignored | ignored | pass | F |
| R-18 | Timeout twice, 500 twice, broken JSON twice | 1 retry, then manual, text kept | 2 calls, manual | pass | F |
| R-18 | Failure, then a good answer | draft | draft | pass | F |
| R-18 | LLM_MODE=off, text and recording | manual, text kept | same | pass | H |
| R-19 | Spent 4.9999 / 5.0 / 5.0001 of 5 | call / no / no | 1 / 0 / 0 calls | pass | F |
| R-19 | Spent 19.99 / 20 of 20 | call / no | 1 / 0 calls | pass | F |
| R-19 | Spend at 23:59:59, now 00:00:00 Israel time | new day | call allowed | pass | F |
| R-20 | No session, 6 addresses | refused | 401 for each | pass | H |
| R-20 | 5th / 6th wrong password | wrong / locked | 401 / 429 | pass | H |
| R-20 | Right password while locked; other name | locked; open | 429; 200 | pass | H |
| R-20 | 14:59 / 15:00 after the 5th | locked / open | locked / open | pass | F |
| R-20 | 5 wrong in 15:00 / 15:01 | locked / not | locked / not | pass | F |
| R-20 | Name in the log and in the file | there | there | pass | H |
| none | Line with words not in the message | yellow | yellow | pass | F |
| none | Line with empty words | not green | green | QA-001 | F |

## UX checklist
See ux-checklist.md: 4 pass, 4 with tickets.

## Tickets
| Id | Title | Rule | Severity | agent_ready | Status |
|---|---|---|---|---|---|
| QA-001 | A line that the model returns with empty words is green, with no warning | none | normal | no | closed |
| QA-002 | "הסרה" deletes an order line in one click, with no question, message or undo | UX U-04 | normal | no | closed |
| QA-003 | A bad phone or a too large quantity gives only "משהו בפרטים לא תקין" | UX U-02 | low | yes | closed |
| QA-004 | An old error stays on the edit form beside the new one, and they contradict | UX U-02 | low | yes | closed |
| QA-005 | The product and quantity fields of a line have no visible label | UX U-03 | low | yes | closed |
| QA-006 | A phone typed as 00972... is not recognised as the customer | R-02 | low | yes | closed |
| QA-007 | When the session ends, the "הודעה חדשה" window covers the login screen | UX U-02 | low | yes | closed |
| QA-008 | A line keeps "המוצר מופיע פעמיים" after the second line is gone | UX U-05 | low | yes | closed |
| QA-009 | "Unit differs" line says "כמות חסרה" and does not show the quantity the customer wrote | R-16 | low | no | closed |

## Not reproduced
None.

## Seen, not a ticket
- "אולי:" beside "new to this customer" can offer unrelated products: for tahini (m01) it offers cumin, coffee and black pepper. One click changes the product. No rule says what may be offered.
- "יש הודעה נוספת מהלקוח" does not say which message or when, so the clerk searches the queue. The text is the one in R-10.

## Not checked
- The live model, and so how well it reads new messages (no API calls allowed). Everything about the model used recorded or fake answers.
- The quality of transcription, and the Whisper model itself. Length limits were checked with WAV files only.
- The real 60 seconds: the limit is passed to the client as 60, and the timeout itself was simulated.
- 15 minutes of lock were checked with a given clock, not by waiting.
- A real phone and a real clerk. A real Priority system.
- The project's own test suite was not run; no result here depends on it.

## Questions for the owner
1. QA-001: should a line whose words are empty or not in the message be yellow or red? No rule covers it.
2. QA-002: undo, a question before removing, or a crossed-out line?
3. QA-009: is the message bubble enough for "the original words shown" (R-16)?
4. R-08: "כרגיל ותוסיף 2 גבינה" with two cheeses in the basket. After the clerk picks one of them, the draft has two lines of it (2 yellow "מופיע פעמיים", and the usual 2 green) and not one line "2 רגיל + 2". The total is right. Is that acceptable?

## After the fixes (PR #54, 2026-12-25)
All nine tickets were re-checked by the QA agent and closed. The re-check found two more:
- **N1, normal, fixed:** an order could be approved while the screen still asked whether to remove a line. Approval now waits for the answer. Checked in a browser by the builder; no automatic test, the project has none for the page itself.
- **N2, low, open:** when one of three lines of a product is removed, "כמות חריגה" can stay although it is no longer needed. The clerk is asked once too often; nothing passes unasked.
