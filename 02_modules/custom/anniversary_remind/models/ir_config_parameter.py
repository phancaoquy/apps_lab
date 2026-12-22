from odoo import api, models
from odoo.exceptions import AccessError


class IrConfigParameter(models.Model):
    _inherit = "ir.config_parameter"

    _REMINDER_KEYS = {
        "anniversary_remind.lead_days",
        "anniversary_remind.fallback_user_id",
    }

    def _check_reminder_parameter_access(self, keys):
        if not self._REMINDER_KEYS.intersection(keys):
            return
        if self.env.su or self.env.user.has_group("sales_team.group_sale_manager"):
            return
        raise AccessError(
            self.env._("Only CRM managers can change anniversary reminder settings.")
        )

    @api.model_create_multi
    def create(self, values_list):
        self._check_reminder_parameter_access(
            [values.get("key") for values in values_list]
        )
        return super().create(values_list)

    def write(self, values):
        keys = self.mapped("key")
        if "key" in values:
            keys.append(values["key"])
        self._check_reminder_parameter_access(keys)
        return super().write(values)

    def unlink(self):
        self._check_reminder_parameter_access(self.mapped("key"))
        return super().unlink()

    @api.model
    def set_param(self, key, value):
        self._check_reminder_parameter_access([key])
        return super().set_param(key, value)
