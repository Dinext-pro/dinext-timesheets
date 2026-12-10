const nativeMode = [true, "true"].includes(Cypress.env("workflowNativeMode"));
const coreApply = "frappe.model.workflow.apply_workflow";
const coreTransitions = "frappe.model.workflow.get_transitions";

function expectPositionStatuses(fixture, firstStatus) {
	cy.window().should((win) => {
		expect(win.frappe.boot.enable_parallel_workflow_approval).to.equal(false);
		const form = win.cur_frm;
		expect(form?.doctype).to.equal("User Timesheet");
		expect(form.doc.name).to.equal(fixture.parent);
		const [position, sibling] = fixture.positions;
		expect(form.ts_positions?.find(({ name }) => name === position)?.status).to.equal(firstStatus);
		expect(form.ts_positions?.find(({ name }) => name === sibling)?.status).to.equal(fixture.initial_state);
	});
}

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
		const doc = { doctype: "User Timesheet Position", name: position };
		const positionPath = "/app/user-timesheet-position/" + encodeURIComponent(position);
		const timesheetPath = "/app/user-timesheet/" + encodeURIComponent(fixture.parent);
		cy.login(fixture.actor, fixture.password);
		cy.openDesk(positionPath);
		cy.location("pathname").should("eq", timesheetPath);
		expectPositionStatuses(fixture, fixture.initial_state);
		cy.call(coreTransitions, { doc }).its("body.message").should((options) => {
			const transition = options.find(({ action }) => action === fixture.action);
			expect(transition).to.include({ state: fixture.initial_state, next_state: fixture.target_state });
		});
		cy.screenshot("01-native-position-before-transition", { capture: "viewport", disableTimersAndAnimations: false });

		cy.intercept("POST", "**/api/method/" + coreApply).as("nativePositionVote");
		cy.window().then((win) => win.frappe.xcall(coreApply, { doc, action: fixture.action }));
		cy.wait("@nativePositionVote").then(({ request, response }) => {
			const args = typeof request.body === "string"
				? Object.fromEntries(new URLSearchParams(request.body))
				: request.body;
			expect(args.action).to.equal(fixture.action);
			expect(args).not.to.have.property("task_name");
			expect(args).not.to.have.property("transition_uuid");
			expect(response.statusCode).to.equal(200);
			expect(response.body.message).to.include({ name: position, status: fixture.target_state });
		});
		cy.reload();
		cy.location("pathname").should("eq", timesheetPath);
		expectPositionStatuses(fixture, fixture.target_state);
		cy.noPermissionDialog();
		cy.screenshot("02-native-position-after-transition", { capture: "viewport" });
	});
});
