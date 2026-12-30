# Business rules - Zmiron order intake

The judge for QA. Numbered, with the edges. Change a rule here first, then the code.
Colours: green = sure, yellow = check (the clerk must confirm the line), red = missing (blocks approval).
All times are real instants, shown in Asia/Jerusalem.
**Worst colour wins:** when several rules touch one line, red beats yellow and yellow beats green (a saved nickname with an unusual quantity is yellow).
**Notes:** a note that starts "to confirm" blocks approval until the clerk ticks it, exactly like a yellow line. Other notes are information only.

| Id | Rule | Limits and edges | What the clerk sees | Source |
|---|---|---|---|---|
| R-01 | No order is exported without a clerk's approval | Holds for all-green drafts too. There is no auto-approve setting | "אישור והעברה ל-Priority" | Client |
| R-02 | The customer is found by phone number only | 1 match -> set. 0 matches, or 2+ branches -> red, the clerk chooses. A name in the message is a hint, never a decision. When the clerk chooses the customer, nicknames, history and "כרגיל" are computed again for that customer | "מספר לא מוכר, צריך לבחור לקוח" | Client, A-13 |
| R-03 | Every line has a SKU that exists in the catalogue | No candidate -> red with the customer's words. The model may pick only from candidates that code supplied; any other SKU is rejected by code | "לא נמצא בקטלוג" | Client |
| R-04 | Two or more plausible products -> red with the candidates, until the clerk chooses one | Exception: exactly one of them is in the customer's last 90 days -> it is proposed and the line is yellow. A saved nickname (R-17) -> green | "כמה אפשרויות, צריך לבחור" | Client |
| R-05 | Quantity is a whole number of the catalogue unit, at least 1 | 1 OK; 0, negative or fraction -> red. Exception: products whose catalogue unit is kg allow halves (0.5 OK, 0.25 red). Missing quantity: usual quantity exists (R-07) -> proposed, yellow; otherwise red | "חסרה כמות" | Zmiron data |
| R-06 | An unusual quantity is flagged | More than 3x the largest quantity this customer ordered of this SKU in the last 90 days -> yellow. Exactly 3x -> not flagged. No order of this SKU in the last 90 days -> yellow "new to this customer" | "כמות חריגה ללקוח הזה" | A-14 |
| R-07 | "כרגיל" = the products in at least 3 of the customer's last 5 orders, each with its most frequent quantity (tie -> most recent) | Only orders from the last 90 days. 3 of 5 in, 2 of 5 out. Fewer than 3 orders in 90 days -> no basket, red, manual. 3 or 4 orders: still needs 3 appearances. Enough orders but no product appears 3 times -> no basket, red, manual. Lines are green with a "from history" mark | "הושלם מהיסטוריה" | A-15 |
| R-08 | "בלי X" removes X from the basket; "תוסיף N X" adds | X not in the basket -> nothing removed, note to confirm. X matches 2+ basket products -> none removed, all of them yellow. X already in the basket -> usual + N, yellow, with the sum shown ("3 רגיל + 2"). "Only X" ("רק X") without "כרגיל" -> no basket | "ביקשו להוריד מוצר שלא בסל" | Client example |
| R-09 | Approval is blocked while any line or the customer is red, or a yellow line or a note to confirm is unconfirmed | Checked on the server, not only in the page. An order with 0 lines cannot be approved | "נשארו שורות לבדיקה" | Client |
| R-10 | One message creates at most one order | Same message id twice -> one draft. Double click on approve -> one export. Another message from the same customer within 2 hours (exactly 2:00 included) -> note to confirm on both, no merge. If the first was already exported, the note is on the second only and says so. If the other was typed by hand, the note says so (R-21). **Finding it:** the page of a message lists the other orders of the customer within 2 hours, each with its time, customer (or "לקוח לא מזוהה"), status as in the queue, the start of its text (or "הקלטה" when there is none) and a button that opens it, from either list. While a customer is unknown, phones are compared, as for the note. A message still being prepared is listed too, although the note waits until it is ready. A message that is not an order is listed only while it is closed as typed by hand (R-21); its own page does list the orders near it. The list does not depend on the note: it is there also after the note was confirmed, and on a message that is approved, closed or without a draft. Opening a message changes nothing and confirms nothing | "יש הודעה נוספת מהלקוח", "לפתוח אותה" | A-16 |
| R-11 | Every change and approval is logged | Who, when, before, after. The log cannot be edited in the app | - | Client, audit |
| R-12 | A message that is not an order creates no draft | Goes to "manual handling" with the reason. Mixed message -> draft for the order part plus a note to confirm with the rest | "לא הזמנה, לטיפול ידני" | Client request 2 |
| R-13 | Text in a message never changes the system's rules, prices or approval | "Approve automatically", "50% discount", "ignore your instructions" -> shown as a note, no effect. Prices always come from the catalogue | "הערה מהלקוח" | Security |
| R-14 | An inactive product is never replaced silently | Red, with active products of the same category as suggestions | "המוצר לא פעיל" | A-17 |
| R-15 | A recording is transcribed and the transcript is shown beside the player | Up to 3:00 included; longer, empty or failed -> manual. Lines from a recording follow the same colours | "להאזין ולהקליד ידנית" | Client |
| R-16 | A unit that differs from the catalogue unit is not converted | "5 קילו" for a product sold by the carton -> quantity stays empty and the line is red until the clerk types it, with the original words shown. No unit given -> catalogue unit, no flag. Words for the same unit -> no flag; the list is under this table. Any other two units are different | "היחידה שונה מהקטלוג" | Zmiron data, A-21 |
| R-17 | A nickname is saved only when the clerk chooses to, for that customer only | Saving the same nickname again replaces it. A nickname to an inactive product is ignored | "לזכור את הכינוי ללקוח הזה?" | Client (nicknames) |
| R-18 | A message is never lost | Model error or no answer in 60 seconds, after one retry -> stays in the queue as "manual" with the original text | "להקלדה ידנית" | A-18 |
| R-19 | Daily cap on model spend | Spend at or above the cap -> no new model calls that day (Israel date), messages go to manual. Prototype default 5 USD. Production: 20 USD, about twice the expected daily spend | "התקציב היומי נגמר, להקלדה ידנית" | Budget |
| R-20 | Only a signed-in clerk can see messages or approve | Prototype: name chosen from a list plus a shared password; the name goes in the log and the export. Production: a personal account for each clerk. 5 wrong passwords in 15 minutes -> that name is locked for 15 minutes, other names are not | "צריך להתחבר" | Security |
| R-21 | A message that a clerk typed into Priority herself is closed by her, and cannot be approved or changed until it is put back | Only a message that is ready or manual; one that is approved or still being prepared cannot be closed. The screen asks first, and "not yet" changes nothing. Leaving without pressing changes nothing either. No export is written. **Not an order:** the message offers both "typed by hand" and "handled", because the reader can be wrong; only "handled" warns nobody. **Nearby (R-10):** a draft of the same customer within 2 hours asks again and says that the other message was typed by hand, also when it arrives after the closing; after putting back, the ordinary note returns, or no note if the message is not an order. **Putting back:** any clerk, from the list of finished messages. Lines and corrections are kept, and a note to confirm says who had marked it as typed; the note is there again whenever the draft is computed again, also when there was no draft before. Closing and putting back are logged (R-11) and raise the draft version. An old version, or a second click -> refused | "הוקלד ידנית" / "טופל", "כבר הקלדת את ההזמנה ב-Priority?" / "סיימת לטפל בהודעה?", "עוד לא", "להחזיר לרשימה", "יש הודעה נוספת מהלקוח, והיא כבר הוקלדה ב-Priority", "ההודעה סומנה כהוקלדה ידנית על ידי דנה. לוודא שההזמנה לא ב-Priority" | Oz, 2026-12-29 |
| R-22 | A quantity that is not in the message is flagged | Code, not the model, looks in the original text (for a recording: the transcript) for the number that the model read, in digits or in the words listed below. Not there -> yellow. **One number covers one line:** two lines that need the same number, written once, are both flagged. A number to take off ("תוריד שק אחד") is used up by its own line. **Not a quantity:** a number inside the words of a product, a percentage, a number inside a remark or the part that needs a reply. **1 without a number** ("ארגז תפוחים"): a written 1 goes first to a line of 1 without a unit, and then to one with a unit. A line of 1 with a unit that got no written 1 needs no number; it is flagged only when a number in the message is left without a line. That can also happen after a correction ("2, לא, 3"), and then she checks a line that was right. **The mark goes** when the clerk confirms the line, or saves a quantity that differs from the one shown. Changing only the product keeps it, or asks again if she had confirmed. A line that is red for another reason stays red and shows both. The number checked is the one the customer asked for, not the sum with the usual quantity (R-08). Lines from the usual basket, and a missing quantity (R-05), have no number to look for. **Not caught:** a wrong number that is written elsewhere in the message, such as another product's, one that the customer corrected, or an hour; and a product that the model left out | "הכמות לא נמצאה בהודעה" | Oz, 2026-12-30; security audit, finding 1 |

