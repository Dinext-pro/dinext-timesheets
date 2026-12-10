/** User Timesheet form entry (doctype_js). */
async function loadAndMount(frm) {
	if (!frm || frm.doctype !== "User Timesheet") {
		return;
	}
	if (!window.UserTimesheet?.ensureMounted) {
		return;
	}
	frm._ut_refresh_pending = true;
	if (frm._ut_load_promise) {
		return frm._ut_load_promise;
	}
	frm._ut_load_promise = (async () => {
		try {
			while (frm._ut_refresh_pending) {
				frm._ut_refresh_pending = false;
				try {
					await window.UserTimesheet.ensureMounted(frm);
				} catch (err) {
					console.error("[UserTimesheet] ensureMounted", err);
				}
				try {
					if (window.UserTimesheet.setupFormChrome) {
						await window.UserTimesheet.setupFormChrome(frm);
					}
				} catch (err) {
					console.error("[UserTimesheet] setupFormChrome", err);
				}
				try {
					await window.UserTimesheet.showTimesheetDashboard?.(frm);
				} catch (err) {
					console.error("[UserTimesheet] showTimesheetDashboard", err);
				}
			}
		} catch (err) {
			console.error("[UserTimesheet] loadAndMount", err);
		} finally {
			frm._ut_load_promise = null;
		}
	})();
	return frm._ut_load_promise;
}

document.body.classList.add("ut-hide-desk-sidebar");

const timesheetAssets = frappe.require([
	"/assets/dinext_timesheets/css/user-timesheet.css",
	"/assets/dinext_timesheets/css/timesheet_approvals.css",
	"user-timesheet.bundle.js",
]);

frappe.ui.form.on("User Timesheet", {
	async refresh(frm) {
		if ((frm.is_new() || frm.doc?.__islocal) && !frm.doc.timesheet_from) {
			frm.set_value("timesheet_from", frappe.session.user);
		}
		await timesheetAssets;
		if (!window.UserTimesheet?.ensureMounted) {
			console.error("[UserTimesheet] user-timesheet.bundle: API missing");
			return;
		}
		window.UserTimesheet.applyTimesheetSidebarHide?.();
		const mounted = loadAndMount(frm);
		const finishRefresh = frm._ut_wait_for_workflow_refresh;
		frm._ut_wait_for_workflow_refresh = null;
		finishRefresh?.(mounted);
		return mounted;
	},
	async validate(frm) {
		await timesheetAssets;
		if (frm.is_new() || frm.doc?.__islocal) {
			if (window.UserTimesheet?.validateNewTimesheet) {
				const ok = await window.UserTimesheet.validateNewTimesheet(frm);
				if (ok === false) {
					frappe.validated = false;
				}
			}
			return;
		}
		if (window.UserTimesheet?.saveTimesheetPositions) {
			const ok = await window.UserTimesheet.saveTimesheetPositions(frm);
			if (ok === false) {
				frappe.validated = false;
				return;
			}
		}
		if (frappe.validated !== false && window.UserTimesheet?.alertLimitWarnings) {
			window.UserTimesheet.alertLimitWarnings(frm);
		}
	},
});
