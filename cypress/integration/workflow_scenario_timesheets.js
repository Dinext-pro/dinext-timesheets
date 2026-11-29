const fixture = () => Cypress.env("workflowScenarioTimesheet");
const parentActions = "dinext_timesheets.workflow_approval.get_timesheet_position_actions";
const parentApply = "dinext_timesheets.workflow_approval.apply_timesheet_position_action";
const contextMethod = "dinext_common.workflow_approval.scenarios.api.get_workflow_context";
const personalTransitions = "dinext_common.workflow_approval.api.get_my_source_transitions";
const bulkVote = "dinext_common.workflow_approval.api.bulk_vote";
const helper = "dinext_timesheets.tests.workflow_scenario_timesheet_ui";
const diagramApi = "/api/method/dinext_common.workflow_approval.diagram";

context("mixed Workflow scenarios in Timesheets", () => {
	beforeEach(() => {
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed`, {}).its("body.message").then(data => Cypress.env("workflowScenarioTimesheet", data));
	});
	afterEach(() => {
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.cleanup`, {});
	});

	it("shows one diagram per Workflow and identifies the position on each task", () => {
		const data = fixture();
		const group = ".page-container:visible .inner-group-button[data-label='Workflow']";
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		cy.login(data.actor, data.password);
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(data.parent)}`);
		cy.get(`${group} > button`).should("be.visible").click();
		cy.contains(`${group} .dropdown-item`, "Help").should("be.visible").click();
		cy.get(dialog).should("be.visible");
		cy.get(`${dialog} .dinext-diagram-route option`).should("have.length", 2);
		cy.get(`${dialog} .dinext-diagram-node[data-state='Pending Approval']`).click();
		cy.get(`${dialog} .dinext-diagram-details`).should("contain", data.positions[0]);
		cy.get(`${dialog} .dinext-diagram-route`).select("1");
		cy.get(`${dialog} .dinext-diagram-node[data-state='Pending Approval']`).click();
		cy.get(`${dialog} .dinext-diagram-details`).should("contain", data.positions[1]);
		cy.get(`${dialog} .dinext-diagram-details`).should("not.contain", data.positions[0]);
	});

	it("shows details only for the Timesheet route the reader can monitor", () => {
		const data = fixture();
		const group = ".page-container:visible .inner-group-button[data-label='Workflow']";
		const dialog = ".dinext-workflow-diagram-dialog:visible";
		cy.login(data.diagram_monitor, data.password);
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(data.parent)}`);
		cy.intercept("GET", `**${diagramApi}.get_workflow_diagram*`).as("timesheetDiagram");
		cy.get(`${group} > button`).should("be.visible").click();
		cy.contains(`${group} .dropdown-item`, "Help").should("be.visible").click();
		cy.wait("@timesheetDiagram").then(({ response }) => {
			const routes = response.body.message.routes;
			expect(routes.map(route => route.can_monitor)).to.deep.equal([true, false]);
			return cy.request({
				url: `${diagramApi}.get_workflow_state_details`, failOnStatusCode: false,
				qs: { doctype: "User Timesheet", name: data.parent, route_key: routes[1].key, state: data.initial_state },
			});
		}).its("status").should("equal", 403);

		cy.get(`${dialog} button.dinext-diagram-node[data-state='Pending Approval']`).click();
		cy.get(`${dialog} .dinext-diagram-details`).should("contain", data.positions[0]);
		cy.get(`${dialog} .dinext-diagram-route`).select("1");
		cy.get(`${dialog} .dinext-diagram-node[role='img'][data-current='true']`).should("be.visible");
		cy.get(`${dialog} button.dinext-diagram-node, ${dialog} .dinext-diagram-details`).should("not.exist");
	});

	it("keeps exact child targets, quorum, progress and pending names on the real parent and list", () => {
		const data = fixture();
		let requestId;
		let targets;
		cy.login(data.actor, data.password);
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(data.parent)}`);
		cy.window().should(win => expect(win.cur_frm?.doc?.name).to.equal(data.parent));
		cy.window().should(win => {
			expect(win.cur_frm.ut?.table).to.exist;
			expect(win.cur_frm.ts_positions.map(row => row.name)).to.have.members(data.positions);
		});
		cy.contains(".form-message.blue", data.other_name).should("be.visible");
		cy.get(".dinext-pending-approvers").should("not.exist");
		cy.call(parentActions, { timesheet_name: data.parent }).then(response => {
			const selected = response.body.message.actions.find(row => row.action === data.action);
			expect(selected.comment_is_required).to.equal(true);
			expect(selected.targets).to.have.length(2);
		});
		const group = ".page-container:visible .inner-group-button[data-label='Workflow']";
		cy.get(`${group} > button`).should("be.visible").click();
		cy.contains(`${group} .dropdown-item`, data.action).should("be.visible").click();
		cy.get(".modal:visible .btn-primary").should("be.disabled");
		cy.get(".modal:visible textarea[data-fieldname='comment']").type("Cypress mixed Timesheet decision").blur();
		cy.intercept("POST", `**/api/method/${parentApply}`,
			request => request.continue(response => response.setDelay(1500))).as("parentVote");
		cy.get(".modal:visible .btn-primary").should("not.be.disabled").click();
		cy.window().should(win => {
			expect(win.cur_frm.page.wrapper[0].inert).to.equal(true);
			expect(win.frappe.dom.freeze_count).to.be.greaterThan(0);
			expect(win.frappe.cur_progress?.is_visible).to.equal(true);
		});
		cy.wait("@parentVote").then(({ request, response }) => {
			expect(response.statusCode).to.equal(200);
			const body = typeof request.body === "string" ? Object.fromEntries(new URLSearchParams(request.body)) : request.body;
			requestId = body.request_id;
			targets = typeof body.targets === "string" ? JSON.parse(body.targets) : body.targets;
			expect(targets).to.have.length(2);
			expect(targets.map(row => row.name)).to.have.members(data.positions);
			expect(targets.map(row => row.transition_uuid)).to.have.members(data.uuids);
			expect(targets.map(row => row.workflow)).to.have.members(data.workflows);
			expect(response.body.message.processed).to.equal(2);
			expect(response.body.message.total).to.equal(2);
		});
		cy.window().should(win => {
			expect(win.cur_frm.doc.ut_status).to.equal("Rejected");
			expect(win.cur_frm.page.wrapper[0].inert).to.equal(false);
			expect(win.frappe.dom.freeze_count).to.equal(0);
			expect(win.frappe.cur_progress == null).to.equal(true);
		});
		cy.get(".modal:visible, .modal-backdrop, #freeze").should("not.exist");
		cy.contains(".form-message.blue", data.other_name).should("be.visible");
		cy.contains(`${group} .dropdown-item`, data.action).should("not.exist");
		cy.window().should(win => {
			for (const [index, name] of data.positions.entries())
				expect(win.cur_frm.ts_positions.find(row => row.name === name)?.status)
					.to.equal(index ? data.target_state : data.initial_state);
		});
		cy.window().then(win => win.scrollTo(0, 0));
		cy.screenshot("workflow-scenarios-timesheet-parent", { capture: "viewport" });
		cy.then(() => cy.call(parentApply, { timesheet_name: data.parent, action: data.action,
			comment: "Cypress mixed Timesheet decision", request_id: requestId, targets }));
		for (let index = 0; index < data.positions.length; index += 1) {
			cy.call(contextMethod, { doctype: "User Timesheet Position", name: data.positions[index] }).then(response => {
				expect(response.body.message.context.state_field).to.equal("status");
				expect(response.body.message.context.state).to.equal(index ? data.target_state : data.initial_state);
			});
		}
		cy.openDesk("/app/user-timesheet-position/view/list");
		cy.window().should(win => expect(win.cur_list?.filter_area?.set).to.be.a("function"));
		cy.window().then(async win => {
			await win.cur_list.filter_area.clear(false);
			await win.cur_list.filter_area.set([["User Timesheet Position", "name", "in", data.positions]]);
			win.cur_list.filter_area.trigger_refresh = false;
			try {
				win.cur_list.last_args = null;
				// Avoid the instance throttle queuing a second render during selection.
				await win.frappe.views.ListView.prototype.refresh.call(win.cur_list);
				await win.frappe.after_ajax();
			} finally {
				win.cur_list.filter_area.trigger_refresh = true;
			}
		});
		for (let index = 0; index < data.positions.length; index += 1) {
			cy.get(`.list-row-checkbox[data-name='${data.positions[index]}']`).closest(".list-row")
				.should("contain", index ? data.target_state : data.initial_state);
		}
		cy.get(`.list-row-checkbox[data-name='${data.positions[0]}']`).closest(".list-row")
			.find(".dinext-utp-action-select").should("not.exist");
		cy.contains("button", /Apply workflow action|Применить действие согласования/).should("not.exist");
		cy.screenshot("workflow-scenarios-timesheet-positions", { capture: "viewport" });
		let rowTransition;
		cy.call(personalTransitions, { doctype: "User Timesheet Position", names: [data.positions[1]] })
			.then(response => {
				rowTransition = response.body.message[data.positions[1]].find(row => row.action === data.reopen_action);
				expect(rowTransition.targets).to.have.length(1);
			});
		cy.intercept("POST", `**/api/method/${bulkVote}`).as("rowVote");
		cy.window().then(async win => {
			await win.frappe.after_ajax();
			await win.cur_list._dinext_workflow_render_promise;
		});
		cy.get(`.list-row-checkbox[data-name='${data.positions[1]}']`).closest(".list-row")
			.find(".dinext-utp-action-select").should("be.visible").select(data.reopen_action);
		cy.wait("@rowVote").then(({ request, response }) => {
			const body = typeof request.body === "string" ? Object.fromEntries(new URLSearchParams(request.body)) : request.body;
			const rowTargets = typeof body.targets === "string" ? JSON.parse(body.targets) : body.targets;
			expect(rowTargets).to.deep.equal(rowTransition.targets);
			expect(response.body.message.failed).to.deep.equal([]);
			expect(response.body.message.succeeded).to.have.length(1);
			expect(response.body.message.succeeded[0].result.transitioned,
				JSON.stringify(response.body.message.succeeded[0].result)).to.equal(true);
		});
		cy.call(contextMethod, { doctype: "User Timesheet Position", name: data.positions[1] })
			.its("body.message.context.state").should("equal", data.initial_state);
		cy.get(`.list-row-checkbox[data-name='${data.positions[1]}']`).closest(".list-row")
			.should("contain", data.initial_state);
		cy.window().should(win => {
			expect(win.cur_list.page.wrapper[0].inert).to.equal(false);
			expect(win.frappe.dom.freeze_count).to.equal(0);
		});
		cy.get(".modal:visible, .modal-backdrop, #freeze").should("not.exist");
		cy.noPermissionDialog();
	});

	it("retains pending approvers on the Timesheet after reload", () => {
		const data = fixture();
		cy.login(data.actor, data.password);
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(data.parent)}`);
		cy.contains(".form-message.blue", data.other_name).should("be.visible");
		cy.get(".dinext-utp-action-select, .actions-btn-group").should("exist");
		cy.reload();
		cy.contains(".form-message.blue", data.other_name).should("be.visible");
		cy.get(".dinext-pending-approvers").should("not.exist");
		cy.noPermissionDialog();
	});

	it("checks filling on the first vote before quorum and honors clearing Timesheet Check", () => {
		const data = fixture();
		const parentRoute = `/app/user-timesheet/${encodeURIComponent(data.parent)}`;
		const group = ".page-container:visible .inner-group-button[data-label='Workflow']";
		const comment = "Review the synthetic timesheet rule";
		const configureCheck = (status, approver = data.actor) => {
			cy.login();
			cy.openDesk();
			cy.call(`${helper}.set_check_status`, { status }).then(({ body }) => {
				expect(body.message.check_status).to.equal(status);
			});
			cy.login(approver, data.password);
			cy.openDesk(parentRoute);
			cy.window().should((win) => {
				expect(win.cur_frm?.doc?.name).to.equal(data.parent);
				expect(win.cur_frm.ut?.table).to.exist;
			});
		};
		const chooseReject = (requiresComment = false) => {
			cy.get(`${group} > button`).should("be.visible").click();
			cy.contains(`${group} .dropdown-item`, data.action).should("be.visible").click();
			if (requiresComment) {
				cy.get(".modal:visible textarea[data-fieldname='comment']").type(comment).blur();
				cy.get(".modal:visible .btn-primary").should("not.be.disabled").click();
			}
		};

		configureCheck("Rejected", data.other);
		cy.intercept("POST", `**/api/method/${parentApply}`).as("timesheetApply");
		chooseReject();
		cy.contains(".modal:visible .modal-title", "Timesheet Validation Errors").should("be.visible");
		cy.get("@timesheetApply.all").should("have.length", 0);
		cy.get(".modal:visible .btn-primary").click();
		cy.window().should((win) => {
			expect(win.cur_frm.doc.ut_status).to.equal("Pending Approval");
			expect(win.cur_frm.page.wrapper[0].inert).to.equal(false);
		});

		// List rows use this server method directly, without the tabular filling hint.
		cy.call(bulkVote, {
			doctype: "User Timesheet Position",
			names: [data.positions[0]],
			action: data.action,
			transition_uuid: data.uuids[0],
			comment,
		}).then((response) => {
			expect(response.body.message.succeeded).to.deep.equal([]);
			expect(response.body.message.failed.map((row) => row.name)).to.deep.equal([data.positions[0]]);
		});
		cy.call(contextMethod, { doctype: "User Timesheet Position", name: data.positions[0] })
			.its("body.message.context.state").should("equal", data.initial_state);

		configureCheck(null);
		chooseReject(true);
		cy.wait("@timesheetApply").its("response.statusCode").should("equal", 200);
		cy.window().should((win) => {
			expect(win.cur_frm.doc.ut_status).to.equal("Rejected");
			expect(win.cur_frm.page.wrapper[0].inert).to.equal(false);
		});
		cy.get(".modal:visible, .modal-backdrop, #freeze").should("not.exist");
	});
});

