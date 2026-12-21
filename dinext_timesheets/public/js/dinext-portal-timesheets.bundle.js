/* global dinext_common */
const { register, el, button, link, avatar, bar, spark } = dinext_common.dashboard.insights;

const monthName = (value) =>
	new Intl.DateTimeFormat((frappe.boot.lang || "en").replace("_", "-"), {
		month: "short",
		year: "numeric",
	}).format(new Date(value + "T12:00:00"));
const number = (value) => format_number(value, null, Number.isInteger(value) ? 0 : 2);
const percent = (value) => (value == null ? "—" : number(value) + "%");
const hours = (value) => (value == null ? "—" : __("{0} h", [number(value)]));
const date = (value) => frappe.datetime.str_to_user(value);

function period(parent, data, change) {
	const controls = el(parent, "div", "", "dx-line mb-1");
	function shift(symbol, label, month) {
		const node = button(controls, symbol, () => change({ month }));
		node.setAttribute("aria-label", label);
		node.title = label;
		node.disabled = !month;
	}
	shift("‹", __("Previous month"), data.previous);
	el(controls, "strong", monthName(data.month));
	shift("›", __("Next month"), data.next);
}

function utilization(parent, data) {
	const line = el(parent, "div", "", "dx-line flex-wrap");
	if (data.norm == null) {
		if (data.effective.length) {
			const low = percent(data.effective[0]);
			const high = percent(data.effective.at(-1));
			el(line, "strong", low === high ? low : low + " – " + high, "dx-metric");
			el(line, "span", __("Plan on {0}", [date(data.as_of)]));
		} else {
			el(line, "strong", __("No active utilization plan"));
		}
		el(parent, "div", data.approved
			? __("No comparable approved hours")
			: __("No approved timesheets this month"), "dx-meta");
		return;
	}

	if (data.norm === 0) {
		el(line, "strong", __("No working hours required"));
	} else {
		el(line, "strong", percent(data.actual), "dx-metric");
		el(line, "span", __("Plan {0}", [percent(data.plan)]));
		const delta = (data.variance > 0 ? "+" : "") + number(data.variance);
		el(line, "strong", __("{0} pp", [delta]), data.variance < 0 ? "dx-negative" : "dx-positive");
		if (data.chart) bar(parent, data.actual, data.plan);
	}
	el(parent, "div", __("Utilized {0} · Planned {1} · Required {2}", [
		hours(data.actual_hours), hours(data.plan_hours), hours(data.norm),
	]), "dx-meta");
	el(parent, "div", __("Plan fulfillment {0}", [percent(data.fulfillment)]), "dx-meta");
}

function workingTime(parent, data) {
	if (data.worked == null) {
		el(parent, "div", data.statuses.length
			? __("Working hours unavailable")
			: __("No matching timesheets"), "dx-meta");
		return;
	}
	const line = el(parent, "div", "", "dx-line flex-wrap");
	el(line, "strong", hours(data.worked), "dx-metric");
	el(line, "span", __("Required {0}", [hours(data.norm)]));
	if (data.progress != null) {
		el(line, "span", percent(data.progress));
		if (data.chart) bar(parent, data.progress);
	}
}

const utilizationColors = {
	met: "var(--green-500, #2f9e44)",
	near: "var(--yellow-500, #e5a900)",
	below: "var(--orange-500, #e87922)",
	unknown: "var(--gray-400, #9ca3af)",
};

function utilizationBand({ actual, plan }, tolerance) {
	if (!Number.isFinite(actual) || !Number.isFinite(plan)) {
		return { kind: "unknown", label: __("No comparable utilization") };
	}
	if (actual >= plan) return { kind: "met", label: __("Utilization plan met") };
	const shortfall = Math.round((plan - actual) * 100) / 100;
	if (shortfall <= tolerance) {
		return { kind: "near", label: __("Utilization within allowed shortfall") };
	}
	return { kind: "below", label: __("Utilization below allowed shortfall") };
}

