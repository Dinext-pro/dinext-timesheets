import { timesheetWorkflowActions, timesheetWorkflowControl } from "./timesheet_workflow.js";

const actionsMethod = "dinext_timesheets.workflow_approval.get_timesheet_position_actions";
const approversMethod = "dinext_common.workflow_approval.api.get_pending_approvers";
const menu = ".page-container:visible .menu-btn-group";
const dialog = ".dinext-workflow-diagram-dialog:visible";
const banner = ".dinext-pending-approvers:visible";
const choices = [
	{ action: "Approve", next_state: "Test toolbar approved" },
	{ action: "Reject", next_state: "Test toolbar rejected" },
	{ action: "Edit", next_state: "Test toolbar editing" },
];

function refreshToolbar() {
	return cy.window().then((win) => win.cur_frm.script_manager.trigger("refresh"));
}

function expectToolbar(count, hasHelp = true) {
	cy.window().should((win) => {
		const form = win.cur_frm;
		const group = form.page.get_inner_group_button(win.__("Workflow"));
		const actions = timesheetWorkflowActions(win);
		const help = timesheetWorkflowControl(win, "Help");
		expect(group.length, "Workflow group").to.eq(Number(count > 2));
		expect(actions.length, "number of offered transitions").to.eq(count);
		expect(actions.toArray().map((element) => element.tagName)).to.deep.equal(
			Array(count).fill(count > 2 ? "A" : "BUTTON")
		);
		expect(help.length, "diagram help").to.eq(Number(hasHelp));
		if (hasHelp && count <= 2) {
			expect(help[0].tagName).to.eq("BUTTON");
			expect(help.attr("aria-label")).to.eq(win.__("Help"));
			expect(help.attr("title")).to.eq(win.__("Help"));
			expect(help.text().trim()).to.eq("");
			expect(help.find("svg").length).to.eq(1);
		}
	});
}

function expectStyle(action, style, token) {
	cy.window().should((win) => {
		const label = timesheetWorkflowControl(win, action).find(".dinext-workflow-transition");
		expect(label.attr("data-workflow-style")).to.eq(style);
		expect(label.text().trim()).to.eq(win.__(action));
		expect(label.find("svg").length).to.eq(1);
		const probe = win.document.createElement("span");
		probe.style.color = `var(${token})`;
		win.document.body.appendChild(probe);
		const expected = win.getComputedStyle(probe).color;
		probe.remove();
		expect(win.getComputedStyle(label[0]).color).to.eq(expected);
	});
}

