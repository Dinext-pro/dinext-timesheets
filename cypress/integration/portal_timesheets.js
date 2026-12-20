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
