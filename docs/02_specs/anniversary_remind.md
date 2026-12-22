# Anniversary reminders (`anniversary_remind`)

**Draft for human review.** This contract proposes the rules needed to build and accept the requested custom addon. No approval lock has been signed.

- Tier: `custom`
- Kind: `small_feature`
- UI tier: `xml_only`

## Problem Statement

CRM salespeople need a ticket before a partner's birthday or anniversary so they can contact that partner. Managers need to see all tickets and set a fallback owner.

## Module Scope

- Path: `02_modules/custom/anniversary_remind`.
- Direct dependencies requested: `base`, `crm`. Confirm Odoo's dependency graph before deciding whether activity tracking requires a direct `mail` dependency.
- Add birthday and anniversary dates to `res.partner` where the active Odoo series does not already provide an equivalent field.
- Add a reminder ticket with partner, event type, annual occurrence date, reminder date, assigned salesperson, company, active flag, and state.
- Add CRM Settings for lead days (default 14) and a fallback salesperson. Add CRM Reminder menus with kanban, list, form, and search views.
- A daily cron creates tickets and activities. The user confirmed that `sent` is marked by the salesperson after contact; the cron sends no email or SMS.

## Proposed Business Rules for Review

1. Both dates recur each year. For a 29 February date in a non-leap year, use 28 February.
2. Lead days are global, range from 0 to 365, and default to 14. The fallback salesperson is global and may be unset.
3. The cron uses the UTC calendar date. The reminder date is the annual occurrence date minus lead days. A late cron run creates a missed ticket through the occurrence date; it does not create a ticket after that date. It checks the current and next occurrence year when a reminder window crosses New Year.
4. Use the partner's assigned salesperson. Only if that field is empty, use the fallback salesperson. If neither is set, or the selected user is inactive, external, or not a CRM user, skip the event and report the reason in the cron log.
5. Each event type and occurrence year has at most one unarchived ticket per partner **within each company**. The user selected a per-company duplicate rule: if the selected salesperson changes to another company, that company may receive its own ticket and activity while the prior company's ticket remains active. Every state blocks a duplicate within its company. Archiving removes that company's block. Restoring an archived ticket is rejected if a replacement exists in that company. Apply this invariant to cron, manager create/write, and restore paths under concurrency; ticket and activity creation must be atomic.
6. Ticket creation starts in `todo` and schedules one activity for the assigned user, due on the reminder date or today after a late run. The form shows activities and chatter. State changes are tracked in chatter. The user confirmed that open activities remain open through state changes and archiving until the salesperson closes them.
7. Allowed transitions are `todo` to `sent` or `cancelled`, and `sent` to `done` or `cancelled`. `done` and `cancelled` are terminal. Reject disallowed transitions in the ORM, including direct writes. `sent` means the salesperson records that they contacted the partner; no automatic message is sent.
8. The user confirmed that the ticket company is the assigned salesperson's main company. If the partner has no assigned salesperson, use the fallback salesperson's main company. Skip an event when the selected user cannot access the partner or ticket company.
9. Existing tickets keep their recorded owner and dates when partner fields or settings change. Only future tickets use the new values. Do not create an occurrence before the original partner event date.
10. Skip archived partners during cron scans. Existing reminder tickets remain unchanged when a partner is archived.

## Security & Multi-Company

- CRM users may read their assigned tickets and invoke only allowed state transitions. They cannot create, delete, archive, reassign, or change the company or event key. CRM managers may manage tickets in their allowed companies. Apply record rules and access rights, not only menu domains.
- Only CRM managers may change lead days and fallback user, including direct settings or parameter writes. A fallback user must be an active internal CRM user.
- The cron runs with elevated rights only for ticket creation and activity scheduling; it must not expose another company's tickets through user actions.

## Acceptance Criteria

