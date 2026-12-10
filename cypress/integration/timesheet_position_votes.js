import { checkTimesheetWorkflowControls } from "../support/timesheet_workflow_controls.js";

const parentActions = "dinext_timesheets.workflow_approval.get_timesheet_position_actions";
const parentApply = "dinext_timesheets.workflow_approval.apply_timesheet_position_action";
const positionApply = "frappe.model.workflow.apply_workflow";
const positionMenu = ".page-container:visible .actions-btn-group";
const commentDialog = ".modal:visible";
const firstComment = "First review of both synthetic positions";
const capture = (name) => cy.screenshot(name, { capture: "viewport", disableTimersAndAnimations: false });

function requestData(request) {
	return typeof request.body === "string"
		? Object.fromEntries(new URLSearchParams(request.body))
		: request.body;
}

function visitForm(slug, name) {
	const path = "/app/" + slug + "/" + encodeURIComponent(name);
	cy.visit(path);
	cy.location("pathname").should("eq", path);
	cy.window().should((win) => {
		expect(win.cur_frm?.doc?.name).to.equal(name);
		expect(win.frappe.boot.enable_parallel_workflow_approval).to.equal(true);
	});
}

function chooseAction(menu, label, screenshot) {
	cy.get(menu + " > button:visible").should("have.length", 1).then(([button]) => {
		if (button.getAttribute("aria-expanded") !== "true") button.click();
	});
	const action = () => cy.contains(
		menu + " a.dropdown-item:visible", new RegExp("^\\s*" + Cypress._.escapeRegExp(label) + "\\s*$")
	).should("be.visible");
	action();
	if (screenshot) capture(screenshot);
	action().click({ scrollBehavior: false });
}

function confirmVote(comment, screenshot) {
	const apply = commentDialog + " .btn-primary";
	cy.get(apply).should("be.disabled");
	cy.get(commentDialog + ' textarea[data-fieldname="comment"]').type(comment).blur();
	cy.get(apply).should("not.be.disabled");
	if (screenshot) capture(screenshot);
	cy.get(apply).click({ scrollBehavior: false });
}

function expectTimesheet(fixture, state, positionStates) {
	cy.window().should((win) => {
		const form = win.cur_frm;
		expect(form?.doc?.name).to.equal(fixture.parent);
		expect(form.doc.ut_status).to.equal(state);
		expect(form.ut?.table, "the live Timesheet grid").to.exist;
		const positions = form.ts_positions || [];
		expect(positions.map(({ name }) => name)).to.have.members(fixture.positions);
		expect(fixture.positions.map((name) => positions.find((row) => row.name === name)?.status))
			.to.deep.equal(positionStates);
		expect(form.page.wrapper[0].inert).to.equal(false);
	});
}

function expectParentVote(alias, fixture, indexes, tasks, transitioned) {
	cy.wait(alias).then(({ request, response }) => {
		const args = requestData(request);
		const targets = typeof args.targets === "string" ? JSON.parse(args.targets) : args.targets;
		expect(args.timesheet_name).to.equal(fixture.parent);
		expect(args.action).to.equal(fixture.action);
		expect(targets).to.have.length(indexes.length);
		for (const index of indexes) {
			const target = targets.find((row) => row.name === fixture.positions[index]);
			expect(target).to.include({
				task_name: tasks[index],
				transition_uuid: fixture.uuids[index],
				workflow: fixture.workflows[index],
			});
			expect(target.process_id).to.be.a("string").and.not.be.empty;
		}
		expect(response.statusCode).to.equal(200);
		expect(response.body.message.total).to.equal(indexes.length);
		expect(response.body.message.failed ?? []).to.deep.equal([]);
		expect(response.body.message.results.map((row) => row.transitioned))
			.to.deep.equal(indexes.map(() => transitioned));
	});
}

