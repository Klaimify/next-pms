import frappe
from erpnext import get_default_company
from frappe.tests import IntegrationTestCase

from next_pms.next_projects.api.project import (
    FINANCIAL_LIST_KEYS,
    get_project_sidebar,
    get_project_tracking,
    get_projects_view,
)
from next_pms.permissions.capabilities import (
    ALL,
    PROJECT_TASK_USER,
    REPORTS,
    capability_scope,
    get_missing_manager_role,
    has_capability,
)
from next_pms.permissions.docperms import apply_permissions
from next_pms.timesheet.api.utils import employee_has_higher_access, get_timesheet_approver_users
from next_pms.tests.utils import make_employee

USER = "ptu@klaimify.test"
REPORT = "ptu.report@klaimify.test"
OTHER = "ptu.other@klaimify.test"


class TestProjectTaskUser(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        apply_permissions()
        cls.manager = make_employee(USER)
        frappe.get_doc("User", USER).add_roles(PROJECT_TASK_USER)
        cls.report = make_employee(REPORT, reports_to=cls.manager)
        cls.other = make_employee(OTHER)
        cls.project = frappe.db.get_value("Project", {"project_name": "PTU Project"}) or (
            frappe.get_doc(
                {
                    "doctype": "Project",
                    "project_name": "PTU Project",
                    "company": get_default_company(),
                    "estimated_costing": 5000,
                    "custom_billing_type": "Non-Billable",
                    "custom_project_manager": USER,
                }
            )
            .insert()
            .name
        )

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_scopes_stop_at_direct_reports_and_exclude_money(self):
        for capability in ("projects_page", "manage_allocations"):
            self.assertEqual(capability_scope(capability, USER), ALL)
        for capability in ("approve_week", "team_timesheet_pages", "view_others_timesheets"):
            self.assertEqual(capability_scope(capability, USER), REPORTS)
        for capability in (
            "view_project_financials",
            "view_cost_and_invoice_burn",
            "edit_project_billing",
            "view_resource_cost",
            "edit_others_time",
            "project_admin",
        ):
            self.assertFalse(has_capability(capability, USER), capability)

    def test_reads_only_direct_reports_time(self):
        frappe.set_user(USER)
        self.assertTrue(employee_has_higher_access(self.report))
        self.assertFalse(employee_has_higher_access(self.other))
        self.assertFalse(employee_has_higher_access(self.report, "write"))

    def test_can_be_project_manager_but_not_a_project_approver(self):
        self.assertIsNone(get_missing_manager_role("custom_project_manager", USER))
        frappe.get_doc(
            {
                "doctype": "Timesheet",
                "employee": self.other,
                "parent_project": self.project,
                "time_logs": [{"task": self._task(), "from_time": "2026-09-07", "hours": 1, "description": "work"}],
            }
        ).insert(ignore_permissions=True)
        self.assertNotIn(USER, get_timesheet_approver_users(self.other, "2026-09-07"))

    def test_list_and_board_carry_no_money(self):
        frappe.set_user(USER)
        row = next(r for r in get_projects_view(search="PTU Project")["data"] if r["name"] == self.project)
        for key in FINANCIAL_LIST_KEYS:
            self.assertIsNone(row[key], key)
        board = get_projects_view(view="kanban", search="PTU Project")
        cards = [card for column in board["data"].values() for card in column]
        self.assertTrue(cards)
        self.assertTrue(all(card["billing_type"] is None for card in cards))

    def test_sidebar_and_tracking_carry_no_money(self):
        frappe.set_user(USER)
        sidebar = get_project_sidebar(self.project)
        self.assertNotIn("burn", sidebar)
        self.assertNotIn("billing_team", sidebar)
        self.assertTrue(all(member["hourly_rate"] is None for member in sidebar["members"]))
        with self.assertRaises(frappe.PermissionError):
            get_project_tracking(self.project)

    def test_cannot_read_cost_fields_from_the_project_itself(self):
        frappe.set_user(USER)
        doc = frappe.get_doc("Project", self.project, check_permission=True)
        doc.apply_fieldlevel_read_permissions()
        self.assertFalse(doc.get("estimated_costing"))

    def test_keeps_allocation_access(self):
        for ptype in ("read", "write", "create", "delete"):
            self.assertTrue(frappe.has_permission("Resource Allocation", ptype, user=USER), ptype)

    def _task(self):
        return frappe.db.get_value("Task", {"project": self.project}) or (
            frappe.get_doc({"doctype": "Task", "subject": "PTU task", "project": self.project}).insert().name
        )
