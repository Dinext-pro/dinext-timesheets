import assert from "node:assert/strict";
import test from "node:test";

globalThis.__ = (label) => label;
const { clearWorkflowButtons, processUTWorkflow } = await import("../../dinext_timesheets/public/js/user_timesheet/workflow.js");
const { showTimesheetDashboard } = await import("../../dinext_timesheets/public/js/user_timesheet/dashboard.js");

const approvalRows = [{ reference_name: "UTP-1", approver: "reviewer@example.invalid", approver_name: "Reviewer" }];
const actions = [{ action: "Approve" }, { action: "Reject" }, { action: "Request review" }];

function setup(status = "Pending Approval") {
	const controls = [];
	const mobile = [];
	const handlers = new Map();
	const frm = {
		doctype: "User Timesheet",
		doc: { doctype: "User Timesheet", name: "UT-1", ut_status: status },
		is_new: () => false,
		is_dirty: () => frm.doc.__unsaved === 1,
		$wrapper: { on: (event, callback) => handlers.set(event, callback) },
		add_custom_button(label, click, group) {
			const control = frm.page.add_inner_button(label, click, group);
			addMobileItem(label, group);
			return control;
		},
		remove_custom_button(label, group) {
			const index = controls.findIndex((control) => control.label === label && control.group === group);
			if (index !== -1) controls.splice(index, 1);
			const menuIndex = mobile.findIndex((item) => item.dataLabel === menuLabel(label, group));
			if (menuIndex !== -1) mobile.splice(menuIndex, 1);
		},
		dashboard: {},
		ut: { rows: [{ rowType: "position", id: "UTP-1" }] },
	};
	const menuLabel = (label, group) => encodeURIComponent(group ? `${group} > ${label}` : label);
	function addMobileItem(label, group) {
		if (mobile.some((item) => item.dataLabel === menuLabel(label, group))) return;
		// Frappe's Alt shortcut indexes the rendered text of the menu label.
		mobile.push({ dataLabel: menuLabel(label.replace(/<[^>]+>/gu, ""), group) });
	}
	frm.page = {
		menu: {
			children() {
				const entries = [...mobile];
				return {
					not(previous) {
						const added = entries.filter((entry) => !previous.entries.includes(entry));
						return { find: () => ({ attr: (_name, value) => {
							for (const entry of added) entry.dataLabel = value;
						} }) };
					},
					entries,
				};
			},
		},
		add_inner_button(label, click, group) {
			addMobileItem(label, group);
			const control = {
				label, click, group, attributes: {}, content: label,
				addClass() { return this; },
				attr(attributes) { Object.assign(this.attributes, attributes); return this; },
				html(content) { this.content = content; return this; },
			};
			controls.push(control);
			return control;
		},
	};
	let banner = [];
	let diagramOpened = 0;
	globalThis.document = { body: { classList: { remove() {} } } };
	globalThis.frappe = {
		get_route_str: () => `Form/User Timesheet/${frm.doc.name}`,
		model: { can_read: () => false },
		require() {},
		utils: { comma_and: (names) => names.join(", "), icon: (icon) => `<svg data-icon="${icon}"></svg>` },
		dinext: {
			captureWorkflowForm() {
				const name = frm.doc.name;
				return { name, isCurrent: () => frm.doc.name === name };
			},
			workflowDiagramAvailable: () => true,
			openWorkflowDiagram: () => { diagramOpened += 1; },
			workflowTransitionLabel: ({ action }, text) => `<span data-workflow-style="success">${text ?? action}</span>`,
			refreshWorkflowComments: async () => {},
			paintPendingApprovers(_form, rows) { banner = rows.map((row) => row.approver_name); },
			getPendingApproverNames: (rows) => rows.map((row) => row.approver_name),
			workflowRequest: async (method) => method.endsWith("get_pending_approvers") ? approvalRows : [],
		},
	};
	return { frm, controls, mobile, handlers, banner: () => banner, diagramOpened: () => diagramOpened };
}

function getActions(available) {
	frappe.dinext.workflowRequest = async () => ({ actions: available });
}

test("the timesheet uses separate action buttons through two choices and a group from three", async () => {
	const { frm, controls, mobile, diagramOpened } = setup();
	const standard = frm.add_custom_button("Copy", () => {});
	for (const [available, expected] of [
		[actions, ["Workflow", "Workflow", "Workflow"]],
		[actions.slice(0, 2), [undefined, undefined]],
		[actions.slice(0, 1), [undefined]],
		[[], []],
	]) {
		getActions(available);
		await processUTWorkflow(frm);
		const transitions = controls.filter((entry) => entry.label.includes("data-workflow-style"));
		assert.deepEqual(transitions.map(({ group }) => group), expected);
		assert.equal(controls[0], standard);
		assert.equal(controls.length, available.length + 2);
		assert.equal(mobile.length, controls.length, "one mobile entry per toolbar control");
		for (const [index, transition] of transitions.entries()) {
			assert.match(transition.content, new RegExp(available[index].action, "u"));
		}
		const help = controls.find(({ label }) => label === "Help");
		if (available.length === 3) {
			assert.equal(help.group, "Workflow");
			assert.equal(help.content, "Help");
		} else {
			assert.equal(help.group, undefined);
			assert.equal(help.attributes["aria-label"], "Help");
			assert.match(help.content, /data-icon="help"/u);
		}
		help.click();
	}
	assert.equal(diagramOpened(), 4);
	clearWorkflowButtons(frm);
	assert.deepEqual(controls, [standard]);
	assert.deepEqual(mobile.map(({ dataLabel }) => decodeURIComponent(dataLabel)), ["Copy"]);
});

