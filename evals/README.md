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
