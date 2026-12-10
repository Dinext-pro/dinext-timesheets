const nativeMode = [true, "true"].includes(Cypress.env("workflowNativeMode"));
const coreApply = "frappe.model.workflow.apply_workflow";
const menu = ".page-container:visible .actions-btn-group";

(nativeMode ? describe : describe.skip)("Native Workflow for nonempty timesheet positions", {
	viewportWidth: 1280, viewportHeight: 720,
}, () => {
	let fixture;
	before(() => {
		cy.task("timesheetPositionVotesSeed", true, { timeout: 310000 }).then((data) => { fixture = data; });
	});
	after(() => {
		cy.task("timesheetPositionVotesCleanup", null, { timeout: 310000 });
	});

	it("uses the native position transition with numeric opt-out", () => {
		const position = fixture.positions[0];
		cy.login(fixture.actor, fixture.password);
		const path = "/app/user-timesheet-position/" + encodeURIComponent(position);
		cy.visit(path);
		cy.location("pathname").should("eq", path);
		cy.window().should((win) => {
			expect(win.frappe.boot.enable_parallel_workflow_approval).to.equal(false);
			expect(win.cur_frm?.doc?.name).to.equal(position);
			expect(win.cur_frm.doc.status).to.equal(fixture.initial_state);
		});
		cy.get(menu + " > button:visible").should("have.length", 1).then(([button]) => { button.click(); });
		const action = () => cy.contains(menu + " a.dropdown-item:visible", fixture.action).should("be.visible");
		action();
		cy.screenshot("01-native-standalone-position-actions", { capture: "viewport", disableTimersAndAnimations: false });

		cy.intercept("POST", "**/api/method/" + coreApply).as("nativePositionVote");
		action().click({ scrollBehavior: false });
		cy.wait("@nativePositionVote").then(({ request, response }) => {
			const args = typeof request.body === "string"
				? Object.fromEntries(new URLSearchParams(request.body))
				: request.body;
			expect(args.action).to.equal(fixture.action);
			expect(args).not.to.have.property("task_name");
			expect(args).not.to.have.property("transition_uuid");
			expect(response.statusCode).to.equal(200);
			expect(response.body.message.status).to.equal(fixture.target_state);
		});
		cy.reload();
		cy.location("pathname").should("eq", path);
		cy.window().should((win) => {
			expect(win.cur_frm?.doc?.name).to.equal(position);
			expect(win.cur_frm.doc.status).to.equal(fixture.target_state);
		});
		cy.noPermissionDialog();
		cy.screenshot("02-native-position-after-transition", { capture: "viewport" });
	});
});
