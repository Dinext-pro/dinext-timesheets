"""Run independent groups of the pinned Timesheets acceptance suites."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from timesheets_bench import APP, BENCH, RECIPE, RUNTIME, restore

BROWSER_TIMES = {
    "workflow_scenario_timesheets.js": 128, "timesheet_position_votes.js": 115,
    "timesheet_team_lead.js": 91, "worker_calendar_deadlines.js": 88,
    "ut_workflow_resubmission_and_deputy.js": 66, "ut_form_workflow_position_failures.js": 48,
    "ut_empty_approval.js": 43, "afl_workflow_comment_banner.js": 24,
    "workflow_transition_style.js": 24, "application_for_leave.js": 13,
}
SERVER_TIMES = {
    "test_empty_timesheet_approval": 36, "test_workflow_scenario_timesheet_integration": 24,
    "test_workflow_position_batch_failures": 21, "test_timesheet_team_lead_access": 18,
    "test_deadline_integration": 18, "test_approval_fingerprint_integration": 16,
    "test_workflow_resubmission": 15,
}
SITE = "ci.test"
EXTRA_SERVER = (
    ("dinext_timesheets.tests.test_approval_fingerprint_integration", "utp-edit",
     "test_renaming_open_edit_transition_keeps_the_prior_approval"),
    ("dinext_timesheets.test_workflow_transition_styles", "transition-styles", None),
    ("dinext_timesheets.tests.test_deadline_workspace_charts", "deadline-workspace", None),
)


def load_runner(temporary):
    original = RUNTIME / "workflow/workflow_acceptance.py"
    acceptance = temporary / original.name
    shutil.copyfile(original.with_name("public-apps.json"), acceptance.with_name("public-apps.json"))
    script = original.read_text()
    electron = '"electron", *config_args, "--spec"'
    if script.count(electron) != 1:
        raise RuntimeError("Pinned Chromium command changed in the Workflow runner")
    acceptance.write_text(script.replace(electron, 'os.environ["WORKFLOW_CHROME_PATH"], *config_args, "--spec"'))
    return runpy.run_path(str(acceptance))


def browser(bench, runner, group, artifacts):
    from parallel_ci import allocate, browser_reports

    native = group == 4
    specs = runner["NATIVE_SPECS"][APP] if native else allocate(runner["SPECS"][APP], BROWSER_TIMES, 4)[group]
    if group == 0:
        specs = (*specs, "issue_form_layout.js")
    if not specs:
        raise RuntimeError("No Timesheets Cypress specs in this group")
    runner["NATIVE_SPECS" if native else "SPECS"][APP] = specs
    setting = runner["ENGINE_SETTING"]
    bench.run("bench", "set-config", "--global", setting, "None")
    if native:
        bench.site("set-config", setting, "0", "--parse")
    else:
        bench.site("set-config", setting, "None")
    bench.site("clear-cache")
    runner["run_browser"](BENCH, APP, artifacts, native=native)
    browser_reports(list(artifacts.glob("browser-*.xml")), [f"cypress/integration/{spec}" for spec in specs])


def server(bench, runner, group, artifacts, source):
    from parallel_ci import allocate

    modules = runner["SERVER_TESTS"][APP]
    weights = {module: SERVER_TIMES.get(module, 2) for module in modules}
    selected = allocate(list(modules), weights, 2)[group]
    if not selected:
        raise RuntimeError("No Timesheets server suites in this group")
    runner["SERVER_TESTS"][APP] = {module: modules[module] for module in selected}
    failures = runner["run_server"](BENCH, APP, artifacts)
    if failures:
        raise RuntimeError("Failing Workflow server suites: " + ", ".join(failures))
    if group == 1:
        bench.run(
            sys.executable, "-m", "unittest",
            "dinext_timesheets.tests.test_utp_edit_fixture",
            "dinext_timesheets.tests.test_issue_form_layout",
            cwd=source,
        )
        for module, name, test in EXTRA_SERVER:
            report = artifacts / f"server-{name}.xml"
            arguments = ["--test", test] if test else []
            bench.site("run-tests", "--app", APP, "--skip-before-tests", "--skip-test-records", "--module", module,
                       *arguments, f"--junit-xml-output={report}")
            runner["check_report"](report, reject_skipped=True)


def main():
    source, suite, group, reports = sys.argv[1:]
    source = Path(source).resolve()
    artifacts = Path(reports).resolve()
    group = int(group)
    bench = restore(source, "workflow")
    bench.run(BENCH / "env/bin/python", "-c", "from frappe.model.db_query import DatabaseQuery; "
              "assert not hasattr(DatabaseQuery, 'final_permission_query_conditions_version')")
    bench.site("execute", "erpnext.setup.utils.before_tests")
    artifacts.mkdir(exist_ok=True, parents=True)
    order = json.loads(RECIPE.read_text())["order"]
    installed = {
        app: subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=BENCH / "apps" / app, text=True).strip()
        for app in ("frappe", *order)
    }
    with tempfile.TemporaryDirectory() as directory:
        runner = load_runner(Path(directory))
        pins = json.loads((source / ".github/ci/timesheets-pins.json").read_text())
        revisions = runner["DEPENDENCIES"] | {"dinext_common": pins["workflow_ref"], APP: os.environ["GITHUB_SHA"]}
        if any(revisions.get(app) != revision for app, revision in installed.items()):
            raise RuntimeError("Installed Workflow revisions differ from the pinned acceptance catalog")
        (artifacts / "revisions.json").write_text(json.dumps(revisions, indent=2) + "\n")
        (artifacts / "installed-revisions.json").write_text(json.dumps(installed, indent=2) + "\n")
        if suite == "browser":
            version = subprocess.check_output([os.environ["WORKFLOW_CHROME_PATH"], "--version"], text=True)
            if not version.strip().startswith(f"Google Chrome for Testing {pins['chrome_version']}"):
                raise RuntimeError(f"Expected pinned Chrome for Testing {pins['chrome_version']}")
            browser(bench, runner, group, artifacts)
        elif suite == "server":
            server(bench, runner, group, artifacts, source)
        else:
            raise SystemExit("Unexpected Timesheets acceptance group")
    (artifacts / "passed.json").write_text(json.dumps({"sha": os.environ["GITHUB_SHA"], "suite": suite, "group": group}) + "\n")


if __name__ == "__main__":
    main()
