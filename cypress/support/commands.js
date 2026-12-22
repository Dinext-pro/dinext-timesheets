import { timesheetWorkflowControl } from "./timesheet_workflow.js";

Cypress.Commands.add("login", (email = "Administrator", password) => {
	const isAdministrator = email === "Administrator";
	const sid = isAdministrator && !password ? Cypress.env("sid") : null;
	const credential = password || (isAdministrator ? Cypress.env("adminPassword") : null);
	if (!sid && !credential) {
		throw new Error(
			isAdministrator
				? "Cypress requires Administrator credentials for the test site. Set CYPRESS_adminPassword or provide a test session."
				: `Cypress requires a password for test user ${email}.`
		);
	}
	return cy.session(
		[email, sid ? "session" : "password"],
		() => {
			if (sid) {
				return cy.setCookie("sid", sid, { httpOnly: true, log: false });
			}
			return cy
				.request({
					url: "/api/method/login",
					method: "POST",
					body: { usr: email, pwd: credential },
					failOnStatusCode: false,
					log: false,
				})
				.then(({ status }) => {
					expect(status, `Test site login for ${email}`).to.eq(200);
				});
		},
		{
			cacheAcrossSpecs: false,
			validate() {
				return cy
					.request({
						url: "/api/method/frappe.auth.get_logged_user",
						failOnStatusCode: false,
						log: false,
					})
					.then(({ status, body }) => {
						expect(status, `Test site session for ${email}`).to.eq(200);
						expect(body.message).to.eq(email);
					});
			},
		}
	);
});

Cypress.Commands.add("call", (method, args, { failOnStatusCode = true, timeout } = {}) => {
	return cy
		.window()
		.its("frappe.csrf_token")
		.then((csrf_token) => {
			const request = {
				url: `/api/method/${method}`,
				method: "POST",
				body: args || {},
				failOnStatusCode,
				headers: {
					Accept: "application/json",
					"Content-Type": "application/json",
					"X-Frappe-CSRF-Token": csrf_token,
				},
			};
			if (timeout) request.timeout = timeout;
			return cy.request(request).then((res) => {
				if (failOnStatusCode) {
					expect(res.status).to.eq(200);
				}
				return res;
			});
		});
});

Cypress.Commands.add("openDesk", (path) => {
	cy.request({ url: path || "/app", timeout: 180000 });
	cy.visit(path || "/app");
	cy.window().its("frappe.csrf_token").should("be.a", "string").and("not.eq", "None");
	cy.window().its("frappe.session.user").should("not.eq", "Guest");
});

Cypress.Commands.add("clickWorkflowAction", (action, screenshot) => {
	return cy.window().should((win) => {
		expect(timesheetWorkflowControl(win, action).length, action).to.eq(1);
	}).then((win) => {
		const control = timesheetWorkflowControl(win, action);
		const toggle = control.closest(".inner-group-button").children("button[data-toggle=dropdown]");
		if (toggle.length && toggle.attr("aria-expanded") !== "true") {
			cy.wrap(toggle).click({ scrollBehavior: false });
		}
		cy.wrap(control).should("be.visible");
		if (screenshot) cy.screenshot(screenshot, { capture: "viewport" });
		return cy.wrap(timesheetWorkflowControl(win, action)).click({ scrollBehavior: false });
	});
});

Cypress.Commands.add("noPermissionDialog", () => {
	cy.get("body").should(($body) => {
		const text = $body[0].innerText;
		expect(text.includes("Нет разрешения"), "Russian permission error").to.eq(false);
		expect(text.includes("Not permitted"), "permission error").to.eq(false);
		expect(/no permission/i.test(text), "permission error").to.eq(false);
	});
});
