from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    anniversary_remind_lead_days = fields.Integer(
        string="Reminder Lead Days",
        default=14,
        config_parameter="anniversary_remind.lead_days",
    )
    anniversary_remind_fallback_user_id = fields.Many2one(
        "res.users",
        string="Fallback Salesperson",
        domain=[("share", "=", False), ("active", "=", True)],
        config_parameter="anniversary_remind.fallback_user_id",
    )

    @api.constrains(
        "anniversary_remind_lead_days", "anniversary_remind_fallback_user_id"
    )
    def _check_anniversary_reminder_settings(self):
        for settings in self:
            if not 0 <= settings.anniversary_remind_lead_days <= 365:
                raise ValidationError(
                    self.env._("Reminder lead days must be between 0 and 365.")
                )
            fallback = settings.anniversary_remind_fallback_user_id
            if fallback and (
                not fallback.active
                or fallback.share
                or not fallback.has_group("sales_team.group_sale_salesman")
            ):
                raise ValidationError(
                    self.env._(
                        "The fallback salesperson must be an active internal CRM user."
                    )
                )

    def set_values(self):
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise AccessError(
                self.env._("Only CRM managers can change reminder settings.")
            )
        self._check_anniversary_reminder_settings()
        return super().set_values()
