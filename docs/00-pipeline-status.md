# Pipeline status - Zmiron Orders

Profile: **exam** (AIDO final, 72 hours, no live owner - owner answers in `docs/assumptions.md`)
Started: 2026-12-24 22:23 (+0200, from `date`)   Assignment file on disk: 22:13
Practice run deadline: 2026-12-27 about 22:00 (Oz, from his personal page). Own target: 2026-12-27 16:00.
Repo: https://github.com/ozt5002-stack/zmiron-orders   Live URL: not deployed
Official assignment: same text as the practice case. Submission deadline: Friday 2027-01-01 22:13. The earlier dates in this file are the practice run, 24-27.12.2026.
After the practice run: #60 plan (PR #61), #62 rule R-21 (PR #64), #63 the "typed by hand" button (PR #65), #66 the rule for opening the other message (PR #68), #67 its button (PR #70), #69 rule R-22, a mark on a quantity that is not in the message (PR #72), #71 its code (PR #73), #74 the README statement that this continues the practice run (PR #75), #76 texts that an examiner read found wrong (PR #77).
Open branch: docs/new-demo-video (issue #78); none once its PR is merged
File-name mapping: none; the assignment names no files.

Read this first when resuming. Update it every time a gate passes, with the evidence.

| # | Stage | Status | Output | Gate evidence | Date |
|---|---|---|---|---|---|
| 0 | Setup | done | repo, protection, board, issues #1-#4 | see "Stage 0 evidence" | 2026-12-24 |
| 1 | Business diagnosis | done | docs/01-diagnosis.md | PR #5, independent review + re-check | 2026-12-24 |
| 2 | Value & proposal | done | docs/02-proposal.md | Stop 0: Oz approved price, terms and the tool-cost cap ("מאשר, תמזג"); PR #5 | 2026-12-24 |
| 3 | Spec | done | docs/03-spec.md, qa/business-rules.md | Stop 1: chosen approach = B, own screen (Oz: "מאשר הכול"); PR #6, independent review + re-check | 2026-12-24 |
| 4 | Architecture | done | docs/04-architecture.md | PR #7: 15 findings + 5 on re-check, all addressed; Oz approved the merge and the model download ("מאשר את שניהם") | 2026-12-24 |
| 5 | Plan & tickets | done | docs/05-plan.md, CONTRIBUTING.md, 20 issues | PR #8, independent review + re-check; Oz: "תמלול במחשב, ותמזג" | 2026-12-24 |
| 6 | Build | done, except a trial by a new person | PRs #29-#50, one per ticket | Every ticket merged: CI green, an independent review on every PR. Open: #28 (a person tries the screen) | 2026-12-25 |
| 7 | Security & privacy | done; finding 1 mostly fixed by R-22 | docs/security-audit.md, docs/database-definition.md | 0 critical, 0 high; 2 medium, 8 low. Fixes in PR #49, re-checked by the auditor | 2026-12-25 |
| 8 | QA | done, except a person on a real phone | qa/report.md, qa/tickets/ | 20 of the 20 rules of that date (R-21 and R-22 came later, with their own tests), 77 checks, 0 critical, 0 high; 10 findings fixed, one low left open (PR #54) | 2026-12-25 |
| 9 | Deploy | skipped - not required by the assignment | none | the assignment does not require a live URL | |
| 10 | Handover | done | 90-day plan, README, demo video (replace the handover document) | PRs #50, #51, #55, #59; new film of 2:34 (folder `video/`), watched and approved by Oz on 2026-12-31, ready for him to hand in | 2026-12-31 |
| - | Final audit | done, Stop 2 waits for Oz | docs/final-audit.md | one gap: no new person has tried the screen yet (#28) | 2026-12-27 |

## Stage 0 evidence
- Right folder: own folder `Desktop/zmiron-orders`, separate from the session's neshima-studio worktree.
- Auto-commit hook: `*zmiron-orders*` added to the exclusion list in `~/.claude/settings.json` (Oz approved).
- Repo: public (Oz chose); `gh repo set-default --view` names it.
- Protection on `main` (Oz approved): PR required, admins included, force push off. The required CI check is added once CI exists.
- Board: https://github.com/users/ozt5002-stack/projects/5 (private: GitHub shows a 404 to anyone else; the issues and PRs are public)
- Eval budget: rule of thumb 40 messages x $0.04 = $1.60 per run; 6 runs = about $10 (about 37 ILS). Recomputed in stage 4.
- Tools: `security-privacy` and `qa-debug` installed. Independent review by a separate reviewer agent.

## Assignment map
Source: `01-zmiron.pdf` (kept out of the repo)

| Deliverable (translated) | Stage | File / link | Done |
|---|---|---|---|
| Full spec: class structure + architecture, models and tools, monthly cost, risks, privacy, success measurement | 3-4 | docs/03-spec.md, linking docs/04-architecture.md | yes; read once more in the final audit |
| Working prototype: repo implementing at least one request end to end | 6 | this repo | yes; stage 8 checks it |
| README: how to run, what works, what does not, assumptions, AI tools used | 6, 10 | README.md | yes, PR #50 |
| 90-day implementation plan, all requests, what the client must provide per stage | 10 | docs/06-implementation-plan.md | yes, PR #51 |
| Demo video, up to 5 minutes, as if to the client | 10 | file, for the personal page | ready, 2:34; Oz hands it in |
| Sample data: 150+ products (SKU, name, unit, price), 20 customers with 3 months of orders, 40 order messages incl. unclear and partial | 6 | data/ | yes: 167 products, 21 customers, 58 messages, 5 of them recordings |

| Grading item | Weight | Where it is earned |
|---|---|---|
| Working prototype | 35% | stages 6-8; one flow (order intake) done well |
| Full spec in the class structure | 20% | docs/03-spec.md |
| Solution design: architecture, cost, risks | 20% | docs/03-spec.md, docs/04-architecture.md |
| Implementation plan and measurement | 15% | docs/06-implementation-plan.md |
| Clear presentation to the client | 10% | video, README, proposal |

Class structure (Oz confirmed): Users, Jobs, Not in v1, Speed, Data, Limits, Done.

**Standing merge approval** (Oz, 2026-12-25, "תמזג כשצריך", "כן על הכל חוץ ממה שדורש החלטה שלי"): Claude merges a PR when CI is green, an independent review is done and its important findings are fixed. Scope, rules, extra cost, anything public outside the repo, and the final result still need his words.

Hard rules (each becomes a final-audit check):
- submitted through the personal page (repo link, other links, files) before the deadline; personal work; AI tools and services listed in the README;
- no real data of people or companies;
- no order reaches Priority without a clerk's approval; Priority is not replaced or bypassed; connection by API or files;
- all tools and models together at most 12,000 ILS a month;
- a new screen learnable in ten minutes;
- customer details, price lists and debts never go to a service that trains on them; say where data is kept;
- Hebrew slang, typos and product nicknames, some Arabic or Russian.

## Exam time plan
| Block | Planned hours (elapsed) | Actual (from `date`) |
|---|---|---|
| 0-2 Setup, diagnosis, proposal | 6 | 24.12 22:23 to 22:34 (PR #5 merged) |
| 3-5 Spec, architecture, plan | 10 | done 24.12 23:13 (PR #8 merged) |
| 6 Build | 24 | done 25.12 03:12; the recordings 26.12 23:55 |
| 7-8 Security, QA | 10 | |
| 9-10 Plan, README, video | 8 | |
| Final audit | 3.5 | |
| Buffer | about 4 before own target 27.12 16:00, 6 more before the deadline | |

## Open decisions and questions for Oz
- Decided 2026-12-30: mark a line when its number does not appear in the message (security audit, finding 1), rule R-22.
- Wording of R-08 and R-19. (R-10 was reworded in PR #68, and the "handled" button for manual messages exists since PR #65.)
- After a clerk picks one of two cheeses, two lines of it are shown instead of one with the sum (QA question 4).
- Narration was added with ElevenLabs on 2026-12-27; Oz's own voice stays optional.