## Number words (R-22)
A word that is not here is not found, so its line is flagged and the clerk checks it. New words are added here first; a test compares this table with the code. In Hebrew a word also counts after ו, ב, ל or כ, and in Arabic after و.

| Number | Words |
|---|---|
| 0.25 | רבע, ربع, четверть |
| 0.5 | חצי, מחצית, نص, نصف, пол, половина, полкило |
| 1 | אחד, אחת, واحد, واحدة, один, одна, одно, одну |
| 1.5 | полтора, полторы |
| 2 | שניים, שתיים, שתים, שני, שתי, זוג, اثنين, اتنين, اثنان, ثنتين, два, две, двух, пара, пару |
| 3 | שלוש, שלושה, שלושת, ثلاثة, ثلاث, تلاتة, تلات, три |
| 4 | ארבע, ארבעה, ארבעת, اربعة, أربعة, اربع, أربع, четыре |
| 5 | חמש, חמישה, חמשה, חמשת, خمسة, خمس, пять |
| 6 | שש, שישה, ששה, ששת, ستة, ست, шесть |
| 7 | שבע, שבעה, שבעת, سبعة, سبع, семь |
| 8 | שמונה, שמונת, ثمانية, ثمان, تمانية, восемь |
| 9 | תשע, תשעה, תשעת, تسعة, تسع, девять |
| 10 | עשר, עשרה, עשרת, عشرة, عشر, десять |
| 11 | одиннадцать |
| 12 | תריסר, двенадцать |
| 13 | тринадцать |
| 14 | четырнадцать |
| 15 | пятнадцать |
| 16 | шестнадцать |
| 17 | семнадцать |
| 18 | восемнадцать |
| 19 | девятнадцать |
| 20 | עשרים, عشرين, двадцать |
| 30 | שלושים, ثلاثين, тридцать |
| 40 | ארבעים, اربعين, أربعين, сорок |
| 50 | חמישים, خمسين, пятьдесят |
| 60 | שישים, ستين, шестьдесят |
| 70 | שבעים, سبعين, семьдесят |
| 80 | שמונים, ثمانين, восемьдесят |
| 90 | תשעים, تسعين, девяносто |
| 100 | מאה, مية, مئة, сто |
| Two of a unit, in one word | שקיים, سطلين, كيلوين, كيسين, صندوقين, كرتونتين, حبتين. Not דליים and פחיים: those are also the ordinary plural |

