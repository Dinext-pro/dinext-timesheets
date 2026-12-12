import "../../../frappe/node_modules/cypress-real-events/support.js";

Cypress.removeAllListeners("uncaught:exception");
const helper = "dinext_timesheets.tests.required_pending_ui";
const banner = ".form-message.dinext-workflow-comments";
const remarks = ".ut-reject-reason";
let fixture;

function setComments(mode) {
	cy.intercept("POST", "**/api/method/dinext_common.workflow_approval.api.get_workflow_comments")
		.as("workflowRemarks");
	cy.call(`${helper}.set_workflow_comments_cypress`, { mode });
	cy.window().then((win) => win.cur_frm.reload_doc());
	cy.wait("@workflowRemarks");
	cy.window().then((win) => win.cur_frm._ut_load_promise);
}

function positionCell(index) {
	return cy.get(`[row-id="${fixture.positions[index]}"] [col-id="project_label"]`);
}

function hoverPosition(index) {
	positionCell(index).realHover();
}

context("Workflow remarks on timesheet positions", () => {
	before(() => {
		cy.login();
		cy.openDesk("/app");
		cy.call(`${helper}.seed_required_pending_cypress`, {}, { timeout: 180000 })
			.then((res) => { fixture = res.body.message; });
	});
	after(() => {
		cy.login();
		cy.openDesk("/app");
		cy.call(`${helper}.cleanup_required_pending_cypress`, {}, { timeout: 180000 });
	});
	beforeEach(() => {
		cy.login(fixture.viewer, fixture.password);
		cy.openDesk("/app");
		cy.call(`${helper}.set_workflow_comments_cypress`, { mode: "empty" });
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.timesheet)}`);
		cy.get(".dinext-pending-approvers").should("be.visible");
	});

	it("shows each comment on its own position only while hovered", () => {
		setComments("mixed");
		cy.get(banner, { timeout: 5000 }).should("not.exist");
		cy.get(remarks).should("not.exist");

		hoverPosition(0);
		cy.get(remarks).should("be.visible")
			.and("contain.text", `${fixture.required}: Correct the dates`)
			.and("contain.text", `${fixture.mixed}: Attach the details`)
			.and("not.contain.text", "Confirm the total hours");

		cy.get(".dinext-pending-approvers").realHover();
		cy.get(remarks).should("not.exist");

		hoverPosition(1);
		cy.get(remarks).should("have.length", 1)
			.and("contain.text", `${fixture.required}: Confirm the total hours`)
			.and("not.contain.text", "Correct the dates");
		cy.get(".dinext-pending-approvers").realHover();
		cy.get(remarks).should("not.exist");
	});

	it("clears comments superseded by newer rounds without removing pending approvers", () => {
		setComments("multiple");
		hoverPosition(0);
		cy.get(remarks).should("contain.text", "Correct the dates");
		setComments("later");
		hoverPosition(0);
		cy.get(remarks).should("not.exist");
		cy.get(".dinext-pending-approvers").should("be.visible");
	});

	it("keeps overdue and other messages during repeated refresh in both themes", () => {
		cy.intercept("POST", "**/api/method/dinext_timesheets.deadlines.get_deadline_state", {
			body: { message: { overdue: true, deadline: "2026-10-01" } },
		});
		setComments("multiple");
		cy.window().then(async (win) => {
			win.cur_frm.dashboard.add_comment("Other timesheet message", "orange", true);
			await win.UserTimesheet.showTimesheetDashboard(win.cur_frm);
			await win.UserTimesheet.showTimesheetDashboard(win.cur_frm);
		});
		for (const theme of ["dark", "light"]) {
			cy.window().then((win) => win.frappe.ui.set_theme(theme));
			cy.get(banner).should("not.exist");
			cy.get(".dinext-pending-approvers").should("have.length", 1).and("be.visible");
			cy.get(".dinext-timesheet-deadline").should("have.length", 1).and("be.visible");
			cy.contains(".form-message.orange", "Other timesheet message").should("be.visible");
			hoverPosition(0);
			cy.get(remarks).should("be.visible").and("contain.text", "Correct the dates");
			cy.get(".dinext-pending-approvers").realHover();
			cy.get(remarks).should("not.exist");
		}
	});
});
