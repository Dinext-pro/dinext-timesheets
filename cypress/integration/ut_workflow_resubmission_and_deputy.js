import { timesheetWorkflowControl } from "../support/timesheet_workflow.js";

const applyPositions = "dinext_timesheets.workflow_approval.apply_timesheet_position_action";
const positionActions = "dinext_timesheets.workflow_approval.get_timesheet_position_actions";
const impersonateUser = "frappe.core.doctype.user.user.impersonate";
const whoAmI = "/api/method/frappe.auth.get_logged_user";
const fixtureTimeout = { timeout: 300000 };
const captureScreenshots = Cypress.env("workflowScreenshots") !== false;

function openTimesheet(data, credentials) {
	if (credentials) cy.login(credentials.user, credentials.password);
	cy.openDesk(`/app/user-timesheet/${encodeURIComponent(data.parent)}`);
	cy.window().should((win) => {
		expect(win.cur_frm?.doc?.name).to.equal(data.parent);
		expect(win.cur_frm.ut?.table).to.exist;
		expect(win.cur_frm.ts_positions.map((row) => row.name)).to.have.members(data.positions);
	});
}

function seeStates(data, parentState, positionStates, screenshot) {
	cy.window().should((win) => {
		const form = win.cur_frm;
		expect(form?.doc?.ut_status).to.equal(parentState);
		expect(form.page.wrapper[0].inert).to.equal(false);
		for (const [index, name] of data.positions.entries()) {
			expect(form.ts_positions.find((row) => row.name === name)?.status).to.equal(positionStates[index]);
		}
	});
	if (screenshot && captureScreenshots) cy.screenshot(screenshot, { capture: "viewport" });
}

function submitDecision(action, options, retry = true) {
	const alias = `timesheet-decision-${options.step}${retry ? "" : "-retry"}`;
	cy.intercept("POST", `**/api/method/${applyPositions}`).as(alias);
	cy.window().then((win) => win.frappe.after_ajax());
	cy.clickWorkflowAction(action, captureScreenshots ? options.before : undefined);
	if (options.comment) {
		cy.get(".modal:visible .btn-primary").should("be.disabled");
		cy.get(".modal:visible textarea[data-fieldname='comment']").type(options.comment).blur();
		if (options.dialog && captureScreenshots) cy.screenshot(options.dialog, { capture: "viewport" });
		cy.contains(".modal:visible button.btn-primary", "Apply").should("not.be.disabled").click();
	}
	return cy.wait(`@${alias}`).then(({ response }) => {
		if (retry && response.statusCode === 503 && response.body?.exc_type === "WorkflowTemporarilyUnavailableError") {
			cy.log("Retrying a decision rolled back after a database lock");
			cy.reload();
			return submitDecision(action, options, false);
		}
		expect(response.statusCode, "Timesheet decision response").to.equal(200);
		expect(response.body.message.failed, JSON.stringify(response.body.message.failed)).to.deep.equal([]);
		return response.body.message;
	});
}

context("Resubmitting a partially rejected Timesheet", () => {
	afterEach(() => cy.task("timesheetResubmissionCleanup", null, fixtureTimeout));

	it("keeps the unchanged project's restored approval while the other project waits", () => {
		cy.task("timesheetResubmissionSeed", null, fixtureTimeout).then((data) => {
			const dashboardMethods = [
				"dinext_common.workflow_approval.api.get_workflow_comments",
				"dinext_common.workflow_approval.api.get_pending_approvers",
				"dinext_timesheets.deadlines.get_deadline_state",
				"dinext_timesheets.workflow_approval.get_timesheet_rebuild_rounds",
			];
			for (const [index, method] of dashboardMethods.entries()) {
				cy.intercept("POST", `**/api/method/${method}`).as(`opening-dashboard-${index}`);
			}
			openTimesheet(data, data.owner);
			seeStates(data, "Rejected", ["Approved", "Rejected"], "04-partially-rejected-timesheet");
			cy.window().should((win) => expect(win.cur_frm._ut_load_promise).to.equal(null));
			for (const index of dashboardMethods.keys()) {
				cy.get(`@opening-dashboard-${index}.all`).should("have.length", 1);
			}
			submitDecision(data.edit, { step: "return", before: "05-return-to-editing" });
			seeStates(data, "Rework", ["Editing", "Editing"]);
			submitDecision(data.submit, { step: "resubmit", before: "06-resubmit-from-editing" });
			seeStates(data, "Pending Approval", ["Approved", "Pending Approval"], "07-resubmitted-timesheet");
			cy.reload();
			seeStates(data, "Pending Approval", ["Approved", "Pending Approval"]);
		});
	});
});

context("Timesheet voting in an existing Login As session", () => {
	afterEach(() => cy.task("timesheetDeputyCleanup", null, fixtureTimeout));

	it("uses the effective approver until the session ends after removing the grant", () => {
		cy.task("timesheetDeputySeed", null, fixtureTimeout).then((data) => {
			cy.intercept("POST", `**/api/method/${positionActions}`).as("observerActions");
			openTimesheet(data, { user: data.observer, password: data.password });
			cy.wait("@observerActions").then(({ response }) => {
				expect(response.statusCode).to.equal(200);
				expect(response.body.message.actions.map(({ action }) => action)).not.to.include(data.action);
			});
			cy.window().should((win) => expect(timesheetWorkflowControl(win, data.action)).to.have.length(0));
			cy.call("dinext_common.workflow_approval.api.vote", {
				task_name: data.other_tasks[0], transition_uuid: data.uuids[0], comment: "Outside the approver list",
			}, { failOnStatusCode: false }).its("status").should("equal", 403);

			cy.login(data.deputy.user, data.deputy.password);
			cy.request({ url: "/app", log: false }).then(({ body }) => {
				const csrf = /frappe\.csrf_token\s*=\s*"([^"]+)"/u.exec(body)?.[1];
				expect(Boolean(csrf && csrf !== "None"), "Desk session established").to.equal(true);
				return cy.request({ url: `/api/method/${impersonateUser}`, method: "POST", log: false,
					headers: { "X-Frappe-CSRF-Token": csrf },
					body: { user: data.other, reason: "Synthetic Timesheet delegation check" } });
			});
			cy.request(whoAmI).its("body.message").should("equal", data.other);
			cy.task("timesheetDeputyRevoke", data.grant, fixtureTimeout).its("removed").should("equal", true);
			cy.request(whoAmI).its("body.message").should("equal", data.other);
			openTimesheet(data);
			submitDecision(data.action, { step: "deputy-votes", comment: "Decision from the existing Login As session",
				before: "08-deputy-after-removal", dialog: "09-deputy-comment" });
			seeStates(data, "Rejected", [data.target_state, data.target_state], "10-deputy-approval-and-rollup");
			for (const task of data.other_tasks) {
				cy.call("frappe.client.get", { doctype: "Workflow Task", name: task }).its("body.message")
					.should("include", { status: "Completed", performed_by: data.deputy.user, performed_as: data.other });
			}
			cy.openDesk(`/app/workflow-task/${encodeURIComponent(data.other_tasks[0])}`);
			cy.window().should((win) => expect(win.cur_frm?.doc?.name).to.equal(data.other_tasks[0]));
			if (captureScreenshots) {
				cy.get(".page-container:visible [data-fieldname='performed_by']").first().scrollIntoView();
				cy.screenshot("11-deputy-workflow-task-audit", { capture: "viewport" });
			}
		});
	});
});