describe("Personal votes on timesheet positions", { viewportWidth: 1280, viewportHeight: 720 }, () => {
	let fixture;

	before(() => {
		cy.task("timesheetPositionVotesSeed", false, { timeout: 310000 }).then((data) => { fixture = data; });
	});
	after(() => {
		cy.task("timesheetPositionVotesCleanup", null, { timeout: 310000 });
	});

	it("loads the Dinext workspace styles in a fresh Desk session", () => {
		cy.login(fixture.actor, fixture.password);
		cy.intercept("GET", /\.css(?:\?|$)/u).as("deskStyles");
		cy.visit("/app/dinext");
		cy.location("pathname").should("eq", "/app/dinext");
		cy.get(".page-container:visible .layout-main-section").should("be.visible");
		cy.window().should((win) => {
			expect(win.frappe.session.user).to.equal(fixture.actor);
			const sheets = [...win.document.querySelectorAll('link[rel~="stylesheet"][href]')];
			expect(sheets, "Desk stylesheets").not.to.be.empty;
			for (const link of sheets) expect(link.sheet, new URL(link.href).pathname).not.to.equal(null);
			expect(win.getComputedStyle(win.document.documentElement).getPropertyValue("--fg-color").trim())
				.not.to.equal("");
		});
		cy.get("@deskStyles.all").should((requests) => {
			expect(requests, "Desk CSS requests").not.to.be.empty;
			for (const { request, response } of requests) {
				expect(response?.statusCode, new URL(request.url).pathname).to.be.oneOf([200, 304]);
			}
		}).then((requests) => {
			const styles = requests.map(({ request, response }) => `${response.statusCode} ${new URL(request.url).pathname}`);
			cy.task("deadlineCheckpoint", `Desk CSS: ${styles.join(", ")}`);
		});
		capture("00-dinext-workspace-css");
	});

	it("shows the position to a reader with the same role and rejects a decision without a personal task", () => {
		cy.login(fixture.observer, fixture.password);
		visitForm("user-timesheet-position", fixture.positions[0]);
		cy.window().should((win) => {
			expect(win.frappe.user_roles).to.include(fixture.role);
			expect(win.cur_frm.doc.status).to.equal(fixture.initial_state);
		});
		cy.window().then((win) => win.frappe.workflow.get_transitions(win.cur_frm.doc))
			.should((options) => expect(options.map(({ action }) => action)).not.to.include(fixture.action));
		cy.contains(positionMenu + " .dropdown-item", fixture.action).should("not.exist");
		capture("01-position-readable-without-personal-task");

		cy.intercept("POST", "**/api/method/" + parentActions).as("observerActions");
		visitForm("user-timesheet", fixture.parent);
		cy.wait("@observerActions").then(({ response }) => {
			expect(response.statusCode).to.equal(200);
			expect(response.body.message.actions.map(({ action }) => action)).not.to.include(fixture.action);
		});
		cy.call(parentApply, {
			timesheet_name: fixture.parent, action: fixture.action, comment: "Synthetic user without an assignment",
		}, { failOnStatusCode: false }).then(({ status, body }) => {
			expect(status).to.equal(417);
			expect(body.exc_type).to.equal("ValidationError");
		});
		expectTimesheet(fixture, "Pending Approval", [fixture.initial_state, fixture.initial_state]);
		cy.noPermissionDialog();
		capture("02-timesheet-readable-without-personal-task");
	});

	it("records two personal votes from the timesheet and rolls up only after both positions meet quorum", () => {
		cy.login(fixture.actor, fixture.password);
		visitForm("timesheet-settings", "Timesheet Settings");
		cy.window().should((win) => {
			const form = win.cur_frm;
			expect(form.fields_dict.management_rules).to.equal(undefined);
			expect(form.doc.position_rules.find((row) => row.position_status === fixture.target_state)).to.include({
				threshold: "All", timesheet_status: "Rejected",
			});
		});
		cy.contains('[data-fieldname="position_rules"] .grid-row', fixture.target_state)
			.should("contain", "All").then(([$row]) => {
				$row.scrollIntoView({ block: "center", behavior: "instant" });
			});
		capture("03-position-sets-timesheet-all-rule");

		visitForm("workflow-task", fixture.actor_tasks[0]);
		cy.window().should((win) => {
			expect(win.cur_frm.doc.approver).to.equal(fixture.actor);
			expect(win.cur_frm.doc.reference_name).to.equal(fixture.positions[0]);
			expect(win.cur_frm.doc.status).to.equal("Working");
		});
		cy.contains(".page-container:visible button", "Open source document").should("be.visible");
		capture("04-personal-workflow-task-before-vote");

		visitForm("user-timesheet", fixture.parent);
		expectTimesheet(fixture, "Pending Approval", [fixture.initial_state, fixture.initial_state]);
		cy.intercept("POST", "**/api/method/" + parentApply).as("firstPositionVotes");
		cy.clickWorkflowAction(fixture.action, "05-timesheet-action-for-two-positions");
		confirmVote(firstComment, "06-required-comment-for-two-personal-votes");
		expectParentVote("@firstPositionVotes", fixture, [0, 1], fixture.actor_tasks, false);
		expectTimesheet(fixture, "Pending Approval", [fixture.initial_state, fixture.initial_state]);
		cy.contains(".dinext-workflow-comments", firstComment).should("be.visible");
		capture("07-timesheet-after-first-personal-votes");

		visitForm("user-timesheet-position", fixture.positions[0]);
		cy.window().should((win) => expect(win.cur_frm.doc.status).to.equal(fixture.initial_state));
		cy.contains(".dinext-workflow-comments", firstComment).should("be.visible");
		cy.get(".dinext-pending-approvers .dinext-workflow-help").should("be.visible").click({ scrollBehavior: false });
		const diagram = ".dinext-workflow-diagram-dialog:visible";
		cy.get(diagram + " button.dinext-diagram-node[data-current='true']").click();
		cy.get(diagram + " .dinext-diagram-details").should("contain", fixture.actor_name)
			.and("contain", firstComment);
		capture("08-first-vote-in-open-round-history");

		cy.login(fixture.other, fixture.password);
		visitForm("user-timesheet-position", fixture.positions[0]);
		cy.get(positionMenu).should("have.class", "dinext-workflow-actions");
		cy.window().then((win) => win.frappe.workflow.get_transitions(win.cur_frm.doc)).should((options) => {
			const selected = options.find(({ action }) => action === fixture.action);
			expect(selected).to.include({ task_name: fixture.other_tasks[0], custom_transition_uuid: fixture.uuids[0] });
			expect(Boolean(selected.custom_comment_is_required)).to.equal(true);
		});
		cy.intercept("POST", "**/api/method/" + positionApply).as("standaloneSecondVote");
		chooseAction(positionMenu, fixture.action, "09-standalone-position-actions");
		confirmVote("Second review of the first synthetic position", "09a-standalone-position-comment");
		cy.wait("@standaloneSecondVote").then(({ request, response }) => {
			expect(requestData(request)).to.include({
				action: fixture.action,
				task_name: fixture.other_tasks[0],
				transition_uuid: fixture.uuids[0],
			});
			expect(response.statusCode).to.equal(200);
			expect(response.body.message.transitioned).to.equal(true);
		});
		cy.window().should((win) => expect(win.cur_frm.doc.status).to.equal(fixture.target_state));
		cy.location("pathname").should("eq", "/app/user-timesheet-position/" + encodeURIComponent(fixture.positions[0]));
		capture("10-first-position-after-quorum");

		visitForm("user-timesheet", fixture.parent);
		expectTimesheet(fixture, "Pending Approval", [fixture.target_state, fixture.initial_state]);
		capture("11-timesheet-waits-for-second-position");
		cy.intercept("POST", "**/api/method/" + parentApply).as("remainingPositionVote");
		cy.clickWorkflowAction(fixture.action);
		confirmVote("Second review of the remaining synthetic position");
		expectParentVote("@remainingPositionVote", fixture, [1], fixture.other_tasks, true);
		expectTimesheet(fixture, "Rejected", [fixture.target_state, fixture.target_state]);
		cy.reload();
		expectTimesheet(fixture, "Rejected", [fixture.target_state, fixture.target_state]);
		capture("12-timesheet-after-both-positions-met-quorum");
		cy.noPermissionDialog();
	});
});

checkTimesheetWorkflowControls();