context("Timesheet positions grouped by Workflow round", () => {
	const dialog = ".dinext-workflow-diagram-dialog:visible";
	const table = `${dialog} .dinext-diagram-table-compact`;
	const group = ".page-container:visible .inner-group-button[data-label='Workflow']";
	const rounds = `${table} tbody.dinext-diagram-round-group`;
	const current = `${rounds}[data-round='0']`;
	const past = `${rounds}[data-round='1']`;
	const heading = "tr.dinext-diagram-round";
	const positions = "tr.dinext-diagram-position";
	const tasks = "tr.dinext-diagram-task";
	const position = (round, name) => `${round} ${positions}[data-reference='${name}']`;
	const positionTasks = (round, name) => cy.get(position(round, name)).nextUntil(positions).filter(tasks);

	beforeEach(() => {
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.seed_compact_history`, {}).its("body.message")
			.then(data => Cypress.env("workflowScenarioTimesheet", data));
	});
	afterEach(() => {
		cy.login();
		cy.openDesk();
		cy.call(`${helper}.cleanup`, {});
	});

	it("keeps each position inside its current or past round in one compact table", () => {
		const data = fixture();
		const [first, second] = data.history.positions;
		cy.login(data.diagram_monitor, data.password);
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(data.parent)}`);
		cy.intercept("GET", `**${diagramApi}.get_workflow_diagram*`).as("timesheetHistoryRoutes");
		cy.get(`${group} > button`).should("be.visible").click();
		cy.contains(`${group} .dropdown-item`, "Help").should("be.visible").click();
		cy.wait("@timesheetHistoryRoutes").then(({ response }) => {
			const routes = response.body.message.routes;
			expect(routes.filter(route => route.can_monitor)).to.have.length(1);
			cy.get(`${dialog} .dinext-diagram-route`).select(String(routes.findIndex(route => route.can_monitor)));
		});
		cy.get(`${dialog} button.dinext-diagram-node[data-state='Pending Approval']`).click();
		cy.get(`${dialog} .dinext-diagram-details table`).should("have.length", 1)
			.and("have.class", "dinext-diagram-table-compact");
		cy.get(`${table} thead tr`).should("have.length", 1).find("th").should(($headers) => {
			expect([...$headers].map(header => header.textContent.trim())).to.deep.equal(["Responsible", "Status", "Deadline"]);
		});
		cy.get(rounds).should(($rounds) => {
			expect([...$rounds].map(row => row.dataset.round)).to.deep.equal(["0", "1"]);
		});
		cy.get(current).find(heading).should("have.length", 1).and("contain.text", "Current round")
			.and("have.attr", "data-current", "true");
		cy.get(past).find(heading).should("have.length", 1).and("contain.text", "Previous round")
			.and("have.class", "dinext-diagram-past-round").and("have.attr", "data-current", "false");
		cy.get(current).find(positions).should(($positions) => {
			expect([...$positions].map(row => row.dataset.reference)).to.have.members([first, second]);
		});
		cy.get(past).find(positions).should("have.length", 1).and("contain.text", first)
			.and("have.attr", "data-reference", first);

		cy.get(position(current, first)).should("contain.text", first);
		cy.get(position(current, second)).should("contain.text", second);
		positionTasks(current, first).should("have.length", 2);
		positionTasks(current, first).filter("[data-status='Working']").should("have.length", 1)
			.and("contain.text", data.other_name);
		positionTasks(current, first).filter("[data-status='Completed']").should("have.length", 1)
			.find(".dinext-diagram-task-status").should("contain.text", data.action).within(() => {
				cy.get(".dinext-diagram-task-comment").should("have.text", data.history.comment);
				cy.get(".dinext-diagram-task-date").invoke("text").should("match", /\d/);
			});
		positionTasks(current, second).should(($tasks) => {
			expect([...$tasks].map(row => row.dataset.status)).to.deep.equal(["Working", "Working"]);
		});
		positionTasks(current, second).find(".dinext-diagram-task-comment").should("not.exist");
		positionTasks(past, first).should(($tasks) => {
			expect($tasks).to.have.length(2);
			expect([...$tasks].every(row => row.classList.contains("dinext-diagram-past-round"))).to.equal(true);
			expect($tasks).to.contain.text(data.history.past_comment);
		});

		cy.viewport(320, 800);
		for (const theme of ["light", "dark"]) {
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.get("html").should("have.attr", "data-theme", theme);
			cy.get(`${dialog} .modal-dialog`).should(($modal) => {
				const { left, right } = $modal[0].getBoundingClientRect();
				expect(left).to.be.at.least(0);
				expect(right).to.be.at.most(320);
			});
			positionTasks(current, first).contains(".dinext-diagram-task-comment", data.history.comment)
				.scrollIntoView().should("be.visible");
			cy.screenshot(`workflow-timesheet-position-history-phone-${theme}`, { capture: "viewport" });
		}
	});
});
