def execute():
	from dinext_timesheets.submission_history import backfill_submission_events

	backfill_submission_events()
