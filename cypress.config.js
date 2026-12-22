module.exports = {
	includeShadowDom: true,
	defaultCommandTimeout: 120000,
	pageLoadTimeout: 120000,
	requestTimeout: 180000,
	responseTimeout: 180000,
	viewportWidth: 1440,
	viewportHeight: 900,
	video: false,
	experimentalMemoryManagement: true,
	numTestsKeptInMemory: 0,
	retries: {
		runMode: 0,
		openMode: 0,
	},
	e2e: {
		setupNodeEvents(on, config) {
			const { execFileSync } = require("node:child_process");
			const path = require("node:path");
			const site = process.env.FRAPPE_SITE || "localhost";
			function execute(method, args = []) {
				const output = execFileSync("bench", ["--site", site, "execute", method, ...args], {
					cwd: process.env.FRAPPE_BENCH_DIR || path.resolve(__dirname, "../.."),
					encoding: "utf8", timeout: 300000, env: { ...process.env, DEV_SERVER: "1" },
				});
				return JSON.parse(output.trim().split("\n").at(-1));
			}
			function run(method, module = "my_timesheets_cards_ui", args = []) {
				const siteUrl = execute("frappe.utils.get_site_url", ["--args", JSON.stringify([site])]);
				if (new URL(siteUrl).origin !== new URL(config.baseUrl).origin) {
					throw new Error("The Cypress base URL must match the bench site selected by FRAPPE_SITE.");
				}
				const benchArgs = args.length ? ["--args", JSON.stringify(args)] : [];
				return execute(`dinext_timesheets.tests.${module}.${method}`, benchArgs);
			}
			on("task", {
				deadlineCheckpoint(message) {
					process.stdout.write(`DEADLINE: ${message}\n`);
					return null;
				},
				portalTimesheetsSeed: () => run("seed", "portal_timesheets_ui"),
				portalTimesheetsCleanup: (key) => run("cleanup", "portal_timesheets_ui", [key]),
				numberCardsSeed: () => run("cli_seed"),
				numberCardsCleanup: () => run("cli_cleanup"),
				numberCardsReopen: () => run("cli_reopen"),
				timesheetPositionVotesSeed: (native) => run("seed", "position_votes_ui", [Number(native)]),
				timesheetPositionVotesCleanup: () => run("cleanup", "position_votes_ui"),
				timesheetResubmissionSeed: () => run("cli_seed_resubmission", "timesheet_workflow_regression_ui"),
				timesheetResubmissionCleanup: () => run("cli_cleanup_resubmission", "timesheet_workflow_regression_ui"),
				timesheetDeputySeed: () => run("cli_seed_deputy", "timesheet_workflow_regression_ui"),
				timesheetDeputyRevoke: (grant) => run("cli_revoke_deputy", "timesheet_workflow_regression_ui", [grant]),
				timesheetDeputyCleanup: () => run("cli_cleanup_deputy", "timesheet_workflow_regression_ui"),
				timesheetTeamLeadSeed: () => run("cli_seed", "timesheet_team_lead_ui"),
				timesheetTeamLeadCleanup: () => run("cli_cleanup", "timesheet_team_lead_ui"),
				nativeEmptyTimesheetSeed: () => run("cli_seed_native", "empty_timesheet_ui"),
				nativeEmptyTimesheetCleanup: (name) => run("cli_cleanup", "empty_timesheet_ui", [name]),
				emptyTimesheetScheduleSeed: (schedule) => run("seed", "empty_timesheet_ui", [0, schedule]),
				emptyTimesheetScheduleCleanup: (name) => run("cleanup", "empty_timesheet_ui", [name]),
			});
		},
		baseUrl: "http://localhost:8000",
		specPattern: "cypress/integration/**/*.js",
		supportFile: "cypress/support/e2e.js",
		testIsolation: true,
	},
};
