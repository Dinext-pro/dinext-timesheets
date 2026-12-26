"""Permission, date, dashboard and denominator checks for the four Portal widgets."""

import unittest
from datetime import date
from unittest.mock import Mock, patch

import frappe

from dinext_timesheets import dashboard
from dinext_timesheets import portal_timesheets as portal
from dinext_timesheets.timesheet_status import (
	APPROVED_TIMESHEET_STATUSES,
	PARENT_APPROVED,
	PARENT_DRAFT,
	PARENT_PENDING,
)

JAN = date(2027, 1, 1)
FEB = date(2027, 2, 1)
TODAY = date(2027, 1, 15)
EMPLOYEE = frappe._dict(name="E1", employee_name="Member", user_id="member")
REPORT = frappe._dict(name="E2", employee_name="Indirect", user_id="indirect")
PLANS = {"member": [(JAN, None, 70), (TODAY, None, 0)], "indirect": [(JAN, None, 20)]}


def sheet(name, user="member", day=JAN, status=PARENT_APPROVED, norm=40, plan=30, actual=35):
	return frappe._dict(
		name=name,
		timesheet_from=user,
		ts_valid_from=day,
		ts_valid_for=FEB,
		ut_status=status,
		total_hours_to_work=norm,
		total_hours_worked=norm,
		utilization_hours_plan=plan,
		total_hours_utilized=actual,
	)


class TestCabinetTotals(unittest.TestCase):
	def test_shortfall_option_accepts_zero_and_fractional_points(self):
		self.assertEqual(portal._utilization_shortfall(0), 0)
		self.assertEqual(portal._utilization_shortfall("2.5"), 2.5)
		for value in (None, "", "bad", -1, 101, "NaN"):
			self.assertEqual(portal._utilization_shortfall(value), 5)

	def test_weighted_approved_hours_use_matching_rows(self):
		rows = [
			sheet("S1"),
			sheet("S2", "indirect", status=APPROVED_TIMESHEET_STATUSES[-1], norm=10, plan=5, actual=3),
			sheet("pending", status=PARENT_PENDING, actual=100),
			sheet("missing-plan", plan=None),
			sheet("missing-actual", actual=None),
			sheet("missing-norm", norm=None),
			sheet("not-yet-effective", day=date(2026, 12, 31)),
			sheet("no-worker", "other"),
		]
		self.assertEqual(
			portal.utilization_totals(rows, PLANS),
			{
				"compared": 2,
				"norm": 50,
				"plan_hours": 35,
				"actual_hours": 38,
				"plan": 70,
				"actual": 76,
				"variance": 6,
				"fulfillment": 108.57,
			},
		)

	def test_zero_plan_and_zero_norm_are_not_missing(self):
		zero_plan = portal.utilization_totals([sheet("S1", day=TODAY, plan=0, actual=4)], PLANS)
		self.assertEqual((zero_plan["plan"], zero_plan["actual"], zero_plan["variance"]), (0, 10, 10))
		self.assertIsNone(zero_plan["fulfillment"])
		zero_norm = portal.utilization_totals([sheet("S2", norm=0, plan=0, actual=0)], PLANS)
		self.assertEqual(zero_norm["actual_hours"], 0)
		self.assertIsNone(zero_norm["actual"])
		self.assertIsNone(zero_norm["plan"])
		self.assertIsNone(zero_norm["variance"])
		self.assertIsNone(portal.utilization_totals([], PLANS)["actual_hours"])

	def test_history_ranges_and_invalid_input(self):
		self.assertEqual(portal._month("2027-01-28", TODAY), JAN)
		self.assertEqual(portal._month("2027-02", TODAY), FEB)
		for value in (None, "", [], {"month": "2027-02"}, "2027-13", "2222-01"):
			self.assertEqual(portal._month(value, TODAY), JAN)
		self.assertEqual(portal.effective_plan(PLANS["member"], JAN), 70)
		self.assertEqual(portal.effective_plan(PLANS["member"], TODAY), 0)
		self.assertIsNone(portal.effective_plan([(JAN, TODAY, 50)], FEB))
		self.assertIsNone(portal.effective_plan([(JAN, None, None)], JAN))

	def test_provider_preserves_hub_and_adds_separate_options(self):
		if "dinext_portal" not in frappe.get_installed_apps():
			self.assertEqual(dashboard.provide()["sources"]["Dinext"]["items"], dashboard.CARDS)
			self.assertNotIn("patches", dashboard.provide())
			registry = Mock(CABINET="My Cabinet", TEAM="My Team")
			registry.field.side_effect = lambda name, *a, **kw: {"fieldname": name}
			with patch.object(frappe, "_", side_effect=lambda text, **kwargs: text):
				provider = dashboard.cabinet_widgets(registry)
		else:
			from dinext_portal.integrations import registry

			with patch.object(registry, "INSIGHTS_VERSION", 0, create=True):
				self.assertEqual(dashboard.provide()["sources"]["Dinext"]["items"], dashboard.CARDS)
				self.assertNotIn("patches", dashboard.provide())
			with (
				patch.object(registry, "INSIGHTS_VERSION", 1, create=True),
				patch.object(registry, "_", side_effect=lambda text: text),
				patch.object(frappe, "_", side_effect=lambda text, **kwargs: text),
			):
				provider = dashboard.provide()
		self.assertEqual(
			{p["id"] for p in provider["patches"]},
			{"cabinet-utilization", "team-utilization", "cabinet-time", "team-time"},
		)
		for row in provider["patches"]:
			self.assertEqual(row["action"], "add")
			kind = provider["types"][row["values"]["kind"]]
			self.assertTrue(hasattr(portal, kind["load"].split(".")[-1]))
			fields = {field["fieldname"] for field in kind["fields"]}
			self.assertTrue({"month", "show_details", "items", "show_links", "show_chart"} <= fields)
			self.assertIn("months" if row["id"].endswith("utilization") else "status", fields)
			self.assertEqual("utilization_shortfall" in fields, row["id"].endswith("utilization"))


