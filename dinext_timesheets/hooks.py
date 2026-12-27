app_name = "dinext_timesheets"
app_title = "Dinext Timesheets"
app_publisher = "Dinext"
app_description = "Dinext Timesheets"
app_email = "info@dinext.ru"
app_license = "GNU General Public License (v3)"

# closeout-decouple live probe 2 (2026-09-19)

# Apps
# ------------------

fixtures = [
    {
        "doctype": "Email Template",
        "filters": [["name", "in", [
            "Dinext Timesheet Workflow Correction",
            "Dinext Timesheet Workflow Digest",
            "Dinext Timesheet Workflow Deadline Digest",
        ]]],
    },
    {
        "doctype": "List View Settings",
        "filters": [["name", "=", "User Timesheet Position"]],
    },
    "Type Of Leave",    
    {
        "doctype": "Workflow State",
        "filters": [["name", "not in", ["Draft", "Editing", "Pending Approval", "Approved", "Rejected"]]],
    },
    {
        "doctype": "Workflow Action Master",
        "filters": [["name", "not in", ["Submit for Approval", "Approve", "Reject", "Stop Workflow", "Edit"]]],
    },
    {
        "doctype": "Calendar View",
        "filters": [
            ["name", "in", ["AFL"]]
        ]
    },
    {
        "doctype": "Custom Field",
        "filters": [
            ["module", "in", ["Dinext Timesheets"]]
        ]
    },
    {
        "doctype": "Property Setter",
        "or_filters": [
            ["module", "in", ["Dinext Timesheets"]],
            ["name", "in", ["Issue-main-field_order"]],
        ]
    },
    {
        "doctype": "Client Script",
        "filters": [
            ["module", "in", ["Dinext Timesheets"]],
            ["enabled", "=", 1],
        ]
    },
    {
        "doctype": "Server Script",
        "filters": [
            ["module", "in", ["Dinext Timesheets"]],
            ["disabled", "=", 0],
            ["name", "not in", ["AFL_Calculate_Hours", "AFL_Projects"]],
        ]
    },
    {
        "doctype": "Web Page",
        "filters": [
            ["module", "in", ["Dinext Timesheets"]],       
        ]
    },    
    {
        "doctype": "Timesheet Template",
        "filters": [
            ["name", "in", "Внутренняя команда РФ"]
        ]
    },
    {
        "doctype": "Working Hours On Date",
        "filters": [
            ["name", "in", ["Сокращенные рабочие дни РФ"]]
        ]
    },

]

