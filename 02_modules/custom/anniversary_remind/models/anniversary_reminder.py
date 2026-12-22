import logging
from datetime import UTC, datetime

from psycopg2 import IntegrityError

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import mute_logger

from ..domain import active_occurrences

_logger = logging.getLogger(__name__)
_KEY_FIELDS = {"active", "partner_id", "company_id", "event_type", "occurrence_year"}
_DUP_KEY_MSG = (
    "An active reminder already exists for this partner event in this company."
)


class AnniversaryReminder(models.Model):
    _name = "anniversary.reminder"
    _description = "Anniversary Reminder"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "reminder_date, id"
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    partner_id = fields.Many2one(
        "res.partner",
        required=True,
        ondelete="restrict",
        check_company=True,
        index=True,
    )
    event_type = fields.Selection(
        [("birthday", "Birthday"), ("anniversary_date", "Anniversary")],
        required=True,
        tracking=True,
    )
    occurrence_date = fields.Date(required=True, tracking=True)
    occurrence_year = fields.Integer(required=True, index=True)
    reminder_date = fields.Date(required=True, tracking=True)
    user_id = fields.Many2one(
        "res.users", required=True, check_company=True, tracking=True, index=True
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    active = fields.Boolean(default=True, index=True)
    state = fields.Selection(
        [
            ("todo", "To Do"),
            ("sent", "Contacted"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        required=True,
        default="todo",
        tracking=True,
        index=True,
    )
    active_event_key = fields.Char(compute="_compute_active_event_key", store=True)

    _active_event_unique = models.Constraint(
        "UNIQUE(active_event_key)",
        "An active reminder already exists for this partner event in this company.",
    )

    @api.constrains("user_id", "company_id")
    def _check_salesperson_main_company(self):
        for reminder in self:
            if reminder.user_id and reminder.company_id != reminder.user_id.company_id:
                raise ValidationError(
                    self.env._(
                        "Reminder company must be the salesperson's main company."
                    )
                )

    def _event_key_from_values(self, values):
        if not values.get("active", True):
            return False
        partner_id = values.get("partner_id")
        company_id = values.get("company_id") or self.env.company.id
        event_type = values.get("event_type") or ""
        year = values.get("occurrence_year") or 0
        if not (partner_id and company_id):
            return False
        return ":".join(map(str, (partner_id, company_id, event_type, year)))

    def _validate_unique_active_keys(self, keys, exclude_ids=()):
        active_keys = [key for key in keys if key]
        if not active_keys:
            return
        if len(active_keys) != len(set(active_keys)):
            raise ValidationError(self.env._(_DUP_KEY_MSG))
        domain = [("active_event_key", "in", active_keys)]
        if exclude_ids:
            domain.append(("id", "not in", list(exclude_ids)))
        if self.with_context(active_test=True).search_count(domain, limit=1):
            raise ValidationError(self.env._(_DUP_KEY_MSG))

    @api.depends("active", "partner_id", "company_id", "event_type", "occurrence_year")
    def _compute_active_event_key(self):
        for reminder in self:
            reminder.active_event_key = reminder._event_key_from_values(
                {
                    "active": reminder.active,
                    "partner_id": reminder.partner_id.id,
                    "company_id": reminder.company_id.id,
                    "event_type": reminder.event_type,
                    "occurrence_year": reminder.occurrence_year,
                }
            )

    def _is_manager(self):
        return self.env.su or self.env.user.has_group("sales_team.group_sale_manager")

    @api.model_create_multi
    def create(self, values_list):
        if not self._is_manager():
            raise AccessError(self.env._("Only CRM managers can create reminders."))
        if any(values.get("state", "todo") != "todo" for values in values_list):
            raise ValidationError(
                self.env._("New reminders must start in To Do state.")
            )
        self._validate_unique_active_keys(
            [self._event_key_from_values(values) for values in values_list]
        )
        reminders = super().create(values_list)
        today = self.env.context.get("anniversary_remind_activity_date")
        today = today or datetime.now(UTC).date()
        for reminder in reminders:
            reminder.activity_schedule(
                "mail.mail_activity_data_todo",
                user_id=reminder.user_id.id,
                date_deadline=max(reminder.reminder_date, today),
                summary=reminder.name,
            )
        return reminders

    def write(self, values):
        if "state" in values:
            self._check_transitions(values["state"])
        if self._is_manager():
            if _KEY_FIELDS.intersection(values):
                keys = [
                    self._event_key_from_values(
                        {
                            "active": values.get("active", rec.active),
                            "partner_id": values.get("partner_id", rec.partner_id.id),
                            "company_id": values.get("company_id", rec.company_id.id),
                            "event_type": values.get("event_type", rec.event_type),
                            "occurrence_year": values.get(
                                "occurrence_year", rec.occurrence_year
                            ),
                        }
                    )
                    for rec in self
                ]
                self._validate_unique_active_keys(keys, self.ids)
            return super().write(values)
        if set(values) != {"state"}:
            raise AccessError(self.env._("CRM users can only change reminder state."))
        self._check_owner()
        self._check_transitions(values["state"])
        return super().write(values)

    def _check_owner(self):
        if any(reminder.user_id != self.env.user for reminder in self):
            raise AccessError(
                self.env._("You can only change reminders assigned to you.")
            )

    def _check_transitions(self, target):
        allowed = {"todo": {"sent", "cancelled"}, "sent": {"done", "cancelled"}}
        if any(target not in allowed.get(reminder.state, set()) for reminder in self):
            raise ValidationError(
                self.env._("This reminder state change is not allowed.")
            )

    def _transition(self, target):
        if not self._is_manager():
            self._check_owner()
        self._check_transitions(target)
        return self.write({"state": target})

    def action_mark_sent(self):
        return self._transition("sent")

    def action_mark_done(self):
        return self._transition("done")

    def action_cancel(self):
        return self._transition("cancelled")

    @api.model
    def _cron_create_reminders(self, today=None):
        today = today or datetime.now(UTC).date()
        lead_days = int(
            self.env["ir.config_parameter"].get_param(
                "anniversary_remind.lead_days", "14"
            )
        )
        fallback_id = int(
            self.env["ir.config_parameter"].get_param(
                "anniversary_remind.fallback_user_id", "0"
            )
            or 0
        )
        fallback = self.env["res.users"].browse(fallback_id).exists()
        partners = self.env["res.partner"].search(
            [
                "&",
                ("active", "=", True),
                "|",
                ("birthday", "!=", False),
                ("anniversary_date", "!=", False),
            ]
        )
        run_params = today, lead_days, fallback
        for partner in partners:
            self._process_partner(partner, run_params)

    def _process_partner(self, partner, run_params):
        today, lead_days, fallback = run_params
        for event_type, event_date in (
            ("birthday", partner.birthday),
            ("anniversary_date", partner.anniversary_date),
        ):
            if not event_date:
                continue
            for year, occurrence, reminder_date in active_occurrences(
                event_date, today, lead_days
            ):
                user = partner.user_id or fallback
                reason = self._skip_reason(partner, user)
                if reason:
                    _logger.info(
                        "Skipping %s %s: %s", partner.display_name, event_type, reason
                    )
                    continue
                event_data = event_type, year, occurrence, reminder_date
                values = self._prepare_reminder_values(partner, user, event_data)
                self._create_reminder_once(values, today)

    def _skip_reason(self, partner, user):
        if not user:
            return "no assigned or fallback salesperson"
        if not user.active:
            return "assigned salesperson is inactive"
        if user.share:
            return "assigned salesperson is external"
        if not user.has_group("sales_team.group_sale_salesman"):
            return "assigned salesperson is not a CRM user"
        if partner.company_id and partner.company_id not in user.company_ids:
            return "salesperson cannot access partner company"
        if partner.company_id and partner.company_id != user.company_id:
            return "partner company differs from salesperson main company"
        try:
            partner.with_user(user).check_access("read")
        except AccessError:
            return "salesperson cannot read partner"
        if user.company_id not in user.company_ids:
            return "salesperson cannot access their main company"
        return False

    def _prepare_reminder_values(self, partner, user, event_data):
        event_type, year, occurrence, reminder_date = event_data
        title = dict(self._fields["event_type"].selection).get(event_type)
        return {
            "name": self.env._(
                "%(event)s: %(partner)s", event=title, partner=partner.display_name
            ),
            "partner_id": partner.id,
            "event_type": event_type,
            "occurrence_date": occurrence,
            "occurrence_year": year,
            "reminder_date": reminder_date,
            "user_id": user.id,
            "company_id": user.company_id.id,
            "state": "todo",
            "active": True,
        }

    def _create_reminder_once(self, values, today):
        key = self._event_key_from_values(values)
        if key and self.search_count([("active_event_key", "=", key)], limit=1):
            return False
        try:
            with self.env.cr.savepoint(), mute_logger("odoo.sql_db"):
                self.with_context(anniversary_remind_activity_date=today).create(values)
        except IntegrityError as error:
            if not (error.diag.constraint_name or "").endswith("_active_event_unique"):
                raise
            return False
        except ValidationError as error:
            if "already exists" not in str(error):
                raise
            return False
        return True
