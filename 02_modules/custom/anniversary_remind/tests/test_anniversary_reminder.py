from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAnniversaryReminder(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sales_group = cls.env.ref("sales_team.group_sale_salesman")
        manager_group = cls.env.ref("sales_team.group_sale_manager")
        users = cls.env["res.users"].with_context(no_reset_password=True)
        cls.salesperson = users.create(
            {
                "name": "Anniversary Salesperson",
                "login": "anniversary_salesperson",
                "email": "anniversary_salesperson@example.test",
                "group_ids": [Command.set([sales_group.id])],
            }
        )
        cls.other_salesperson = users.create(
            {
                "name": "Other Anniversary Salesperson",
                "login": "other_anniversary_salesperson",
                "email": "other_anniversary_salesperson@example.test",
                "group_ids": [Command.set([sales_group.id])],
            }
        )
        cls.manager = users.create(
            {
                "name": "Anniversary Manager",
                "login": "anniversary_manager",
                "email": "anniversary_manager@example.test",
                "group_ids": [Command.set([manager_group.id])],
            }
        )
        cls.Reminder = cls.env["anniversary.reminder"]
        cls.Parameter = cls.env["ir.config_parameter"].sudo()

    def setUp(self):
        super().setUp()
        self.Parameter.set_param("anniversary_remind.lead_days", "14")
        self.Parameter.set_param("anniversary_remind.fallback_user_id", "")

    def _today(self):
        return date(2026, 6, 1)

    def _partner(self, *, user=None, offset=14, **values):
        data = {
            "name": "Anniversary Test Partner",
            "birthday": self._today() + timedelta(days=offset),
            "user_id": user.id if user else False,
        }
        data.update(values)
        return self.env["res.partner"].create(data)

    def _tickets(self, partner, *, active_test=True):
        return self.Reminder.with_context(active_test=active_test).search(
            [("partner_id", "=", partner.id)]
        )

    def _activities(self, ticket):
        return self.env["mail.activity"].search(
            [("res_model", "=", "anniversary.reminder"), ("res_id", "=", ticket.id)]
        )

    def _flush_tracking(self):
        self.env.flush_all()
        self.env.cr.precommit.run()

    def _other_company_user(self):
        company = self.env["res.company"].create({"name": "Other Reminder Company"})
        user = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "Other Company Salesperson",
                    "login": "other_company_anniversary_salesperson",
                    "email": "other_company_anniversary_salesperson@example.test",
                    "company_id": company.id,
                    "company_ids": [Command.set([company.id])],
                    "group_ids": [
                        Command.set([self.env.ref("sales_team.group_sale_salesman").id])
                    ],
                }
            )
        )
        return company, user

    def test_assigned_salesperson_cron_and_replay(self):
        """AC-04 AC-07: Cron creates one owned ticket and activity on replay."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        tickets = self._tickets(partner)
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets.state, "todo")
        self.assertEqual(tickets.user_id, self.salesperson)
        self.assertEqual(tickets.company_id, self.salesperson.company_id)
        activities = self._activities(tickets)
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities.user_id, self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        self.assertEqual(self._tickets(partner), tickets)
        self.assertEqual(self._activities(tickets), activities)

    def test_fallback_and_unassigned_partner(self):
        """AC-05 AC-06: Fallback owns a ticket; no owner yields no ticket."""
        assigned = self._partner()
        self.Parameter.set_param(
            "anniversary_remind.fallback_user_id", str(self.salesperson.id)
        )
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(assigned)
        self.assertEqual(len(ticket), 1)
        self.assertEqual(ticket.user_id, self.salesperson)
        self.assertEqual(self._activities(ticket).user_id, self.salesperson)
        missing = self._partner()
        self.Parameter.set_param("anniversary_remind.fallback_user_id", "")
        with self.assertLogs(level="INFO") as logs:
            self.Reminder._cron_create_reminders(today=self._today())
        self.assertFalse(self._tickets(missing))
        self.assertTrue(
            any("no assigned or fallback salesperson" in line for line in logs.output)
        )

    def test_archived_ticket_can_be_replaced_once(self):
        """AC-08 AC-17: Archive permits one replacement but blocks restore."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        old = self._tickets(partner)
        old.with_user(self.manager).write({"active": False})
        self.Reminder._cron_create_reminders(today=self._today())
        new = self._tickets(partner)
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new, old)
        self.assertEqual(len(self._activities(new)), 1)
        self.assertEqual(len(self._activities(old)), 1)
        with self.assertRaises(ValidationError):
            old.with_user(self.manager).write({"active": True})
        self.assertEqual(self._tickets(partner), new)

    def test_ticket_owner_record_rule_and_write_limits(self):
        """AC-12 AC-18: Other salespeople cannot read; owner cannot reassign."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(partner)
        with self.assertRaises(AccessError):
            ticket.with_user(self.other_salesperson).read(["state"])
        with self.assertRaises(AccessError):
            ticket.with_user(self.salesperson).write(
                {"user_id": self.other_salesperson.id}
            )
        with self.assertRaises(AccessError):
            ticket.with_user(self.salesperson).copy(default={"name": "Forbidden"})
        with self.assertRaises(AccessError):
            ticket.with_user(self.salesperson).unlink()
        for values in (
            {"active": False},
            {"company_id": self.salesperson.company_id.id},
            {"event_type": "anniversary_date"},
            {"occurrence_year": ticket.occurrence_year + 1},
        ):
            with self.assertRaises(AccessError):
                ticket.with_user(self.salesperson).write(values)
        self.assertEqual(ticket.user_id, self.salesperson)

    def test_state_transition_and_activity_lifetime(self):
        """AC-14 AC-19: Invalid transitions fail and activities stay open."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(partner)
        activity = self._activities(ticket)
        with self.assertRaises(ValidationError):
            ticket.with_user(self.salesperson).write({"state": "done"})
        ticket.with_user(self.salesperson).action_mark_sent()
        self.assertEqual(ticket.state, "sent")
        self.assertEqual(self._activities(ticket), activity)
        ticket.with_user(self.salesperson).action_mark_done()
        self.assertEqual(ticket.state, "done")
        self.assertEqual(self._activities(ticket), activity)
        with self.assertRaises(ValidationError):
            ticket.with_user(self.salesperson).write({"state": "todo"})

    def test_archived_partner_is_skipped(self):
        """AC-25: Cron ignores archived partners and keeps prior tickets."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(partner)
        partner.active = False
        ticket_count = len(self._tickets(partner, active_test=False))
        self.Reminder._cron_create_reminders(today=self._today())
        self.assertEqual(len(self._tickets(partner, active_test=False)), ticket_count)
        self.assertEqual(self._tickets(partner), ticket)

    def test_manager_settings_default_save_and_validation(self):
        """AC-01 AC-02: Managers save global settings within validated bounds."""
        settings_manager = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "Anniversary Settings Manager",
                    "login": "anniversary_settings_manager",
                    "email": "anniversary_settings_manager@example.test",
                    "group_ids": [
                        Command.set(
                            [
                                self.env.ref("sales_team.group_sale_manager").id,
                                self.env.ref("base.group_system").id,
                            ]
                        )
                    ],
                }
            )
        )
        settings = (
            self.env["res.config.settings"].with_user(settings_manager).create({})
        )
        self.assertEqual(settings.anniversary_remind_lead_days, 14)
        settings.write(
            {
                "anniversary_remind_lead_days": 21,
                "anniversary_remind_fallback_user_id": self.salesperson.id,
            }
        )
        settings.set_values()
        self.assertEqual(self.Parameter.get_param("anniversary_remind.lead_days"), "21")
        self.assertEqual(
            self.Parameter.get_param("anniversary_remind.fallback_user_id"),
            str(self.salesperson.id),
        )
        with self.assertRaises(ValidationError):
            settings.write({"anniversary_remind_lead_days": 366})
        self.other_salesperson.active = False
        with self.assertRaises(ValidationError):
            settings.write(
                {"anniversary_remind_fallback_user_id": self.other_salesperson.id}
            )

    def test_partner_dates_are_editable(self):
        """AC-03: CRM users can read and edit supported partner event dates."""
        partner = self._partner(user=self.salesperson)
        partner.with_user(self.salesperson).write(
            {"anniversary_date": self._today() + timedelta(days=30)}
        )
        values = partner.with_user(self.salesperson).read(
            ["birthday", "anniversary_date"]
        )[0]
        self.assertTrue(values["birthday"])
        self.assertTrue(values["anniversary_date"])

    def test_my_reminders_action_and_chatter(self):
        """AC-11: My Reminders filters owner; state changes add chatter."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(partner)
        action = self.env.ref(
            "anniversary_remind.anniversary_remind_action_my_reminders"
        )
        self.assertIn("('user_id', '=', uid)", action.domain)
        self.assertEqual(action.view_mode, "kanban,list,form")
        self._flush_tracking()
        before = len(ticket.message_ids)
        ticket.with_user(self.salesperson).action_mark_sent()
        self._flush_tracking()
        self.assertGreater(len(ticket.message_ids), before)
        self.assertEqual(len(self._activities(ticket)), 1)

    def test_manager_duplicate_create_is_rejected(self):
        """AC-23: Manager creation cannot duplicate an active event key."""
        partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(partner)
        with self.assertRaises(ValidationError):
            ticket.with_user(self.manager).copy(default={"name": "Duplicate event"})
        second_partner = self._partner(user=self.salesperson)
        self.Reminder._cron_create_reminders(today=self._today())
        second_ticket = self._tickets(second_partner)
        with self.assertRaises(ValidationError):
            second_ticket.with_user(self.manager).write({"partner_id": partner.id})
        self.assertEqual(self._tickets(partner), ticket)
        self.assertEqual(len(self._activities(ticket)), 1)

    def test_non_manager_cannot_change_parameters(self):
        """AC-24: Direct settings parameter writes reject CRM users."""
        old = self.Parameter.get_param("anniversary_remind.lead_days")
        with self.assertRaises(AccessError):
            self.env["ir.config_parameter"].with_user(self.salesperson).set_param(
                "anniversary_remind.lead_days", "30"
            )
        parameter = self.Parameter.search(
            [("key", "=", "anniversary_remind.lead_days")], limit=1
        )
        with self.assertRaises(AccessError):
            parameter.with_user(self.salesperson).write({"key": "other.setting"})
        settings = self.env["res.config.settings"].create({})
        settings.anniversary_remind_lead_days = 30
        with self.assertRaises(AccessError):
            settings.with_user(self.salesperson).set_values()
        self.assertEqual(self.Parameter.get_param("anniversary_remind.lead_days"), old)

    def test_manager_is_limited_to_allowed_companies(self):
        """AC-13: Manager archives local tickets but cannot read other companies."""
        partner = self._partner(user=self.salesperson)
        other_company, other_user = self._other_company_user()
        other_partner = self._partner(user=other_user)
        self.Reminder._cron_create_reminders(today=self._today())
        local_ticket = self._tickets(partner)
        remote_ticket = self._tickets(other_partner)
        self.assertEqual(remote_ticket.company_id, other_company)
        manager = self.manager.with_context(
            allowed_company_ids=[self.manager.company_id.id]
        )
        local_state = local_ticket.with_user(manager).read(["state"])[0]["state"]
        self.assertEqual(local_state, "todo")
        with self.assertRaises(AccessError):
            remote_ticket.with_user(manager).read(["state"])
        local_ticket.with_user(manager).write({"active": False})
        self.assertFalse(local_ticket.active)

    def test_inaccessible_partner_company_is_skipped(self):
        """AC-16: Cron skips an owner outside the partner's company."""
        other_company, _other_user = self._other_company_user()
        partner = self._partner(user=self.salesperson, company_id=other_company.id)
        self.Reminder._cron_create_reminders(today=self._today())
        self.assertFalse(self._tickets(partner))

    def test_partner_record_rule_blocks_reminder(self):
        """AC-16: Cron checks the chosen salesperson's partner read rule."""
        partner = self._partner(user=self.salesperson)
        self.env["ir.rule"].create(
            {
                "name": "Hide anniversary test partner from salespeople",
                "model_id": self.env.ref("base.model_res_partner").id,
                "domain_force": f"[('id', '!=', {partner.id})]",
            }
        )
        with self.assertRaises(AccessError):
            partner.with_user(self.salesperson).check_access("read")
        self.Reminder._cron_create_reminders(today=self._today())
        self.assertFalse(self._tickets(partner))

    def test_manager_cannot_mismatch_ticket_and_salesperson_company(self):
        """AC-22 AC-23: The ticket company matches the owner's main company."""
        partner = self._partner(user=self.salesperson)
        other_company, other_user = self._other_company_user()
        other_user.write({"company_ids": [Command.link(self.env.company.id)]})
        self.Reminder._cron_create_reminders(today=self._today())
        ticket = self._tickets(partner)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            ticket.with_user(self.manager).write({"user_id": other_user.id})
        self.assertEqual(ticket.company_id, self.salesperson.company_id)
        self.assertNotEqual(ticket.company_id, other_company)

        fresh_partner = self._partner(user=other_user)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.Reminder.with_user(self.manager).create(
                {
                    "name": "Mismatched company",
                    "partner_id": fresh_partner.id,
                    "event_type": "birthday",
                    "occurrence_date": self._today() + timedelta(days=14),
                    "occurrence_year": self._today().year,
                    "reminder_date": self._today(),
                    "user_id": other_user.id,
                    "company_id": self.env.company.id,
                }
            )

    def test_invalid_assigned_user_does_not_use_fallback(self):
        """AC-20: Non-CRM assigned users skip without fallback substitution."""
        internal_group = self.env.ref("base.group_user")
        non_crm = (
            self.env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "Non CRM Anniversary User",
                    "login": "non_crm_anniversary_user",
                    "email": "non_crm_anniversary_user@example.test",
                    "group_ids": [Command.set([internal_group.id])],
                }
            )
        )
        partner = self._partner(user=non_crm)
        self.Parameter.set_param(
            "anniversary_remind.fallback_user_id", str(self.salesperson.id)
        )
        self.Reminder._cron_create_reminders(today=self._today())
        self.assertFalse(self._tickets(partner))

    def test_new_owner_company_gets_own_ticket(self):
        """AC-22: A changed owner creates one ticket in each main company."""
        partner = self._partner(user=self.salesperson)
        other_company, other_user = self._other_company_user()
        self.Reminder._cron_create_reminders(today=self._today())
        first = self._tickets(partner)
        partner.user_id = other_user
        self.Reminder._cron_create_reminders(today=self._today())
        tickets = self._tickets(partner)
        self.assertEqual(len(tickets), 2)
        second = tickets - first
        self.assertEqual(second.company_id, other_company)
        self.assertEqual(first.user_id, self.salesperson)
        self.assertEqual(len(self._activities(first)), 1)
        self.assertEqual(len(self._activities(second)), 1)
        self.Reminder._cron_create_reminders(today=self._today())
        self.assertEqual(self._tickets(partner), tickets)