required_apps = ["dinext_common", "dinext_projects", "dinext_projects_pl", "doctype_permission"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "dinext_timesheets",
# 		"logo": "/assets/dinext_timesheets/logo.png",
# 		"title": "Dinext Timesheets",
# 		"route": "/dinext_timesheets",
# 		"has_permission": "dinext_timesheets.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/dinext_timesheets/css/dinext_timesheets.css"
# app_include_js = "/assets/dinext_timesheets/js/dinext_timesheets.js"

# include js, css files in header of web template
# web_include_css = "/assets/dinext_timesheets/css/dinext_timesheets.css"
# web_include_js = "/assets/dinext_timesheets/js/dinext_timesheets.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "dinext_timesheets/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# User Timesheet UI → public/js/user_timesheet (ISS-2026-00926 try3)
doctype_js = {
	"Task": "public/js/timesheet_deadline_reminder.js",
	"Issue": "public/js/timesheet_deadline_reminder.js",
	"User Timesheet": [
		"public/js/user_timesheet/entry.js",
	],
}
doctype_list_js = {
	"User Timesheet": [
		# reprocess helpers before status_color onload
		"public/js/user_timesheet/list/reprocess_je.js",
		"public/js/user_timesheet/list/status_color.js",
	],
	"User Timesheet Position": [
		"public/js/user_timesheet_position/list/style.js",
		"public/js/user_timesheet_position/list/period_filter.js",
		"public/js/user_timesheet_position/list/functions.js",
		"public/js/user_timesheet_position/list/history.js",
		"public/js/user_timesheet_position/list/custom_listview.js",
		"public/js/user_timesheet_position_list.js",
	],
}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "dinext_timesheets/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "dinext_timesheets.utils.jinja_methods",
# 	"filters": "dinext_timesheets.utils.jinja_filters"
# }

# Installation
# ------------

before_install = "dinext_timesheets.install.before_install"
after_install = "dinext_timesheets.install.after_install"
before_migrate = [
    "dinext_timesheets.setup.application_for_leave.disable_superseded_server_scripts",
    "dinext_timesheets.patches.v1_0.unify_utp_workflow_status.guard_parallel_migration",
    "dinext_timesheets.workflow_email.ensure_approval_email_templates",
]
after_migrate = [
    "dinext_timesheets.install.after_migrate",
    "dinext_timesheets.patches.v1_0.migrate_timesheet_management_votes.reconcile_after_migrate",
    "dinext_timesheets.setup.email_notifications.reconcile_email_defaults",
]
after_sync = [
    "dinext_timesheets.setup.application_for_leave.disable_superseded_server_scripts",
    "dinext_timesheets.setup.deadlines.configure_deadline_metadata",
    "dinext_timesheets.install.seed_workflow_configuration_on_install",
]
extend_bootinfo = ["dinext_timesheets.boot.extend_bootinfo"]

# Uninstallation
# ------------

# before_uninstall = "dinext_timesheets.uninstall.before_uninstall"
# after_uninstall = "dinext_timesheets.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "dinext_timesheets.utils.before_app_install"
# after_app_install = "dinext_timesheets.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "dinext_timesheets.utils.before_app_uninstall"
# after_app_uninstall = "dinext_timesheets.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "dinext_timesheets.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

permission_query_conditions = {
	"User Timesheet Position": "dinext_timesheets.timesheet_settings.utp_list_conditions",
}
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events
# User Timesheet domain events (ISS-2026-00926 try3 phase 2 block A)
# Canon bodies: demodev Server Scripts — disable matching SS on site after cutover.

doc_events = {
	"Application For Leave": {
		"on_change": "dinext_timesheets.manual_review.review_changed_leave",
		"after_delete": "dinext_timesheets.empty_timesheet_refresh.on_leave_changed",
	},
	"Holiday List": {
		"on_update": "dinext_timesheets.empty_timesheet_refresh.on_calendar_changed",
	},
	"Timesheet Template": {
		"on_update": "dinext_timesheets.empty_timesheet_refresh.on_calendar_changed",
	},
	"Working Hours On Date": {
		"on_update": "dinext_timesheets.empty_timesheet_refresh.on_calendar_changed",
	},
	"Worker": {
		"on_update": "dinext_timesheets.empty_timesheet_refresh.on_calendar_changed",
	},
	"Project": {
		"on_change": "dinext_timesheets.manual_review.review_closed_project",
	},
	"Workflow": {
		"before_import": "dinext_timesheets.setup.utp_edit_action.prepare_workflow_import",
		"validate": [
			"dinext_timesheets.setup.utp_edit_action.validate_position_state_field",
			"dinext_timesheets.empty_timesheet_workflow.validate_workflow",
		],
	},
	"User Timesheet": {
		"before_insert": "dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet.before_insert",
		"before_save": "dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet.before_save",
		# Server Script "After Save" ≡ Document.on_update (JE create/cancel)
		"on_update": ["dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet.on_update",
			"dinext_timesheets.submission_discipline.on_timesheet_update"],
	},
	"User Timesheet Position": {
		"before_insert": "dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet_position.before_insert",
		"before_save": "dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet_position.before_save",
		# Server Script "After Save" ≡ Document.on_update
		# Layer 3 ISS-2026-03288: UTP→UT rollup + Task act_* (SS UTP_UT_Status_V3 disabled local)
		"on_update": [
			"dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet_position.on_update",
			"dinext_timesheets.workflow_approval.on_utp_update",
		],
		"after_insert": "dinext_timesheets.empty_timesheet_workflow.on_position_inserted",
		"on_trash": "dinext_timesheets.dinext_timesheets.user_timesheet.events.user_timesheet_position.on_trash",
	},
	"Comment": {
		# Server Script "After Insert" ≡ Document.after_insert
		"after_insert": [
			"dinext_timesheets.dinext_timesheets.user_timesheet.events.comment.transfer_utp_comment_to_ut",
		],
	},
}

workflow_approval_lock_dependencies = [
	"dinext_timesheets.workflow_approval.lock_dependencies",
]
workflow_approval_pending_approvers = [
	"dinext_timesheets.workflow_approval.pending_approvers",
]
workflow_approval_vote_completed = [
	"dinext_timesheets.workflow_approval.on_vote_completed",
]
workflow_approval_digest_item = [
	"dinext_timesheets.workflow_approval.digest_item",
]
workflow_approval_scoped_digest_item = ["dinext_timesheets.workflow_email.digest_item"]
workflow_approval_email_dependencies = ["dinext_timesheets.workflow_email.email_dependencies"]

# Scheduled Tasks
# ---------------
# TSCrW2 weekly UT create (ISS-2026-00926 phase 2 F). Demodev cron: Mon 08:30.

scheduler_events = {
	"cron": {
		"30 8 * * 1": [
			"dinext_timesheets.dinext_timesheets.user_timesheet.scheduler.create_weekly_timesheets",
		],
	},
}

# Testing
# -------

# before_tests = "dinext_timesheets.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "dinext_timesheets.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "dinext_timesheets.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["dinext_timesheets.utils.before_request"]
# after_request = ["dinext_timesheets.utils.after_request"]

# Job Events
# ----------
# before_job = ["dinext_timesheets.utils.before_job"]
# after_job = ["dinext_timesheets.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"dinext_timesheets.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []


# Allow read-only filtering of historical timesheet status values.
doctype_list_js["User Timesheet"].append("public/js/card_route_filters.js")

workflow_approval_email_context = ["dinext_timesheets.workflow_approval.email_context"]
workflow_approval_email_permission = ["dinext_timesheets.workflow_email.can_receive"]
workflow_approval_email_template_providers = ["dinext_timesheets.workflow_email.approval_email_templates"]
workflow_approval_email_profile_providers = ["dinext_timesheets.workflow_email.approval_email_profiles"]
workflow_approval_approver_group_providers = ["dinext_timesheets.workflow_deadlines.approver_groups"]

workflow_scenario_final_states = {"AFL Workflow": ["Approved"]}

has_permission = {"Number Card": "dinext_timesheets.number_card_permissions.has_permission"}

workflow_approval_candidate_sources = {
    "Application For Leave": ["Project Team"],
    "User Timesheet Position": [
        "Project Team", "Timesheet Worker", "Timesheet Worker and Team Lead at Period Start",
        "Timesheet Worker and Team Lead at Period End",
    ],
    "User Timesheet": ["Timesheet Participants"],
}

workflow_approval_domain_handlers = {
    "Application For Leave": {
        "resolve_approvers": "dinext_timesheets.workflow_candidates.resolve_approvers",
        "validate_vote": "dinext_timesheets.application_for_leave.validate_workflow_vote",
    },
    "User Timesheet": {
        "validate_vote": "dinext_timesheets.empty_timesheet_workflow.validate_vote",
        "resolve_approvers": "dinext_timesheets.workflow_candidates.resolve_approvers",
        "filter_native_transitions": "dinext_timesheets.empty_timesheet_workflow.filter_native_transitions",
    },
    "User Timesheet Position": {
        "resolve_approvers": "dinext_timesheets.workflow_candidates.resolve_approvers",
        "recheck_transition_candidates": "dinext_timesheets.workflow_candidates.recheck_position_candidates",
        "filter_native_transitions": "dinext_timesheets.workflow_candidates.filter_native_position_transitions",
        "filter_native_transitions_for_update": "dinext_timesheets.workflow_candidates.filter_native_position_transitions_for_update",
        "apply_management_transition": "dinext_timesheets.workflow_scenario_actions.replay_legacy_position_transition",
        "vote_context": "dinext_timesheets.workflow_scenario_actions.atomic_timesheet_transition",
        "validate_vote": "dinext_timesheets.workflow_scenario_actions.validate_position_vote",
        "use_authorized_transition": "dinext_timesheets.workflow_scenario_actions.use_authorized_domain_transition",
    },
}

workflow_approval_form_references = {
    "User Timesheet": "dinext_timesheets.workflow_form_references.timesheet_positions",
}

workflow_approval_diagram_reference_labels = {
    "User Timesheet": "dinext_timesheets.workflow_form_references.diagram_position_labels",
}

workflow_approval_localization = {
    "UTP Workflow": "dinext_timesheets.workflow_localization.label_rules",
    "AFL Workflow": "dinext_timesheets.workflow_localization.leave_label_rules",
}

workflow_approval_round_opened = [
	"dinext_timesheets.dinext_timesheets.user_timesheet.events.limits_notify.schedule_limit_notice",
]

workflow_approval_cutover_providers = ["dinext_timesheets.workflow_cutover.configuration"]

workflow_approval_email_presentation_providers = ["dinext_timesheets.workflow_email_presentation.present_email"]
workflow_approval_previous_email_template_providers = ["dinext_timesheets.workflow_email.previous_approval_email_templates"]

override_whitelisted_methods = {
    "dinext_common.workflow_approval.scenarios.timesheet_actions.get_timesheet_position_actions":
        "dinext_timesheets.workflow_approval.get_timesheet_position_actions",
    "dinext_common.workflow_approval.scenarios.timesheet_actions.apply_timesheet_position_action":
        "dinext_timesheets.workflow_approval.apply_timesheet_position_action",
}

workflow_approval_number_card_state_fields = {
    "Application For Leave": "status",
    "User Timesheet Position": "status",
}

dinext_dashboard_providers = ["dinext_timesheets.dashboard.provide"]
