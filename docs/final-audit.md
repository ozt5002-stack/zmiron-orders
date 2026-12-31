# Final audit

Run in the night of 2026-12-26 to 27 against the assignment, `CONTRIBUTING.md` and the spec. An independent examiner agent read the whole submission on 2026-12-25; its ten findings were fixed in PR #56. OK = checked; GAP = stated openly.

## Deliverables
| Asked for | Where | Result |
|---|---|---|
| Full spec in the class structure, with architecture, models and tools, monthly cost, risks, privacy, measurement | `docs/03-spec.md` (sections 1-7 are the class structure, 9-13 the rest), `docs/04-architecture.md` | OK |
| Working prototype, one request end to end | this repo: request 1, written and recorded | OK |
| README: run, works, does not work, assumptions, AI tools | `README.md` | OK |
| 90-day plan for all three requests, and what the client provides at each stage | `docs/06-implementation-plan.md` | OK |
| Demo video, up to 5 minutes | file, 2:32, ready (replaced the 3:30 film on 2026-12-31); Oz hands it in on the personal page | OK |
| 150 products, 20 customers with three months of orders, 40 messages | 167, 21, 58 (5 of them voice) in `data/` | OK |

## The client's constraints
| Constraint | Evidence | Result |
|---|---|---|
| Priority stays | export file with Priority's field names; no API access, so not tried on a real system | OK in the prototype |
| A person approves every order | R-01, R-09: checked on the server, tests, QA report | OK |
| At most 12,000 ILS a month | 9,000 at most: 5,500 maintenance and up to 3,500 tools. Estimate for tools: 1,950; 2,870 with a stronger server | OK |
| Learned in ten minutes | no person who is new to the screen has tried it | **GAP** (#28) |
| Spoken Hebrew, typos, nicknames, Arabic, Russian | 102 of 103 products right, 0 silent mistakes in 145 lines, on messages that we wrote | OK, to be proved in the pilot |
| Private data does not reach a service that trains on it; where it is kept | spec section 13, `docs/database-definition.md`. Contracts are signed before real data | OK |

## Process
| Check | Result |
|---|---|
| Spec and architecture were merged before the first code branch | OK: PRs #6 and #7 before #29 |
| Nothing was pushed straight to `main` | OK: `git log --first-parent --no-merges` after the first commit is empty |
| Every PR has an independent review comment | OK, #5 to #59 |
| CI is green on `main`; no secrets, no private files | OK: `gh run list`, `scripts/scan_secrets.py`, `scripts/check_files.py` |
| No open critical or high finding in security or QA | OK. Open: what is left of one medium security finding, and one low QA finding, below |
| Every ticket is closed | #28 is open, for the ten-minute trial |
| The last small fixes were read by the reviewer | **GAP** on several PRs. Each one says so in its last comment |
| Oz approved each merge | OK: at first one by one, then by a standing approval (`docs/00-pipeline-status.md`). Scope and rules still went to him |

## Known limits
- A quantity that is not in the message is marked since 2026-12-30 (R-22). A wrong number that is written elsewhere in the message, or a product that the model left out, is not marked (security audit, finding 1).
- A delivery date is a note and not a field. It is in stage 2 of the plan.
- After one of three lines of a product is removed, "כמות חריגה" can stay although it is no longer needed.
- The same author wrote the messages, the rules and the answers. Real messages will be harder; the pilot measures that before anyone depends on it.
- Transcription is slow for short clips: 28 to 39 seconds for clips of 4 to 10 seconds, on a computer that was short of memory. The target is 60 seconds for half a minute.

## Success metric
Wrong orders a day: 10 now, 5 or fewer on day 90. First measured in week 1 of the plan.
