context("Issue form layout", () => {
	it("shows contact and project details in Reference", () => {
		cy.login();
		cy.openDesk();
		cy.window().then(async ({ frappe }) => {
			await frappe.model.with_doctype("Issue");
			const draft = frappe.model.get_new_doc("Issue");
			return frappe.set_route("Form", "Issue", draft.name);
		});

		const fields = {
			contact: "custom_reference",
			email_account: "custom_reference",
			project: "custom_reference",
			company: "custom_reference",
			service_level_agreement: "custom_sla",
			resolution_details: "custom_response__resolution",
		};
		for (const [field, tab] of Object.entries(fields)) {
			cy.get(`.frappe-control[data-fieldname="${field}"]`, { timeout: 15000 })
				.closest('[role="tabpanel"]')
				.should("have.attr", "id", `issue-${tab}`);
		}
	});
});
