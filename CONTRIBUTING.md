# Contributing

Every rule has the command that shows it was kept, or says who checks it. Run from the repo root in Git Bash.

## Branches and PRs
Never push to `main`; every change is a PR, for admins too. Prints `true true`:
```bash
gh api repos/ozt5002-stack/zmiron-orders/branches/main/protection --jq '"\(.required_pull_request_reviews != null) \(.enforce_admins.enabled)"'
```
Branch names are `<type>/<short-name>` (feat, fix, chore, test, docs). Prints nothing:
```bash
gh pr list --state all --limit 200 --json headRefName -q '.[].headRefName' | grep -vE '^(feat|fix|chore|test|docs)/'
```
One ticket = one PR, and the PR closes its issue. Prints `1`:
```bash
gh pr view <n> --json closingIssuesReferences --jq '.closingIssuesReferences | length'
```
A branch starts from up-to-date `main` after the previous PR merged. Prints `0`:
```bash
git fetch -q && git rev-list --count HEAD..origin/main
```

## Merge gates
| Gate | Check |
|---|---|
| Everything committed | `git status --porcelain` prints nothing |
| Everything pushed | `git rev-parse HEAD @{u}` prints the same hash twice |
| CI green on the last commit (from T-01 on) | `gh pr checks <n>` all pass |
| Independent review | the reviewer agent did not write the code; its result is a PR comment. Small fixes after a re-check are listed in the last comment as not re-read |
| No conflicts | `gh pr view <n> --json mergeable` is MERGEABLE |
| Oz approved the merge | a person checks: his words are quoted in the PR or the status file |

## Definition of Done
- every "done when" passes, checked by someone other than the builder;
- a test, or an eval for model behaviour, would fail if it broke again; a bug fix starts with a failing test;
- no rule in `qa/business-rules.md` was bent, and refusals show a clear Hebrew sentence (the reviewer checks);
- a screen change was seen in a real browser;
- the PR says how it was proved, taken from the test list and not from intent;
- the issue is closed by the merge.

## Who may do what
Agents may write code on a branch and open PRs. Agents may not merge without Oz's words, close issues by hand, or change `qa/business-rules.md` in a code PR.
Check, on every code PR: `gh pr diff <n> --name-only` does not list `qa/business-rules.md`.

## Secrets and data
| Rule | Check (scripts arrive in T-01) |
|---|---|
| `.env`, databases, uploads and exports are never committed | `python scripts/check_files.py` exits 0 |
| No API key in the repo | `python scripts/scan_secrets.py` exits 0 |
| Sample data is invented; no real people, companies or phones | a person checks `data/README.md`; T-02 tests the phone range |

## Tests and evals
- `pytest`: deterministic code. Both sides of every limit in the rules.
- `python -m evals.run`: how well the model does, as scores. Needs a key and costs money.
- A prompt change and a code change go in separate commits, with an eval before and after.
- When an eval fails, first ask whether the product is wrong, and only then whether the case is unfair. Expected answers change only in their own commit, with the reason.
