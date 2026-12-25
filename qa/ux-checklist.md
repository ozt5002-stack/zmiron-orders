# UX checklist - Zmiron order intake

Built-in browser, desktop (1024x768) and 375x812. No sideways scroll at 375 px on the messages opened, and no button lower than 36 px.

| Id | Check | Flow | Result |
|---|---|---|---|
| U-01 | Every action answers | login, choose customer, edit, remember, approve, new message, day, server off | pass (removing answers only by the line disappearing: QA-002) |
| U-02 | Errors are sentences a person understands | login, edit, new message, ended session, server off | QA-003, QA-004, QA-007. Server off: pass |
| U-03 | Field labels are visible | login, new message, day: pass. Edit and add line: fail | QA-005 |
| U-04 | The page prevents the mistake | approve is grey with the reason; changing customer asks first when edits would be lost; removing does not | QA-002 |
| U-05 | The screen and the server agree | edit, approve, day summary, two messages of one customer | QA-008 |
| U-06 | Empty and waiting states exist | no message chosen, "הטיוטה בהכנה", empty message form, server off banner | pass |
| U-07 | The confirmation is complete | approve m04: clerk, time, file name, customer, all lines | pass |
| U-08 | Typed input is kept after an error | edit (also after a refresh of 4 s), new message, ended session | pass (password is cleared on purpose) |

Real phone, real person, 5 minutes: not done. The app answers only on this computer, and the 375 px run was an emulation.