function trend(parent, items, tolerance, change) {
	if (!items?.length || items.length < 2) return;
	const values = items.map((item) => item.actual);
	const graph = values.filter(Number.isFinite).length > 1
		? spark(el(parent, "div", "", "timesheet-utilization-chart"), values)
		: null;
	const group = el(parent, "details", "", "dx-meta");
	el(group, "summary", __("Utilization over {0} months", [items.length]));
	items.forEach((point, index) => {
		const line = el(group, "div", "", "dx-line flex-wrap");
		const month = monthName(point.month);
		const actual = percent(point.actual);
		const { kind, label: bandLabel } = utilizationBand(point, tolerance);
		const title = __("Actual {0} · Plan {1}", [actual, percent(point.plan)]) + " · " + bandLabel;
		if (graph) {
			const column = graph.children[index];
			column.classList.add("timesheet-utilization-" + kind);
			column.style.backgroundColor = utilizationColors[kind];
			column.title = month + " · " + title;
			const label = el(column, "strong", actual, "timesheet-utilization-value");
			const fill = Number.parseFloat(column.style.getPropertyValue("--size")) || 0;
			// Keep the full line of text above bars with less than half the chart height.
			label.classList.toggle("above-bar", fill < 50);
		}
		button(line, month, () => change({ month: point.month }), "btn btn-link btn-xs");
		el(line, "span", title);
	});
}

function sheet(parent, row) {
	const range = date(row.start) + (row.end && row.start !== row.end ? " – " + date(row.end) : "");
	const line = el(parent, "div", "", "dx-line flex-wrap");
	if (row.name) {
		link(line, { parts: ["Form", "User Timesheet", row.name], label: range });
	} else {
		el(line, "span", range, "dx-meta");
	}
	el(line, "span", row.status, "dx-meta");
}

function member(parent, row, isUtilization) {
	const group = el(parent, "details");
	const summary = el(group, "summary", "", "dx-entry");
	avatar(summary, row.employee, row.photo);
	el(summary, "span", row.employee);
	let value = hours(row.worked) + " / " + hours(row.norm);
	if (isUtilization) {
		value = row.actual != null
			? __("Actual {0} · Plan {1}", [percent(row.actual), percent(row.plan)])
			: row.effective != null
				? __("Plan {0}", [percent(row.effective)])
				: __("No active utilization plan");
	}
	el(summary, "span", value + " ▾", "dx-meta ml-auto");
	if (isUtilization && row.norm != null) {
		el(group, "div", __("Utilized {0} · Planned {1} · Required {2}", [
			hours(row.actual_hours), hours(row.plan_hours), hours(row.norm),
		]), "dx-meta");
	}
	if (!row.sheets.length) el(group, "div", __("No matching timesheets"), "dx-meta");
	for (const entry of row.sheets) sheet(group, entry);
}

function details(parent, data, isUtilization) {
	if (!data.details?.length) return;
	const rows = data.team ? data.details : data.details[0].sheets;
	let target = parent;
	rows.forEach((row, index) => {
		if (index === data.limit) {
			target = el(parent, "details");
			el(target, "summary", __("More rows ({0})", [rows.length - index]), "dx-meta");
		}
		if (data.team) member(target, row, isUtilization);
		else sheet(target, row);
	});
}

function render(parent, data, change) {
	const isUtilization = data.plan_hours !== undefined;
	period(parent, data, change);
	if (isUtilization) utilization(parent, data);
	else workingTime(parent, data);
	if (data.team && !data.status_filter) {
		el(parent, "div", __("Approved timesheets for {0} of {1} people", [
			data.approved, data.members,
		]), "dx-meta");
		if (isUtilization && data.compared !== data.approved) {
			el(parent, "div", __("People included in comparison · {0}", [data.compared]), "dx-meta");
		}
	}
	if (!data.statuses.length && data.status_filter) el(parent, "div", data.status_filter, "dx-meta");
	if (data.statuses.length) {
		el(parent, "div", data.statuses.map(({ label, count }) => label + " × " + count).join(" · "), "dx-meta");
	}
	trend(parent, data.trend, data.utilization_shortfall, change);
	details(parent, data, isUtilization);
	if (data.list) link(parent, data.list);
}

register("timesheets_personal_utilization", render);
register("timesheets_team_utilization", render);
register("timesheets_personal_time", render);
register("timesheets_team_time", render);
