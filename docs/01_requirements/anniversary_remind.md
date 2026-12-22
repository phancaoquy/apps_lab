# Anniversary reminder requirements

## Source and Status

This draft normalizes the user's 2026-12-18 chat request, preserved in [the raw input](../00_raw_inputs/anniversary_remind.md) with explicit permission. The user confirmed that `sent` is marked after contact, the ticket uses the selected salesperson's main company, open activities stay open until the salesperson closes them, and duplicate checks are per company. The draft is not a signed BA contract.

## Requested Outcome

Create `02_modules/custom/anniversary_remind` for CRM salespeople to manage annual birthday and anniversary reminders for `res.partner`.

## Requested Functions

- Depend on `base` and `crm`.
- Store birthday and anniversary dates on partners.
- Set reminder lead days in CRM Settings, default 14, and set a fallback salesperson for partners without an assigned salesperson.
- Run a cron that creates reminder tickets for the assigned salesperson or fallback.
- Show tickets in kanban, list, and form views with `todo`, `sent`, `done`, and `cancelled` states. Show `mail.activity` on the form.
- Provide My Reminders to CRM users for their own tickets and All Reminders to CRM managers for all tickets they may access.
- Prevent duplicate unarchived tickets for the same occurrence. Archived tickets may be replaced.
- The salesperson marks `sent` after contacting the partner. The cron does not send email.
- A shared partner's ticket uses the assigned salesperson's main company. If no salesperson is assigned, it uses the fallback salesperson's main company.
- State changes and archiving leave open activities for the salesperson to close manually.

## Proposed Rules for Acceptance

The companion [spec](../02_specs/anniversary_remind/anniversary_remind.md) proposes yearly recurrence, 29 February handling, late-cron behavior, company scope, access rules, and a duplicate key. These rules need human review before the approval lock is signed.
