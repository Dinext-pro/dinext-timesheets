// Copyright (c) 2026, Dinext and contributors
// For license information, please see license.txt

frappe.ui.form.on("User Timesheet Position", {
	refresh(frm) {
		const timesheet = frm.doc.user_timesheet;
		if (frm.is_new() || !timesheet) return;
		frappe.route_flags.replace_route = true;
		frappe.set_route("Form", "User Timesheet", timesheet);
	},
});