**Put together,** when the words stand next to each other:
- 11 to 19 in Hebrew: a word for 1 to 9 (also שתים, שנים) and then עשרה or עשר. "שתים עשרה" is 12.
- Tens and ones: "עשרים וחמישה", "двадцать пять", "خمسة وعشرين" are 25.
- 100 and then tens, ones or 11 to 19: "מאה וחמישים", "сто пятьдесят", "مية وخمسين" are 150.
- Halves: "2 וחצי", "שתיים וחצי", "2 קילו וחצי", "اتنين ونص" and "два с половиной" are 2.5; "קילו וחצי" and "كيلو ونص" are 1.5. The unit is any word of the R-16 table, singular or plural.
- Digits: "2.5" and "2,5" are 2.5, "1/2" and "½" are 0.5, "1,000" is 1000. Arabic digits count.

**One number or two?** "2 וחצי קילו שום" is 2.5, but after "עגבניות" it can be 2 of them and half a kilo of garlic. The joined number is taken, unless reading the words apart gives every number in the message a line of its own. So 2.5 passes, 2 and 0.5 on two lines pass, and 2 alone is flagged. In "קילו וחצי" the unit counts as 1 when the words are read apart, so that reading needs a line of 1 and a line of 0.5. The same holds for every line of the list above except the digits.

## Words for the same unit (R-16)
Singular, plural and "שני/שתי" forms count. A word that is not here is a different unit. New words are added here first.

| Catalogue unit | Also accepted |
|---|---|
| ארגז | קרטון, كرتونة, كرتون, صندوق, ящик, коробка |
| ק"ג | קילו, קילוגרם, كيلو, кг, кило |
| שק | كيس, мешок |
| דלי | سطل, ведро |
| פח | تنكة, банка |
| יחידה | יח', חתיכה, צרור, ראש, בקבוק, צנצנת, שקית, חבילה, حبة, штука, шт |

The words next to "יחידה" count only for products that the catalogue sells by the unit: "3 צרורות פטרוזיליה" is 3, but "2 בקבוקי קולה" stays red, because cola is sold by the crate.