class TestCabinetScope(unittest.TestCase):
	def setUp(self):
		super().setUp()
		self.rows = []
		self.db = Mock(session=frappe._dict(user="member"))
		self.db.has_permission.return_value = True
		self.db.db.exists.return_value = True
		self.data = Mock()
		self.data.item_limit.side_effect = lambda options, default: options.get("items", default)
		self.data.read.side_effect = lambda *args, **kwargs: self.rows
		self.data.employee_photos.return_value = {"E1": "/files/m.png"}
		self.widgets = Mock()
		self.widgets.actor.return_value = EMPLOYEE
		self.widgets.list_link.side_effect = lambda label, dt, filters: filters
		self.allowed = Mock(side_effect=lambda dt, names: set(names) - {"denied", "E3"})
		for name, replacement in {
			"frappe": self.db,
			"getdate": lambda day=None: frappe.utils.getdate(day) if day else TODAY,
			"data": self.data,
			"widgets": self.widgets,
			"_": lambda text, **kwargs: text,
			"_readable": self.allowed,
		}.items():
			p = patch.object(portal, name, replacement)
			p.start()
			self.addCleanup(p.stop)
		# Each case gets an independent request, including when run from an initialized bench.
		for name in ("_members", "_sheets", "_worker_plans"):
			p = patch.object(portal, name, getattr(portal, name).__wrapped__)
			p.start()
			self.addCleanup(p.stop)

	def test_worker_and_child_fields_are_checked_before_plan_read(self):
		self.rows = [
			frappe._dict(name="visible", wuser="member", wvalid_from=JAN, wvalid_for=TODAY),
			frappe._dict(name="denied", wuser="indirect", wvalid_from=JAN),
		]
		meta = self.db.get_meta.return_value
		meta.get_field.return_value = frappe._dict(permlevel=0, options=portal.PLAN)
		meta.get_permitted_fieldnames.return_value = [
			"wuser",
			"wvalid_from",
			"wvalid_for",
			"util_valid_from",
			"utilization",
		]
		self.db.get_list.return_value = [
			frappe._dict(parent="visible", util_valid_from=TODAY, utilization=0),
			frappe._dict(parent="visible", util_valid_from=date(2026, 12, 10), utilization=60),
		]
		plans = portal._worker_plans("manager", ("member", "indirect"))
		self.assertEqual(self.db.get_list.call_args.kwargs["filters"]["parent"], ["in", ["visible"]])
		self.assertEqual(self.db.get_list.call_args.kwargs["parent_doctype"], "Worker")
		self.assertEqual(set(plans), {"member"})
		self.assertEqual(portal.effective_plan(plans["member"], TODAY), 0)
		self.assertEqual(portal.effective_plan(plans["member"], JAN), 60)
		self.assertIsNone(portal.effective_plan(plans["member"], FEB))
		self.assertIsNone(portal.effective_plan(plans["member"], date(2026, 12, 28)))
		meta.get_permitted_fieldnames.return_value.remove("utilization")
		self.assertEqual(portal._worker_plans("manager", ("member",)), {})
		self.db.get_list.assert_called_once()

	def test_period_history_uses_start_date_and_current_user_only(self):
		self.rows = [
			sheet("own"),
			sheet("denied"),
			sheet("future", day=FEB),
			sheet("other", "indirect"),
			sheet("last", day=date(2026, 12, 30)),
		]
		plans = {"member": [(date(2026, 12, 1), None, 70)]}
		with patch.object(portal, "_worker_plans", return_value=plans):
			result = portal.personal_utilization("My Cabinet", {"user": "indirect"})
		self.assertEqual(result["month"], "2027-01-01")
		self.assertEqual(result["previous"], "2026-12-01")
		self.assertEqual(result["next"], "2027-02-01")
		self.assertEqual(result["list"]["name"], ["in", ["own"]])
		self.assertEqual(result["actual"], 87.5)
		self.assertEqual(result["plan"], 75)
		self.assertEqual([point["actual"] for point in result["trend"]], [None] * 4 + [87.5, 87.5])
		self.assertEqual(self.data.read.call_count, 2)
		for call in self.data.read.call_args_list:
			self.assertEqual(call.args[2]["timesheet_from"], ["in", ("member",)])

	def test_no_approval_shows_effective_plan_and_never_substitutes_zero(self):
		self.rows = [sheet("draft", status=PARENT_DRAFT)]
		with patch.object(portal, "_worker_plans", return_value=PLANS):
			result = portal.personal_utilization("My Cabinet", {"months": 2})
		self.assertEqual(result["effective"], [0])
		self.assertEqual(result["approved"], 0)
		self.assertIsNone(result["actual_hours"])
		self.assertIsNone(result["plan"])
		self.assertEqual(result["details"][0]["sheets"][0]["status"], PARENT_DRAFT)
		self.assertEqual(len(result["trend"]), 2)

	def test_team_coverage_counts_people_before_details_and_excludes_unreadable_documents(self):
		self.db.session.user = "manager"
		self.widgets.team.return_value = {
			"E1": EMPLOYEE,
			"E2": REPORT,
			"E3": frappe._dict(user_id="hidden"),
			"E4": frappe._dict(name="E4", user_id=None, employee_name="No account"),
		}
		self.rows = [
			sheet("A"),
			sheet("B", day=TODAY),
			sheet("C", "indirect", status=PARENT_PENDING),
			sheet("denied", "indirect"),
			sheet("outside", "hidden"),
			sheet("own", "manager"),
		]
		with patch.object(portal, "_worker_plans", return_value=PLANS):
			result = portal.team_utilization("My Team", {"items": 1, "show_chart": 0, "employee": "hidden"})
		self.assertEqual((result["approved"], result["compared"], result["members"]), (1, 1, 3))
		self.assertEqual(result["norm"], 80)
		self.assertNotIn("trend", result)
		self.assertEqual(result["limit"], 1)
		self.assertEqual(result["list"]["name"], ["in", ["A", "B", "C"]])
		self.data.employee_photos.assert_called_once_with(("E1", "E2", "E4"))
		self.assertEqual(result["details"][1]["photo"], "/files/m.png")
		self.assertNotIn("hidden", str(result))

	def test_default_utilization_requires_a_current_plan_or_comparable_approved_rows(self):
		self.rows = []
		for plans in ({"member": []}, {"member": [(JAN, JAN, 60)]}, {"member": [(FEB, None, 80)]}):
			with self.subTest(plans=plans), patch.object(portal, "_worker_plans", return_value=plans):
				self.assertIsNone(portal.personal_utilization("My Cabinet", {}))

	def test_time_status_filter_and_source_availability(self):
		self.rows = [sheet("draft", status=PARENT_DRAFT), sheet("approved", norm=120)]
		self.db.db.exists.return_value = False
		self.assertIsNone(portal.personal_utilization("My Cabinet", {}))
		result = portal.personal_time(
			"My Cabinet",
			{
				"show_links": 0,
				"show_details": 0,
				"status": PARENT_DRAFT,
			},
		)
		self.assertEqual(result["worked"], 40)
		self.assertEqual(result["progress"], 100)
		self.assertNotIn("details", result)
		self.assertIsNone(result["list"])
		self.db.has_permission.return_value = False
		self.assertIsNone(portal.personal_time("My Cabinet", {}))
		self.db.has_permission.return_value = True
		self.widgets.actor.return_value = None
		self.assertIsNone(portal.personal_time("My Cabinet", {}))
