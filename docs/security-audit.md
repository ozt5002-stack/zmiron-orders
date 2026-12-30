# Security audit - Zmiron Orders

Run: 2026-12-25 · Commit: `e729cbd` · Agent: security-auditor (one run, read-only, did not write the code), with probes against its own local copy · Scanners: `scripts/scan_secrets.py` in CI over the whole history (no secrets found), `pip-audit` in CI

## Summary
A prototype that answers only the computer it runs on, with invented data. Overall risk: low. **Critical 0 · High 0 · Medium 2 · Low 8.**

## Findings and status
| # | Title | Severity | Category | Status |
|---|---|---|---|---|
| 1 | If the model misreads a number, or drops a product, nothing marks it | medium | A06 | **Mostly fixed (R-22, issue #71):** a quantity that is not in the message is marked, and approval waits for the clerk. Still not marked: a wrong number that is written elsewhere in the message, a dropped product, and a 1 with a unit when the real number is a word that the code does not know ("מאתיים קילו" read as 1). The model never made this error in the samples, and the clerk sees the original message |
| 2 | The log could name an id that was given to something else later | medium | A09 | Fixed, PR #49 |
| 3 | The order of the candidate products hints at what the customer bought | low | Privacy | Accepted: no history is sent. Stated in the README |
| 4 | README did not say that transcripts go to Claude | low | Privacy | Fixed in the README |
| 5 | Choosing a customer again and again could use up the daily budget | low | A06 | Fixed, PR #49: 60 an hour per clerk. Deleting the database also deletes the day's count; stated in the README |
| 6 | Live mode accepted the public demo password | low | A07 | Fixed, PR #49 |
| 7 | `.gitignore` missed database side files and copies of `.env` | low | A02 | Fixed, PR #49 |
| 8 | Packages and CI actions only partly pinned | low | A03 | Actions pinned and `pip-audit` added, PR #49. Indirect packages are not pinned: on the list below |
| 9 | Browser hardening | low | A02 | Header added, PR #49. `Secure` cookie and HSTS are in the architecture, for production |
| 10 | Production-only gaps | low | A07, Privacy | On the list below |

## Must be done before real customers
| What | Where it is planned |
|---|---|
| A personal account for each clerk (legal duty) | rule R-20; implementation plan, stage 2 |
| Automatic deletion after 90 days, daily backup | architecture section 8; plan, stage 2 |
| Recordings decoded in a separate process with limits | architecture section 10; plan, stage 2 |
| Signed contracts with the providers (legal duty) | plan, stage 1; `docs/database-definition.md` |
| A notice to customers (legal duty) | `docs/database-definition.md`; plan, stage 1 |
| HTTPS, `Secure` cookie, HSTS | architecture section 8 |
| A lockfile with hashes for all packages | here |

## Passed, with evidence
- **Secrets:** no key in the files or in 118 commits.
- **Login:** every data route answers 401 without a session; five wrong passwords lock the name; the session is stored hashed, HttpOnly and SameSite=Strict.
- **Requests from other sites:** missing or foreign Origin 403, foreign Host 400, not JSON 415.
- **Text from a customer:** never becomes HTML; it is fenced as data for the model; the model has no tools and cannot choose a product that code did not offer; approval is checked on the server.
- **Uploads:** type by content, 10 MB, our own file names.
- **Log:** update and delete are refused by the database itself. Someone who holds the database file can still remove that protection.
- **Spending:** the cap is checked before every call; it can be passed by one call at most.

## Not checked, and what was done about it
| Item | Why | Checked? |
|---|---|---|
| Known holes in packages | the tool was not installed for the auditor | `pip-audit` runs in CI from PR #49; result below |
| Anthropic's terms | outside the repo | read from the provider's documentation, spec section 13. Contract before the pilot |
| Whether the live model can be fooled | the auditor may not spend money | eval messages m28 and m29 and the fresh set hold instructions to the system; all passed with the chosen model |

## Scanner results
| Command | Result |
|---|---|
| `python scripts/scan_secrets.py` (CI, whole history) | `no secrets found` |
| `pip-audit -r requirements.txt -r requirements-audio.txt` (CI, PR #49, 2026-12-25) | `No known vulnerabilities found` |
