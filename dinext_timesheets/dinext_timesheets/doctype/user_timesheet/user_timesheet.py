# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class UserTimesheet(Document):
	@property
	def empty_timesheet_approval_eligible(self) -> bool:
		from dinext_timesheets.empty_timesheet_workflow import is_approval_eligible

		return is_approval_eligible(self)
