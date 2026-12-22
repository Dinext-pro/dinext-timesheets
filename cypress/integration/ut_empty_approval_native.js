const legacyApply = "dinext_timesheets.workflow_approval.apply_timesheet_position_action";
const nativeApply = "frappe.model.workflow.apply_workflow";
const nativeMode = [true, "true"].includes(Cypress.env("workflowNativeMode"));
const actions = ".actions-btn-group:visible";

function chooseAction(action, screenshot) {
	cy.get(`${actions} [data-toggle=dropdown]`).should("be.visible").click();
	cy.window().then((win) => {
		const label = Cypress._.escapeRegExp(win.__(action));
		const item = new RegExp(`^\\s*${label}\\s*$`, "u");
		cy.contains(`${actions} .dropdown-menu a:visible`, item).should("be.visible");
		cy.screenshot(screenshot, { capture: "viewport", overwrite: true });
		cy.contains(`${actions} .dropdown-menu a:visible`, item).click();
	});
}

function assertNativeResult(alias, action, status) {
	cy.wait(alias).then(({ request, response }) => {
		const args = typeof request.body === "string"
			? Object.fromEntries(new URLSearchParams(request.body))
			: request.body;
		expect(args.action).to.equal(action);
		expect(args).not.to.have.property("transition_uuid");
		expect(response.statusCode).to.equal(200);
		expect(response.body.message?.ut_status).to.equal(status);
	});
}

function captureVisibleResult(status, screenshot) {
	cy.contains(".timeline-item", status).should("be.visible");
	cy.get(`${actions} [data-toggle=dropdown]`).should("be.visible");
	cy.get("#freeze").should("not.exist");
	cy.noPermissionDialog();
	cy.screenshot(screenshot, { capture: "viewport", overwrite: true });
}

(nativeMode ? describe : describe.skip)("Native Workflow for a saved empty timesheet", () => {
	let fixture;

	before(() => {
		cy.task("nativeEmptyTimesheetSeed", null, { timeout: 310000 }).then((data) => { fixture = data; });
	});

	after(() => {
		if (fixture) {
			cy.task("nativeEmptyTimesheetCleanup", fixture.name, { timeout: 310000 }).should("equal", true);
		}
	});

	it("denies the legacy action and applies approval and return from Frappe Actions", () => {
		cy.login(fixture.user, fixture.password);
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.name)}`);
		cy.window().should((win) => {
			expect(win.frappe.boot.enable_parallel_workflow_approval).to.equal(false);
			expect(win.cur_frm?.doc?.name).to.equal(fixture.name);
		});

		cy.call(legacyApply, { timesheet_name: fixture.name, action: "Approve", scope: "timesheet" },
			{ failOnStatusCode: false }).its("status").should("eq", 403);
		cy.reload();
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.ut_status).to.equal("Draft");
			expect(win.cur_frm.doc.ut_approval_date ?? "").to.equal("");
		});

		cy.intercept("POST", `**/api/method/${nativeApply}`).as("approveEmptyTimesheet");
		chooseAction("Approve", "01-empty-timesheet-native-approve-action");
		assertNativeResult("@approveEmptyTimesheet", "Approve", "Approved");
		cy.reload();
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.ut_status).to.equal("Approved");
			expect(win.cur_frm.doc.ut_approval_date).to.match(/^\d{4}-\d{2}-\d{2}$/u);
		});
		captureVisibleResult("Approved", "02-empty-timesheet-native-approved");

		cy.intercept("POST", `**/api/method/${nativeApply}`).as("returnEmptyTimesheet");
		chooseAction("Return to Editing", "03-empty-timesheet-native-return-action");
		assertNativeResult("@returnEmptyTimesheet", "Return to Editing", "Rework");
		cy.reload();
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.ut_status).to.equal("Rework");
			expect(win.cur_frm.doc.ut_approval_date ?? "").to.equal("");
		});
		captureVisibleResult("Rework", "04-empty-timesheet-native-rework");
	});
});
