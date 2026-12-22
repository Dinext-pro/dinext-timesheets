import unittest
from unittest.mock import patch


class TestSubmissionDiscipline(unittest.TestCase):
	def test_deadline_report_filters_timesheets_by_chart_metric(self):
		from dinext_timesheets.dinext_timesheets.report.timesheet_deadline_discipline.timesheet_deadline_discipline import (
			execute,
		)

		result = dict(
			rows=[
				dict(
					timesheet=name,
					author="Author",
					submission_status=status,
					submission_overdue=submission_overdue,
					overdue_timesheet=approval_overdue,
				)
				for name, status, submission_overdue, approval_overdue in [
					("Overdue submission", "Overdue", True, 0),
					("Overdue approval", "On Time", False, 1),
					("Completed late", "Completed Late", False, 0),
				]
			],
			approval_rows=[
				dict(timesheet="Overdue approval", approver="Approver", discipline_status="Overdue"),
				dict(timesheet="Overdue approval", approver="Approver", discipline_status="Overdue"),
				dict(timesheet="Completed late", approver="Approver", discipline_status="Completed Late"),
			],
			submission_percent=50,
			approval_percent=0,
			overdue_timesheets=1,
			overdue_positions=2,
			pending_hours=3,
		)

		for filters, expected, responsible in [
			({"chart_metric": "Submission"}, "Overdue submission", "Author"),
			({"chart_metric": "Approval"}, "Overdue approval", "Approver"),
			({}, "Overdue approval", "Approver"),
		]:
			with (
				self.subTest(filters=filters),
				patch("dinext_timesheets.submission_discipline.summary", return_value=result),
				patch("dinext_common.workflow_approval.email_presentation.full_name", side_effect=str),
			):
				_, rows, _, chart, summaries = execute(filters)
				self.assertEqual([row["timesheet"] for row in rows], [expected])
				self.assertEqual(chart["data"]["labels"], [responsible])
				self.assertEqual(chart["data"]["datasets"][0]["values"], [1])
				self.assertEqual([item["value"] for item in summaries], [50, 0, 1, 2, 3])

	def test_first_submission_result_is_not_replaced_by_resubmission(self):
		from dinext_timesheets.submission_discipline import submission_result

		events = [
			dict(submitted_at="2026-11-09 16:00:00", submission_deadline="2026-11-09", first_submission=1),
			dict(submitted_at="2026-11-12 16:00:00", submission_deadline="2026-11-10", first_submission=0),
		]
		result = submission_result(events, today="2026-11-13", current_deadline="2026-11-10")
		self.assertEqual(result["status"], "On Time")
		self.assertEqual(result["actual"], "2026-11-09 16:00:00")
		self.assertEqual(result["deadline"], "2026-11-09")
		self.assertEqual(result["resubmissions"], 1)

	def test_unknown_history_never_uses_modified_time(self):
		from dinext_timesheets.submission_discipline import submission_result

		result = submission_result(
			[], today="2026-11-13", current_deadline="2026-11-10", current_status="Approved"
		)
		self.assertEqual(result["status"], "Unknown")
		self.assertIsNone(result["actual"])

	def test_historical_rework_without_first_event_is_unknown(self):
		from dinext_timesheets.submission_discipline import submission_result

		result = submission_result(
			[],
			today="2026-11-13",
			current_deadline="2026-11-10",
			current_status="Rework",
			history_tracked=False,
		)
		self.assertEqual(result["status"], "Unknown")

	def test_historical_submission_requires_version_and_complete_assignment_evidence(self):
		from dinext_timesheets.submission_history import proven_submission

		versions = [
			dict(
				name="first",
				creation="2026-11-09 10:00:00",
				owner="author",
				data={"changed": [["ut_status", "Draft", "Pending Approval"]]},
			),
			dict(
				name="later",
				creation="2026-11-12 10:00:00",
				owner="author",
				data={"changed": [["ts_date_of_dispatch", "2026-11-09", "2026-11-12"]]},
			),
		]
		positions = [dict(name="position", creation="2026-11-02 10:00:00")]
		tasks = [
			dict(reference_name="position", workflow_state="Pending Approval", creation="2026-11-09 09:59:00")
		]
		result = proven_submission(versions, positions, tasks, current_deadline="2026-11-12")
		self.assertEqual(result["at"], "2026-11-09 10:00:00")
		self.assertEqual(result["deadline"], "2026-11-09")
		self.assertIsNone(proven_submission(versions, positions, [], current_deadline="2026-11-12"))
