const helper = "dinext_timesheets.tests.deadline_ui";
const fixtures = {};
let fixture;

function loginAuthor() {
	cy.login(fixture.user, fixture.password);
	cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.timesheet)}`);
}

function assertOverdueList() {
	cy.window().should(win => {
		expect(win.cur_list?.doctype).to.eq("User Timesheet");
	});
	cy.get(".list-row-container").should("have.length", 1).and("contain.text", fixture.timesheet);
	cy.get(".list-row-container").should("not.contain.text", fixture.empty).and("not.contain.text", fixture.pending);
}

function openNewForm(doctype) {
	cy.window().then(win => {
		return win.frappe.model.with_doctype(doctype).then(() => {
			const doc = win.frappe.model.get_new_doc(doctype);
			return win.frappe.set_route("Form", doctype, doc.name);
		});
	});
	cy.window().should(win => {
		expect(win.frappe.get_route()[1]).to.eq(doctype);
		expect(win.frappe.views.formview[doctype]?.frm.doc.doctype).to.eq(doctype);
	});
}

function overdueReminder() {
	return cy.window().then(win => cy.contains(".modal:visible", win.__("Overdue Timesheets"))).should("be.visible");
}

function clickReminderAction(label) {
	cy.window().then(win => {
		cy.contains(".modal:visible button", win.__(label)).should($button => {
			const dialog = win.cur_dialog;
			expect(dialog?.$wrapper?.[0]).to.eq($button.closest(".modal")[0]);
			expect(dialog.display).to.be.true;
		}).click();
		// Wait for Frappe to finish dismissing the reminder before opening the next form.
		cy.contains(".modal:visible", win.__("Overdue Timesheets")).should("not.exist");
	});
}

context("Worker calendar timesheet deadlines", () => {
	before(() => {
		cy.task("deadlineCheckpoint", "bootstrap login");
		cy.login(); cy.openDesk("/app");
		cy.task("deadlineCheckpoint", "seed fixtures");
		for (const language of ["en", "ru"]) {
			cy.call(`${helper}.seed_deadline_ui`, { language }).then(res => {
				fixtures[language] = res.body.message;
			});
		}
	});
	beforeEach(() => {
		fixture = fixtures.en;
		cy.task("deadlineCheckpoint", Cypress.currentTest.title);
	});
	after(() => {
		const seeded = Object.values(fixtures);
		if (!seeded.length) return;
		cy.login(); cy.openDesk("/app");
		for (const item of seeded) cy.call(`${helper}.cleanup_deadline_ui`, { user: item.user });
	});

	it("filters timesheet deadline rows by the selected chart metric", () => {
		cy.login(fixture.user, fixture.password);
		const report = encodeURIComponent("Timesheet Deadline Discipline");
		const author = encodeURIComponent(fixture.user);
		const metric = '[data-fieldname="chart_metric"] select';
		cy.openDesk(`/app/query-report/${report}?author=${author}&chart_metric=Submission`);

		cy.get(metric).should("have.value", "Submission");
		cy.get(".report-wrapper")
			.should("be.visible")
			.and("contain.text", fixture.timesheet)
			.and("not.contain.text", fixture.empty)
			.and("not.contain.text", fixture.pending);

		cy.get(metric).select("Approval");
		cy.contains(".msg-box", "Nothing to show").should("be.visible");
		cy.get(".report-wrapper").should("not.be.visible");
		cy.window().should((win) => {
			expect(win.frappe.query_report.get_filter_value("author")).to.eq(fixture.user);
		});
	});

	it("recalculates on an actual form save and reads overdue independently of the old flag", () => {
		loginAuthor();
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.timesheet)}`);
		cy.window().should(win => expect(win.cur_frm?.doc.name).to.eq(fixture.timesheet));
		cy.intercept("POST", "**/api/method/frappe.desk.form.save.savedocs").as("saveDeadline");
		cy.window().then(async win => {
			await win.cur_frm.set_value("is_overdue", 0);
			void win.cur_frm.save();
		});
		cy.wait("@saveDeadline").its("response.statusCode").should("eq", 200);
		cy.call("dinext_timesheets.deadlines.get_deadline_state", { name: fixture.timesheet }).then(res => {
			expect(res.body.message).to.deep.eq({ deadline: fixture.next_deadline, overdue: true });
			fixture.deadline = fixture.next_deadline;
		});
		cy.get(".form-message:visible").should("contain.text", "Submission deadline");
	});

	for (const language of ["en", "ru"]) for (const theme of ["light", "dark"]) {
		it(`shows matching form/card/list in ${language}, ${theme} theme`, () => {
			fixture = fixtures[language];
			loginAuthor();
			cy.window().its("frappe.boot.lang").should("eq", language);
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.get(".form-message:visible").should("contain.text", language === "ru" ? "Срок отправки" : "Submission deadline");
			cy.screenshot(`deadline-form-${language}-${theme}`, { capture: "viewport" });
			cy.openDesk(`/app/${encodeURIComponent("мои-таймшиты")}`);
			cy.window().its("frappe.boot.lang").should("eq", language);
			cy.window().then(win => win.frappe.ui.set_theme(theme));
			cy.contains(".number-widget-box", /просроч|overdue/i).as("overdueCard");
			cy.get("@overdueCard").find(".number").should("have.text", "1");
			cy.screenshot(`deadline-card-${language}-${theme}`, { capture: "viewport" });
			cy.get("@overdueCard").find(".widget-body").click();
			assertOverdueList();
			for (const doctype of ["Task", "Issue"]) {
				cy.window().then(win => win.localStorage.removeItem(`${win.location.host}:${fixture.user}:timesheet-overdue-until`));
				openNewForm(doctype);
				overdueReminder();
				cy.screenshot(`deadline-${doctype.toLowerCase()}-${language}-${theme}`, { capture: "viewport" });
				clickReminderAction("Go to Timesheets");
				assertOverdueList();
			}
		});
	}

	it("shares the thirty-minute postpone between Task and Issue", () => {
		loginAuthor();
		cy.openDesk(`/app/user-timesheet/${encodeURIComponent(fixture.timesheet)}`);
		cy.clock(Date.now(), ["Date"]);
		cy.window().then(win => win.localStorage.removeItem(`${win.location.host}:${fixture.user}:timesheet-overdue-until`));
		openNewForm("Task");
		overdueReminder();
		cy.screenshot("deadline-task-reminder", { capture: "viewport" });
		clickReminderAction("Remind Me Later");
		openNewForm("Issue");
		cy.window().then(win => win.frappe.after_ajax());
		cy.get(".modal:visible").should("not.exist");
		cy.tick(30 * 60 * 1000 - 1);
		cy.window().then(win => win.frappe.views.formview.Issue.frm.refresh());
		cy.get(".modal:visible").should("not.exist");
		cy.tick(1);
		cy.window().then(win => win.frappe.views.formview.Issue.frm.refresh());
		overdueReminder();
		cy.screenshot("deadline-issue-reminder", { capture: "viewport" });
		clickReminderAction("Go to Timesheets");
		assertOverdueList();
	});
});
