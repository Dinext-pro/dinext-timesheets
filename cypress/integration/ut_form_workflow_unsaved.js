import { timesheetWorkflowActions, timesheetWorkflowControl } from "../support/timesheet_workflow.js";

const method = "dinext_timesheets.tests.ui_test_helpers";

context("User Timesheet workflow while unsaved", () => {
	before(() => {
		cy.login();
		cy.openDesk("/app");
		cy.call(`${method}.seed_ut_workflow_stop`, { editing_only: 1 }).then((res) => {
			Cypress.env("utWorkflow", res.body.message);
		});
	});

	after(() => {
		cy.login();
		cy.openDesk("/app");
		cy.call(`${method}.cleanup_ut_workflow_stop`);
	});

	it("hides Workflow while Not Saved and shows it again after reload", () => {
		const { name, user, password } = Cypress.env("utWorkflow");
		cy.login(user, password);
		cy.visit(`/app/user-timesheet/${encodeURIComponent(name)}`);
		cy.window().should((win) => {
			expect(timesheetWorkflowActions(win).length, "available actions before edit").to.be.greaterThan(0);
		});
		cy.window().then((win) => {
			win.cur_frm.dirty();
		});
		cy.window().should((win) => {
			expect(!!win.cur_frm.doc.__unsaved, "unsaved flag").to.eq(true);
			expect(timesheetWorkflowActions(win).length, "actions while unsaved").to.eq(0);
			expect(timesheetWorkflowControl(win, "Help").length, "Help while unsaved").to.eq(0);
			const pill = win.$(`.indicator-pill:contains("${win.__("Not Saved")}")`);
			expect(pill.length, "Not Saved pill").to.be.greaterThan(0);
		});
		cy.reload();
		cy.window().should((win) => {
			expect(!!win.cur_frm?.doc?.__unsaved, "clean after reload").to.eq(false);
			expect(timesheetWorkflowActions(win).length, "available actions after reload").to.be.greaterThan(0);
		});
	});
});
