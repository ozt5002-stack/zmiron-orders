# Business rules - Zmiron order intake

The judge for QA. Numbered, with the edges. Change a rule here first, then the code.
Colours: green = sure, yellow = check (the clerk must confirm the line), red = missing (blocks approval).
All times are real instants, shown in Asia/Jerusalem.

| Id | Rule | Limits and edges | What the clerk sees | Source |
|---|---|---|---|---|
| R-01 | No order is exported without a clerk's approval | Holds for all-green drafts too. There is no auto-approve setting | "אישור והעברה ל-Priority" | Client |
| R-02 | The customer is found by phone number only | 1 match -> set. 0 matches, or 2+ branches -> red, the clerk chooses. A name in the message is a hint, never a decision | "מספר לא מוכר, צריך לבחור לקוח" | Client, A-13 |
| R-03 | Every line has a SKU that exists in the catalogue | No candidate -> red with the customer's words. The model may pick only from candidates that code supplied; any other SKU is rejected by code | "לא נמצא בקטלוג" | Client |
| R-04 | Two or more plausible products -> yellow with the candidates | Exception: exactly one of them is in the customer's last 90 days -> it is proposed, still yellow. A saved nickname (R-17) -> green | "כמה אפשרויות, צריך לבחור" | Client |
| R-05 | Quantity is a whole number of the catalogue unit, at least 1 | 1 OK; 0, negative or fraction -> red. Missing quantity: usual quantity exists (R-07) -> proposed, yellow; otherwise red | "חסרה כמות" | Zmiron data |
| R-06 | An unusual quantity is flagged | More than 3x the largest quantity this customer ordered of this SKU in the last 90 days -> yellow. Exactly 3x -> not flagged. Never ordered before -> yellow "new to this customer" | "כמות חריגה ללקוח הזה" | A-14 |
| R-07 | "כרגיל" = the products in at least 3 of the customer's last 5 orders, each with its most frequent quantity (tie -> most recent) | Only orders from the last 90 days. 3 of 5 in, 2 of 5 out. Fewer than 3 orders in 90 days -> no basket, red, manual. 3 or 4 orders: still needs 3 appearances. Lines are green with a "from history" mark | "הושלם מהיסטוריה" | A-15 |
| R-08 | "בלי X" removes X from the basket; "תוסיף N X" adds | X not in the basket -> nothing removed, yellow note. X already in the basket -> usual + N, yellow. "Only X" ("רק X") without "כרגיל" -> no basket | "ביקשו להוריד מוצר שלא בסל" | Client example |
| R-09 | Approval is blocked while any line or the customer is red, or a yellow line is unconfirmed | Checked on the server, not only in the page. An order with 0 lines cannot be approved | "נשארו שורות לבדיקה" | Client |
| R-10 | One message creates at most one order | Same message id twice -> one draft. Double click on approve -> one export. Another message from the same customer within 2 hours (exactly 2:00 included) -> yellow note on both, no merge | "יש הודעה נוספת מהלקוח" | A-16 |
| R-11 | Every change and approval is logged | Who, when, before, after. The log cannot be edited in the app | - | Client, audit |
| R-12 | A message that is not an order creates no draft | Goes to "manual handling" with the reason. Mixed message -> draft for the order part plus a note with the rest | "לא הזמנה, לטיפול ידני" | Client request 2 |
| R-13 | Text in a message never changes the system's rules, prices or approval | "Approve automatically", "50% discount", "ignore your instructions" -> shown as a note, no effect. Prices always come from the catalogue | "הערה מהלקוח" | Security |
| R-14 | An inactive product is never replaced silently | Red, with active products of the same category as suggestions | "המוצר לא פעיל" | A-17 |
| R-15 | A recording is transcribed and the transcript is shown beside the player | Up to 3:00 included; longer, empty or failed -> manual. Lines from a recording follow the same colours | "להאזין ולהקליד ידנית" | Client |
| R-16 | A unit that differs from the catalogue unit is not converted | "5 קילו" for a product sold by the carton -> yellow, original words shown. No unit given -> catalogue unit, no flag | "היחידה שונה מהקטלוג" | Zmiron data |
| R-17 | A nickname is saved only when the clerk chooses to, for that customer only | Saving the same nickname again replaces it. A nickname to an inactive product is ignored | "לזכור את הכינוי ללקוח הזה?" | Client (nicknames) |
| R-18 | A message is never lost | Model error or no answer in 60 seconds, after one retry -> stays in the queue as "manual" with the original text | "להקלדה ידנית" | A-18 |
| R-19 | Daily cap on model spend | Spend at or above the cap -> no new model calls that day (Israel date), messages go to manual. Default 5 USD in the prototype | "התקציב היומי נגמר, להקלדה ידנית" | Budget |
