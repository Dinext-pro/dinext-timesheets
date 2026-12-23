import json
from pathlib import Path
from unittest import TestCase


class TestIssueFormLayout(TestCase):
	def test_reference_section_has_its_own_tab(self):
		fixture = Path(__file__).resolve().parents[1] / "fixtures" / "property_setter.json"
		orders = [
			row
			for row in json.loads(fixture.read_text(encoding="utf-8"))
			if row["doc_type"] == "Issue" and row["property"] == "field_order"
		]
		self.assertEqual([row["name"] for row in orders], ["Issue-main-field_order"])
		order = json.loads(orders[0]["value"])
		self.assertEqual(len(order), len(set(order)))
		tabs = (
			"custom_issue_properties",
			"custom_sla",
			"custom_response__resolution",
			"custom_gitlab_tab",
			"custom_reference",
		)
		self.assertEqual(tuple(field for field in order if field in tabs), tabs)
		self.assertLess(order.index("custom_git_discrepancy_flags"), order.index("custom_reference"))
		self.assertLess(order.index("custom_reference"), order.index("additional_info"))
		for field in ("contact", "email_account", "project", "company"):
			self.assertIn(field, order[order.index("additional_info") + 1 :])
