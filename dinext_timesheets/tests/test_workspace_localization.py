# ruff: noqa: RUF001 -- Cyrillic workspace labels are part of the tested contract.
import csv
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch


class TestWorkspaceLocalization(unittest.TestCase):
	def test_export_resolves_translated_labels_and_links(self):
		app = Path(__file__).resolve().parents[1]
		documents = {
			"dinext_common": ("My Approvals", "my_approvals", 8),
			"dinext_timesheets": ("My Timesheets", "my_timesheets", 26),
		}
		name, slug, card_count = documents[app.name]
		path = app / app.name / "workspace" / slug / f"{slug}.json"
		self.assertTrue(path.is_file(), f"Expected English Workspace export at {path}")
		workspace = json.loads(path.read_text())
		with (app / "translations" / "ru.csv").open() as stream:
			translations = {row[0]: row[1] for row in csv.reader(stream) if len(row) > 1 and row[1]}
		self.assertEqual([workspace[k] for k in ("name", "label", "title")], [name] * 3)
		self.assertEqual(len(workspace["number_cards"]), card_count)
		widgets = {
			"number_card": ("number_cards", "number_card_name"),
			"chart": ("charts", "chart_name"),
			"shortcut": ("shortcuts", "shortcut_name"),
		}
		for block in json.loads(workspace["content"]):
			kind, data = block["type"], block["data"]
			if kind == "header":
				label = re.sub(r"<[^>]+>", "", data["text"])
			elif kind in widgets:
				table, field = widgets[kind]
				label = data[field]
				self.assertEqual(sum(row["label"] == label for row in workspace[table]), 1, label)
				russian = translations[label]
				self.assertEqual(
					sum(translations[row["label"]] == russian for row in workspace[table]), 1, label
				)
			else:
				continue
			self.assertTrue(label.isascii(), label)
			self.assertRegex(translations[label], r"[А-Яа-яЁё]")

	def test_layout_migration_loads_missing_widgets_before_saving(self):
		from dinext_timesheets.patches.v1_0 import restore_standard_my_timesheets_layout as migration

		app = Path(__file__).resolve().parents[1]
		definition = app / app.name / "workspace/my_timesheets/my_timesheets.json"
		workspace = Mock(public=1, for_user=None, module="Dinext Timesheets", content="[]")
		missing = {
			("Number Card", "Всего заявок на расходы"): "dinext_projects_pl",
			("Number Card", "On-time Timesheet Submissions"): "dinext_timesheets",
			("Dashboard Chart", "Overdue Timesheet Submissions by Author"): "dinext_timesheets",
		}
		pending = set(missing)
		owners = {
			(module, migration.frappe.scrub(doctype), migration.frappe.scrub(name)): (doctype, name)
			for (doctype, name), module in missing.items()
		}

		def reload_widget(module, folder, slug, *, force):
			self.assertTrue(force)
			pending.remove(owners[(module, folder, slug)])

		def save_workspace(*, ignore_permissions):
			self.assertTrue(ignore_permissions)
			self.assertEqual(pending, set())

		workspace.save.side_effect = save_workspace
		with TemporaryDirectory() as directory:
			root = Path(directory)
			for module, folder, slug in owners:
				fixture = root / module / folder / slug / f"{slug}.json"
				fixture.parent.mkdir(parents=True)
				fixture.touch()
			with (
				patch.object(migration, "_is_earlier_standard", return_value=True),
				patch.object(
					migration.frappe, "db", Mock(exists=lambda doctype, name: (doctype, name) not in pending)
				),
				patch.object(migration.frappe, "get_doc", return_value=workspace),
				patch.object(migration.frappe, "get_app_path", return_value=definition),
				patch.object(
					migration.frappe, "get_module_path", side_effect=lambda *parts: root.joinpath(*parts)
				),
				patch.object(migration.frappe, "reload_doc", side_effect=reload_widget),
			):
				migration.execute()
		workspace.save.assert_called_once()
