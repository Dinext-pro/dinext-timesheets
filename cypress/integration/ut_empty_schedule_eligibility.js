import { timesheetWorkflowControl } from "../support/timesheet_workflow.js";

const fixtureMethod = "dinext_timesheets.tests.empty_timesheet_ui";

describe("Empty timesheet schedule eligibility", () => {
	const fixtures = [];

	after(() => {
		cy.login();
		cy.openDesk("/app");
		for (const fixture of fixtures) {
			cy.call(`${fixtureMethod}.cleanup`, { name: fixture.name });
		}
	});

	it("offers approval for a zero-hour date and withholds it for an uncovered date", () => {
		cy.login();
		cy.openDesk("/app");
		for (const schedule of ["uncovered", "zero"]) {
			cy.call(`${fixtureMethod}.seed`, { schedule, native_write: 0 }).then(({ body }) => {
				fixtures.push(body.message);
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
			cy.clickWorkflowAction("Approve");
			cy.window().should((win) => expect(win.cur_frm.doc.ut_status).to.eq("Approved"));
		});
	});
});
