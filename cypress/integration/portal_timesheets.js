const api = "dinext_common.dinext_dashboard.api.get_dashboard";
const widget = (id) => `[data-portal-widget="${id}"]`;

describe("Portal timesheet widgets", () => {
	let fixture;

	before(() => cy.task("portalTimesheetsSeed", null, { log: false }).then((data) => {
		fixture = data;
	}));
	after(() => {
		if (fixture) cy.task("portalTimesheetsCleanup", fixture.key);
	});

	it("colors monthly bars by the plan and keeps their actual values readable", () => {
		cy.login(fixture.employee, fixture.password);
		cy.viewport(320, 844);
		cy.openDesk("/app/my-cabinet");

		const chart = widget("cabinet-utilization") + " .timesheet-utilization-chart";
		cy.get(chart).find(".dx-spark > span").should(($bars) => {
			expect($bars[1].classList.contains("timesheet-utilization-unknown")).to.equal(true);
			expect($bars[2].classList.contains("timesheet-utilization-below")).to.equal(true);
			expect($bars[3].classList.contains("timesheet-utilization-near")).to.equal(true);
			expect($bars[5].classList.contains("timesheet-utilization-met")).to.equal(true);
		});
		cy.get(chart).find(".timesheet-utilization-value").should(($labels) => {
			const doc = $labels[0].ownerDocument;
			const formatPercent = (value) => doc.defaultView.format_number(value, null, Number.isInteger(value) ? 0 : 2) + "%";
			const current = formatPercent(87.5);
			expect(Array.from($labels, (label) => label.textContent)).to.deep.equal([
				"—", "—", "0%", formatPercent(55), "—", current,
			]);
			const latest = $labels[$labels.length - 1];
			expect(latest.parentElement.title).to.include(doc.defaultView.__("Actual {0} · Plan {1}", [current, "75%"]));
			expect(latest.getBoundingClientRect().width).to.be.at.most(latest.parentElement.clientWidth);
			expect(latest.getBoundingClientRect().top).to.be.at.least(latest.parentElement.getBoundingClientRect().top);
			const zero = $labels[2];
			expect(zero.getBoundingClientRect().bottom).to.be.at.most(zero.parentElement.getBoundingClientRect().top);
			for (const label of $labels) {
				expect(doc.defaultView.getComputedStyle(label).backgroundColor)
					.to.equal("rgba(0, 0, 0, 0)");
			}
		});
		cy.get(chart).find(".dx-spark > span").then(($bars) => {
			const doc = $bars[0].ownerDocument;
			const initialTheme = doc.documentElement.getAttribute("data-theme");
			try {
				for (const theme of ["light", "dark"]) {
					doc.documentElement.dataset.theme = theme;
					const colors = [2, 3, 5].map((index) => doc.defaultView.getComputedStyle($bars[index]).backgroundColor);
					expect(new Set(colors).size, theme).to.equal(3);
					expect(colors, theme).not.to.include("rgba(0, 0, 0, 0)");
				}
			} finally {
				if (initialTheme == null) doc.documentElement.removeAttribute("data-theme");
				else doc.documentElement.setAttribute("data-theme", initialTheme);
			}
		});
	});

	it("compares approved timesheets, shows coverage and opens the source list", () => {
		cy.login(fixture.lead, fixture.password);
		cy.openDesk("/app/my-team");
		cy.call(api, { workspace: "My Team" }).its("body.message.widgets").then((widgets) => {
			const summary = widgets.find((row) => row.id === "team-utilization").data;
			expect(summary).to.include({
				actual: 76, plan: 70, variance: 6, fulfillment: 108.57,
				approved: 2, compared: 2, members: 3, norm: 50,
			});
			expect(summary.trend).to.have.length(6);
			expect(summary.trend.at(-2).actual).to.eq(null);
			const hours = widgets.find((row) => row.id === "team-time").data;
			expect(hours).to.include({ norm: 70, worked: 70 });
		});
		cy.get(widget("team-utilization")).should("contain.text", "76%").and("contain.text", "План 70%");
	const columns = widget("team-utilization") + " .timesheet-utilization-chart .dx-spark > span";
	cy.get(columns).eq(3).should("have.class", "timesheet-utilization-near");
	cy.get(columns).last().should("have.class", "timesheet-utilization-met");
		cy.get(widget("team-utilization")).contains("summary", "Елена Морозова").click();
		cy.get(widget("team-utilization")).should("contain.text", "На согласовании");
		cy.get(widget("team-utilization")).find(".portal-employee-avatar").should("have.length", 3);

		cy.login(fixture.employee, fixture.password);
		cy.viewport(390, 844);
		cy.openDesk("/app/my-cabinet");
		cy.call(api, { workspace: "My Cabinet" }).its("body.message.widgets").then((widgets) => {
			const summary = widgets.find((row) => row.id === "cabinet-utilization").data;
			expect(summary).to.include({ actual: 87.5, plan: 75, actual_hours: 35, plan_hours: 30 });
			expect(summary.list.filters.name[1]).to.have.length(2).and.include(fixture.sheet);
		});
		const card = widget("cabinet-utilization");
		cy.get(card).should("contain.text", "Plan 75%").and("contain.text", "Pending Approval");
		cy.get(card).find('[aria-label="Previous month"]').click();
		cy.get(card).should("contain.text", "No approved timesheets this month");
		cy.get(card).find(".dx-metric").should("have.text", "0%");
		cy.get(card).find('[aria-label="Next month"]').click();
		cy.get(card).should("contain.text", "Plan 75%");
		cy.get(widget("cabinet-time")).should("contain.text", "60 h");
		cy.get(card).contains("button", "Open timesheets").click();
		cy.location("pathname").should("include", "/app/user-timesheet");
		cy.get(".list-row").should("have.length", 2);
	});
});