test("transitions with the same action name keep separate labels and mobile entries", async () => {
	const { frm, controls, mobile } = setup();
	getActions([
		{ action: "Review", targets: [{ next_state: "Accepted", transition_uuid: "a" }] },
		{ action: "Review", targets: [{ next_state: "Returned", transition_uuid: "b" }] },
		{ action: "Review", targets: [{ next_state: "Returned", transition_uuid: "c" }] },
	]);
	await processUTWorkflow(frm);
	const labels = controls.filter((control) => control.label.includes("data-workflow-style"));
	assert.equal(new Set(labels.map(({ label }) => label)).size, 3);
	assert.equal(mobile.length, 4);
	assert.match(labels[0].content, /Accepted/u);
	assert.match(labels[1].content, /Returned/u);
});

test("a queued refresh invalidates an earlier response for the same timesheet", async () => {
	const { frm, controls } = setup();
	let answer;
	frappe.dinext.workflowRequest = () => new Promise((resolve) => { answer = resolve; });
	const loading = processUTWorkflow(frm);
	frm._ut_refresh_pending = true;
	answer({ actions });
	await loading;
	assert.equal(controls.length, 0);
	frm._ut_refresh_pending = false;
	getActions(actions.slice(0, 1));
	await processUTWorkflow(frm);
	assert.equal(controls.length, 2);
});

test("a failed transition request leaves just the available Help icon", async () => {
	const { frm, controls } = setup();
	frappe.dinext.workflowRequest = async () => { throw new Error("Unavailable"); };
	await processUTWorkflow(frm);
	assert.equal(controls.length, 1);
	assert.equal(controls[0].group, undefined);
	assert.equal(controls[0].attributes["aria-label"], "Help");
	frappe.dinext.workflowDiagramAvailable = () => false;
	await processUTWorkflow(frm);
	assert.equal(controls.length, 0);
});

test("a delayed Workflow response cannot render controls for another timesheet", async () => {
	const { frm, controls } = setup();
	let answer;
	frappe.dinext.workflowRequest = () => new Promise((resolve) => { answer = resolve; });
	const loading = processUTWorkflow(frm);
	frm.doc.name = "UT-2";
	answer({ actions });
	await loading;
	assert.equal(controls.length, 0);
});

test("dirty forms clear controls and ignore an in-flight Workflow response", async () => {
	const { frm, controls, handlers } = setup();
	getActions(actions.slice(0, 1));
	await processUTWorkflow(frm);
	assert.equal(controls.length, 2);
	let answer;
	frappe.dinext.workflowRequest = () => new Promise((resolve) => { answer = resolve; });
	const loading = processUTWorkflow(frm);
	frm.doc.__unsaved = 1;
	handlers.get("dirty.utWorkflow")();
	answer({ actions });
	await loading;
	assert.equal(controls.length, 0);
});

test("the approver banner follows the parent timesheet status and position tooltips retain the names", async () => {
	const { frm, banner } = setup();
	await showTimesheetDashboard(frm);
	assert.deepEqual(banner(), ["Reviewer"]);
	for (const status of ["Draft", "Approved", "Rework", "Rejected"]) {
		frm.doc.ut_status = status;
		await showTimesheetDashboard(frm);
		assert.deepEqual(banner(), [], status);
		assert.equal(frm.ut.rows[0].approver_tooltip, "Reviewer");
	}
});

test("a delayed approver response does not restore the banner after leaving Pending Approval", async () => {
	const { frm, banner } = setup();
	let answer;
	frappe.dinext.workflowRequest = (method) => method.endsWith("get_pending_approvers")
		? new Promise((resolve) => { answer = resolve; }) : Promise.resolve([]);
	const loading = showTimesheetDashboard(frm);
	frm.doc.ut_status = "Approved";
	answer(approvalRows);
	await loading;
	assert.deepEqual(banner(), []);
});

test("the dashboard starts independent reads together and discards results for an old timesheet", async () => {
	const { frm, banner } = setup();
	const methods = [];
	let answer;
	frappe.dinext.workflowRequest = (method) => {
		methods.push(method.split(".").at(-1));
		return method.endsWith("get_pending_approvers")
			? new Promise((resolve) => { answer = resolve; }) : Promise.resolve([]);
	};
	const loading = showTimesheetDashboard(frm);
	assert.deepEqual(methods, ["get_pending_approvers", "get_deadline_state", "get_timesheet_rebuild_rounds"]);
	frm.doc.name = "UT-2";
	answer(approvalRows);
	await loading;
	assert.deepEqual(banner(), []);
	assert.equal(frm.ut.rows[0].approver_tooltip, "");
});