export function checkTimesheetWorkflowControls() {
	describe("Timesheet Workflow controls", () => {
		let fixture;
		before(() => {
			cy.task("timesheetPositionVotesSeed", false, { timeout: 310000 }).then((data) => { fixture = data; });
		});
		after(() => {
			cy.task("timesheetPositionVotesCleanup", null, { timeout: 310000 });
		});
		function openTimesheet(fixture) {
			cy.login(fixture.actor, fixture.password);
			cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.parent)}`);
			cy.window().should((win) => {
				expect(win.frappe.boot.enable_parallel_workflow_approval).to.eq(true);
				expect(win.cur_frm?.doc?.name).to.eq(fixture.parent);
				expect(win.cur_frm.ut?.table).to.exist;
			});
		}

		it("switches between individual buttons, the standard group and the narrow-screen menu", () => {
			let offered = [];
			cy.intercept("POST", `**/api/method/${actionsMethod}`, (request) => {
				request.reply({ body: { message: { actions: offered } } });
			}).as("offeredTransitions");
			openTimesheet(fixture);
			expectToolbar(0);
			cy.screenshot("01-zero-transitions-help-icon", { capture: "viewport" });

			cy.window().then((win) => {
				Object.assign((win.frappe.boot.workflow_action_icons ||= {}), { Approve: "check", Reject: "close", Edit: "edit" });
				Object.assign((win.frappe.boot.workflow_state_styles ||= {}), {
					"Test toolbar approved": "success", "Test toolbar rejected": "danger",
				});
				win.frappe.ui.set_theme("light");
				offered = choices.slice(0, 1);
			});
			refreshToolbar();
			expectToolbar(1);
			cy.screenshot("02-one-transition-button", { capture: "viewport" });
			cy.get("button.dinext-timesheet-workflow-help:visible").focus().type("{enter}");
			cy.get(dialog).should("be.visible");
			// Bootstrap ignores dismissal during the opening transition.
			cy.window().should((win) => {
				expect(win.cur_dialog?.$wrapper?.is(dialog), "opened Workflow dialog").to.eq(true);
			});
			cy.screenshot("03-help-opens-diagram", { capture: "viewport" });
			cy.get(`${dialog} .btn-modal-close`).click();
			cy.get(dialog).should("not.exist");

			cy.then(() => { offered = choices.slice(0, 2); });
			refreshToolbar();
			expectToolbar(2);
			expectStyle("Approve", "success", "--text-on-green");
			expectStyle("Reject", "danger", "--text-on-red");
			cy.screenshot("04-two-transitions-light", { capture: "viewport" });
			cy.window().then((win) => win.frappe.ui.set_theme("dark"));
			cy.get("html").should("have.attr", "data-theme", "dark");
			expectStyle("Approve", "success", "--green-300");
			expectStyle("Reject", "danger", "--red-300");
			cy.screenshot("05-two-transitions-dark", { capture: "viewport" });

			cy.then(() => { offered = choices; });
			refreshToolbar();
			expectToolbar(3);
			cy.get('.inner-group-button[data-label="Workflow"]:visible > button').click();
			cy.get('.inner-group-button[data-label="Workflow"] .dropdown-menu:visible a')
				.should("have.length", 4).last().should("have.text", "Help");
			cy.screenshot("06-three-transitions-workflow-dropdown", { capture: "viewport" });

			cy.then(() => { offered = choices.slice(0, 2); });
			refreshToolbar();
			expectToolbar(2);
			cy.viewport(390, 844);
			cy.scrollTo("top", { ensureScrollable: false });
			cy.get("button.dinext-timesheet-workflow-action").should("not.be.visible");
			cy.get(`${menu} button[data-toggle="dropdown"]:visible`)
				.should("have.length", 1).click({ scrollBehavior: false });
			for (const action of ["Approve", "Reject", "Help"]) {
				cy.get(`${menu} .dropdown-menu:visible .menu-item-label`).should(($items) => {
					const matches = $items.filter((_index, element) => element.textContent.trim() === action);
					expect(matches.length, action).to.eq(1);
					expect(matches.is(":visible"), action).to.eq(true);
				});
			}
			cy.get(`${menu} .dropdown-menu:visible`).should("not.contain.text", "Workflow >");
			cy.screenshot("07-two-transitions-narrow-menu", { capture: "viewport" });

			cy.window().then((win) => { win.cur_frm.dirty(); });
			expectToolbar(0, false);
			cy.get(`${menu} .menu-item-label`).should(($entries) => {
				const labels = [...$entries].map((element) => element.textContent.trim());
				for (const action of ["Approve", "Reject", "Help"]) expect(labels).not.to.include(action);
			});
		});

		it("shows pending approvers only in Pending Approval and preserves position tooltips after a late response", () => {
			openTimesheet(fixture);
			let approverName;
			cy.window().should((win) => expect(win.cur_frm._ut_load_promise).to.be.null);
			cy.call(approversMethod, { doctype: "User Timesheet", name: fixture.parent })
				.its("body.message").then((rows) => {
					approverName = rows.find((row) => row.approver === fixture.other)?.approver_name;
					expect(approverName).to.be.a("string").and.not.be.empty;
				});
			cy.get(banner).should(($banner) => expect($banner.text()).to.include(approverName));
			cy.screenshot("08-pending-approval-banner", { capture: "viewport" });

			let releaseResponse;
			const gate = new Promise((resolve) => { releaseResponse = resolve; });
			cy.intercept("POST", `**/api/method/${approversMethod}`, (request) => {
				request.continue(() => gate);
			}).as("lateApprovers");
			let dashboardRefresh;
			cy.window().then((win) => {
				dashboardRefresh = win.UserTimesheet.showTimesheetDashboard(win.cur_frm);
				win.cur_frm.doc.ut_status = "Rejected";
			});
			cy.then(() => { releaseResponse(); });
			cy.wait("@lateApprovers").its("response.statusCode").should("eq", 200);
			cy.then(() => dashboardRefresh);
			cy.get(banner).should("not.exist");
			cy.window().should((win) => {
				const tooltips = win.cur_frm.ut.rows.filter((row) => row.rowType === "position")
					.map((row) => row.approver_tooltip);
				expect(tooltips).to.have.length(fixture.positions.length);
				for (const tooltip of tooltips) expect(tooltip).to.contain(approverName);
			});
		});
	});
}
