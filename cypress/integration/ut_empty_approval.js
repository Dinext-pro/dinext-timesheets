import { timesheetWorkflowControl } from "../support/timesheet_workflow.js";

const fixtureMethod = "dinext_timesheets.tests.empty_timesheet_ui";
const applyMethod = "dinext_timesheets.workflow_approval.apply_timesheet_position_action";
const sourceApplyMethod = "frappe.model.workflow.apply_workflow";

describe("Empty timesheet schedule eligibility", () => {
	const fixtures = [];

	after(() => {
		for (const fixture of fixtures) {
			cy.task("emptyTimesheetScheduleCleanup", fixture.name, { timeout: 310000 }).should("equal", true);
		}
	});

	it("offers approval for a zero-hour date and withholds it for an uncovered date", () => {
		for (const schedule of ["uncovered", "zero"]) {
			cy.task("emptyTimesheetScheduleSeed", schedule, { timeout: 310000 }).then((fixture) => {
				fixtures.push(fixture);
			});
		}
		cy.then(() => {
			const [uncovered, covered] = fixtures;
			cy.login(uncovered.user, uncovered.password);
			cy.openDesk(`/app/user-timesheet/${encodeURIComponent(uncovered.name)}`);
			cy.window().should((win) => {
				expect(win.cur_frm.doc.name).to.eq(uncovered.name);
				expect(win.cur_frm.doc.empty_timesheet_approval_eligible).to.eq(0);
				expect(timesheetWorkflowControl(win, "Approve").length).to.eq(0);
			});
			cy.login(covered.user, covered.password);
			cy.openDesk(`/app/user-timesheet/${encodeURIComponent(covered.name)}`);
			cy.window().should((win) => {
				expect(win.cur_frm.doc.name).to.eq(covered.name);
				expect(timesheetWorkflowControl(win, "Approve").length).to.eq(1);
			});
			cy.intercept("POST", `**/api/method/${applyMethod}`).as("approveZeroHourTimesheet");
			cy.clickWorkflowAction("Approve");
			cy.wait("@approveZeroHourTimesheet").its("response.statusCode").should("equal", 200);
			cy.window().should((win) => expect(win.cur_frm.doc.ut_status).to.eq("Approved"));
		});
	});
});

function isolatedWorkflow(fixture, name, field, active) {
	const result = { state: "Approved", doc_status: "0", allow_edit: "All" };
	if (field === "custom_empty_timesheet_workflow_state") {
		result.update_field = "ut_status";
		result.update_value = "Approved";
	}
	return {
		doctype: "Workflow",
		workflow_name: name,
		document_type: "User Timesheet",
		workflow_state_field: field,
		is_active: active,
		custom_activation_condition: `doc.name == ${JSON.stringify(fixture.name)} and doc.timesheet_from == ${JSON.stringify(fixture.user)}`,
		states: [{ state: "Draft", doc_status: "0", allow_edit: "All" }, result],
		transitions: [{ state: "Draft", next_state: "Approved", action: "Approve", allowed: "Dinext_Worker" }],
	};
}

describe("Empty timesheet workflow", () => {
	let fixture;
	const reviewWorkflows = [];

	before(() => {
		cy.login();
		cy.openDesk("/app");
		cy.call(`${fixtureMethod}.seed`).then(({ body }) => {
			fixture = body.message;
		});
	});

	after(() => {
		if (fixture) {
			cy.login();
			cy.openDesk("/app");
			for (const name of reviewWorkflows) {
				cy.call("frappe.client.delete", { doctype: "Workflow", name });
			}
			cy.call(`${fixtureMethod}.cleanup`, { name: fixture.name });
		}
	});

	it("hides unsaved actions and approves and reopens a saved empty timesheet", () => {
		cy.then(() => {
			cy.login(fixture.user, fixture.password);
			cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.name)}`);
		});
		cy.window().should((win) => {
			expect(timesheetWorkflowControl(win, "Approve").length).to.eq(1);
		});
		cy.window().then((win) => win.cur_frm.dirty());
		cy.window().should((win) => {
			expect(timesheetWorkflowControl(win, "Approve").length).to.eq(0);
		});
		cy.reload();
		cy.window().should((win) => {
			expect(timesheetWorkflowControl(win, "Approve").length).to.eq(1);
		});

		cy.intercept("POST", `**/api/method/${sourceApplyMethod}`).as("approve");
		cy.get(".actions-btn-group:visible [data-toggle=dropdown]").click();
		cy.screenshot("empty-timesheet-approval-action", { capture: "viewport" });
		cy.window().then((win) => {
			const label = Cypress._.escapeRegExp(win.__("Approve"));
			cy.contains(".actions-btn-group:visible .dropdown-menu a", new RegExp(`^\\s*${label}\\s*$`, "u")).click();
		});
		cy.wait("@approve").should(({ request, response }) => {
			const args = typeof request.body === "string"
				? Object.fromEntries(new URLSearchParams(request.body))
				: request.body;
			const source = typeof args.doc === "string" ? JSON.parse(args.doc) : args.doc;
			expect(source).to.include({ name: fixture.name, doctype: "User Timesheet" });
			expect(args.workflow).to.equal(fixture.workflow);
			expect(args.task_name).to.be.a("string").and.not.be.empty;
			expect(args.transition_uuid).to.be.a("string").and.not.be.empty;
			expect(response.statusCode).to.equal(200);
		});
		cy.window().should((win) => {
			expect(win.cur_frm?.doc.ut_status).to.eq("Approved");
			expect(win.cur_frm.doc.ut_approval_date).to.be.a("string").and.not.be.empty;
			expect(timesheetWorkflowControl(win, "Return to Editing").length).to.eq(1);
		});

		cy.intercept("POST", `**/api/method/${applyMethod}`).as("transition");
		cy.clickWorkflowAction("Return to Editing", "empty-timesheet-approved-return-action");
		cy.window().then((win) => {
			cy.get(".modal:visible").contains("button", win.__("Continue")).click();
		});
		cy.wait("@transition").its("response.statusCode").should("eq", 200);
		cy.window().should((win) => {
			expect(win.cur_frm?.doc.ut_status).to.eq("Rework");
			expect(win.cur_frm.doc.ut_approval_date ?? "").to.eq("");
			expect(timesheetWorkflowControl(win, "Approve").length).to.eq(1);
		});
		cy.screenshot("empty-timesheet-reopened", { capture: "viewport" });
	});

	it("shows the existing synthetic route when enabling another empty timesheet Workflow", () => {
		cy.login();
		cy.openDesk("/app");
		cy.then(() => {
			const existing = `${fixture.name}-route-review-existing`;
			const proposed = `${fixture.name}-route-review-proposed`;
			for (const row of [
				isolatedWorkflow(fixture, existing, "ut_status", 1),
				isolatedWorkflow(fixture, proposed, "custom_empty_timesheet_workflow_state", 0),
			]) {
				cy.call("frappe.client.insert", { doc: row }).its("body.message.name").then((name) => reviewWorkflows.push(name));
			}
			cy.openDesk(`/app/workflow/${encodeURIComponent(proposed)}`);
			cy.get('.page-container:visible [data-fieldname="is_active"] .input-area input[type=checkbox]:enabled')
				.should("be.visible").check();
			cy.get(".page-container:visible .primary-action").click();
			cy.contains(".modal:visible .msgprint", existing).should("be.visible");
			cy.screenshot("empty-timesheet-existing-workflow-warning", { capture: "viewport" });
		});
	});
});
