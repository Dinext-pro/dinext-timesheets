from dinext_timesheets.setup.empty_timesheet_workflows import seed


def execute():
	from dinext_common.workflow_approval.metadata import ensure_workflow_candidate_fields
	from dinext_common.workflow_approval.scenarios.metadata import ensure_fields

	ensure_fields()
	ensure_workflow_candidate_fields()
	seed()