- [ ] **AC-01**: Given a CRM manager and a new installation, when the manager opens CRM Settings, then lead days show 14 and a fallback salesperson can be saved globally.
- [ ] **AC-02**: Given a CRM manager and a lead value outside 0..365 or an invalid fallback user, when the manager saves CRM Settings, then the system rejects the value.
- [ ] **AC-03**: Given a partner with a birthday or anniversary date, when a CRM user opens the partner form, then both supported event dates are visible and editable according to partner access rights.
- [ ] **AC-04**: Given an event 14 days away and an assigned salesperson, when the daily cron runs, then it creates one ticket in the initial state and one activity assigned to that salesperson.
- [ ] **AC-05**: Given a partner without an assigned salesperson and a valid fallback user, when the cron reaches the reminder date, then it assigns the ticket and activity to the fallback user.
- [ ] **AC-06**: Given a partner without an assigned or fallback salesperson, when the cron runs, then it creates no ticket and records the skipped event.
- [ ] **AC-07**: Given an existing unarchived ticket for the same partner, company, event type, and occurrence year, when the cron runs again or two cron workers overlap, then exactly one active ticket and one linked activity exist within that company.
- [ ] **AC-08**: Given one archived prior ticket and no active replacement, when the cron runs within that event's reminder window, then it creates exactly one new active ticket and one new activity.
- [ ] **AC-09**: Given a birthday on 29 February and a non-leap occurrence year, when the cron computes the event, then it uses 28 February and applies the configured lead days across year boundaries.
- [ ] **AC-10**: Given a missed cron run within the reminder window, when the cron resumes no later than the occurrence date, then it creates the overdue ticket once; after the occurrence date it does not backfill that year.
- [ ] **AC-11**: Given a CRM user and assigned tickets, when the user opens My Reminders in kanban, list, or form, then only that user's tickets are readable, state changes appear in chatter, and open activities appear on the form.
- [ ] **AC-12**: Given a CRM user who does not own a ticket, when the user reads or writes it by direct URL or ORM ID, then access is denied.
- [ ] **AC-13**: Given a CRM manager, when the manager opens All Reminders, then the manager sees tickets in allowed companies and can archive a ticket; direct URL and ORM access to tickets outside allowed companies are denied.
- [ ] **AC-14**: Given tickets in each of the four defined workflow states, when an authorized user opens them, then only the specified transitions are offered and terminal states have no transition action; direct ORM writes for disallowed transitions are rejected.
- [ ] **AC-15**: Given tickets for one occurrence year and an event recurring next year, when the next reminder window opens, then the cron creates a separate ticket for the new occurrence without changing prior tickets.
- [ ] **AC-16**: Given a selected salesperson who cannot access the partner or ticket company, when the cron evaluates an event, then it creates no ticket and records the skipped reason.
- [ ] **AC-17**: Given an archived ticket and an active replacement for the same event key, when a manager restores the archived ticket, then the system rejects the restore and keeps one active ticket.
- [ ] **AC-18**: Given a CRM user with an assigned ticket, when that user tries to create, delete, archive, reassign, or change its company or event key through the ORM, then the system denies the operation.
- [ ] **AC-19**: Given an open ticket activity, when a salesperson marks the ticket sent, done, or cancelled or a manager archives it, then the activity remains open until the salesperson closes it.
- [ ] **AC-20**: Given an inactive, external, or non-CRM assigned salesperson, when the cron evaluates the partner, then it skips the event without using the fallback user and records the reason.
- [ ] **AC-21**: Given a future original event date or a reminder window crossing New Year, when the cron runs on a UTC calendar date, then it creates no event before the original date and selects the correct annual occurrence year.
- [ ] **AC-22**: Given an active ticket in company A and the partner's salesperson changes to one whose main company is B during the same reminder window, when cron runs, then it creates one ticket and activity in B while the ticket and activity in A remain unchanged; further runs create no duplicate within either company.
- [ ] **AC-23**: Given a manager who creates or edits a ticket to collide with an unarchived ticket's partner, company, event type, and occurrence year, including overlap with cron, when the operation runs, then it rejects the duplicate and leaves one active ticket and its linked activity in that company.
- [ ] **AC-24**: Given a CRM user without manager rights, when the user tries to change lead days or fallback salesperson through CRM Settings or direct parameter writes, then access is denied and the stored values remain unchanged.
- [ ] **AC-25**: Given an archived partner with configured event dates, when cron runs, then it creates no new reminder ticket or activity for that partner and leaves existing tickets unchanged.

## Evidence Plan

Run `check-ba`, `check-ac`, `check-spec`, and Stage 1 `verify` after the contract is approved. Test date math and duplicate handling with focused tests; test ACLs, record rules, activity creation, cron replay, and views in a disposable Odoo database. Stage 2 install/upgrade and browser evidence remain separate from Stage 1.

## Approval

The user confirmed the meaning of `sent`, company selection, open-activity handling, and per-company duplicate scope. Review the remaining proposed rules, especially late cron runs, 29 February, global settings, and the archived-ticket exception. The human reviewer must sign the spec lock before implementation under the repository workflow.
