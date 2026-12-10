export function timesheetWorkflowActions(win) {
	return win.cur_frm?.page?.inner_toolbar?.find(".dinext-timesheet-workflow-action") || win.$();
}

export function timesheetWorkflowControl(win, action) {
	if (action === "Help") {
		return win.cur_frm?.page?.inner_toolbar?.find(".dinext-timesheet-workflow-help") || win.$();
	}
	return timesheetWorkflowActions(win).filter((_index, element) => element.textContent.trim() === win.__(action));
}
