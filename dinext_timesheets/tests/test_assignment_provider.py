from unittest import TestCase
from unittest.mock import Mock, patch

from dinext_timesheets.dinext_timesheets.user_timesheet import copy_positions, tasks


class TestAssignmentProvider(TestCase):
    def test_published_assignment_is_unchanged_without_provider(self):
        frappe = Mock()
        frappe.get_hooks.return_value = []
        with patch.object(tasks, "frappe", frappe):
            self.assertEqual(tasks.assignment_source("Issue", "ITEM", "owner", 1), ("Issue", "ITEM", 1))

    def test_provider_routes_approval_and_keeps_the_original_copy_key(self):
        frappe = Mock()
        frappe.get_hooks.return_value = ["fixture"]
        provider = frappe.get_attr.return_value
        provider.return_value = ("HD Ticket", "42", 1)
        tree = [{"Customer": [{"name": "PROJECT", "tasks_issues": [{"tsdoctype": "Issue", "name": "ITEM"}]}]}]
        with patch.object(tasks, "frappe", frappe):
            self.assertEqual(tasks.assignment_source("Issue", "ITEM", "owner", 1), ("HD Ticket", "42", 1))
            self.assertEqual(copy_positions._valid_items_from_tree(tree, "owner"), {("Issue", "ITEM", "PROJECT")})
            provider.return_value = None
            self.assertEqual(copy_positions._valid_items_from_tree(tree, "owner"), set())
