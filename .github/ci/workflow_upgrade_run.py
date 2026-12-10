"""Verify two real historical app pairs in the already disposable Actions bench."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


BASELINES = {
    "previous": {
        "dinext_common": "2b05f0c4070b06cc05bf689add1f6d7d231a4952",
        "dinext_timesheets": "d2ad72e1b693f9fc0448c064e2399ee6a46509f1",
    },
    "before-report-patch": {
        # This Timesheets release still obtained its Workflow email templates from Common.
        "dinext_common": "6d7780bd5bf772720f9569024ad5c0fe363b1f52",
        "dinext_timesheets": "dc9033f61be3a2bd294ca521ccfef362d8e56389",
    },
}


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("This test requires the disposable GitHub bench and MariaDB service")
    source, runner_path, shared_support = (Path(value).resolve() for value in sys.argv[1:])
    runner_temp = Path(os.environ["RUNNER_TEMP"])
    bench = runner_temp / "dinext-test-bench"
    evidence = bench.parent / "workflow-acceptance"
    evidence.mkdir()
    fixture = Path(__file__).with_name("workflow_upgrade_data.py")

    acceptance = runpy.run_path(str(runner_path))
    config = json.loads((source / ".github/dinext-ci.json").read_text())
    with tempfile.TemporaryDirectory(dir=runner_temp) as directory:
        support = Path(directory) / "ci"
        shutil.copytree(shared_support, support)
        runner = acceptance["configure_runner"](support, config, os.environ["WORKFLOW_COMMON_SHA"])
        subprocess.run([sys.executable, runner, source], check=True, timeout=900)

    def run(*args, cwd=bench, capture=False):
        print("+", " ".join(str(argument) for argument in args), flush=True)
        return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=capture, timeout=420).stdout

    def switch(revisions, *, fetch=False):
        for app, sha in revisions.items():
            app_root = bench / "apps" / app
            if fetch:
                repo = app.replace("_", "-")
                run("git", "fetch", "--no-tags", "--depth=1", f"https://github.com/Dinext-pro/{repo}.git", sha, cwd=app_root)
            if run("git", "status", "--porcelain", "--untracked-files=normal", cwd=app_root, capture=True):
                # Migrations can rewrite fixture files in this disposable checkout.
                run(
                    "git", "-c", "user.name=GitHub Actions",
                    "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                    "stash", "push", "--include-untracked", "--message", "Generated during Workflow upgrade",
                    cwd=app_root,
                )
            run("git", "checkout", "--detach", sha, cwd=app_root)

    def drain_migration_jobs():
        # Frappe fixture imports queue Role Profile updates that hold document locks.
        run("bench", "worker", "--burst", "--queue", "short,default,long")

    apps = json.loads(run("bench", "--site", "ci.test", "execute", "frappe.get_installed_apps", capture=True))
    candidate = {
        app: run("git", "rev-parse", "HEAD", cwd=bench / "apps" / app, capture=True).strip()
        for app in BASELINES["previous"]
    }
    drain_migration_jobs()
    for label, baseline in BASELINES.items():
        site = f"workflow-upgrade-{label}.test"
        snapshot = evidence / f"upgrade-{label}.json"
        try:
            switch(baseline, fetch=True)
            run("bench", "new-site", site, "--db-host", "127.0.0.1", "--no-mariadb-socket",
                "--mariadb-root-password", "ci", "--admin-password", "ci-admin")
            run("bench", "--site", site, "set-config", "enable_parallel_workflow_approval", "1", "--parse")
            for app in apps:
                if app != "frappe":
                    run("bench", "--site", site, "install-app", app)
            drain_migration_jobs()
            run("bench", "--site", site, "migrate")
            drain_migration_jobs()
            run(bench / "env/bin/python", fixture, "seed", site, snapshot, cwd=bench / "sites")
            if label == "before-report-patch":
                assert "grant_timesheet_approver_report_permission" in json.loads(snapshot.read_text())["unapplied"]
            run("bench", "--site", site, "set-config", "enable_parallel_workflow_approval", "0", "--parse")
        finally:
            switch(candidate)
        for attempt in (1, 2):
            print(f"{site}: candidate migration {attempt}", flush=True)
            run("bench", "--site", site, "migrate")
            drain_migration_jobs()
            run(bench / "env/bin/python", fixture, "verify", site, snapshot, cwd=bench / "sites")


if __name__ == "__main__":
    main()
