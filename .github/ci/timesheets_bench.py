"""Prepare and restore the exact dependency prefix for each Timesheets CI profile."""

import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys


APP = "dinext_timesheets"
HOME = Path("/home/frappe")
BENCH = HOME / "frappe-bench"
INPUTS = HOME / "ci-inputs"
RUNTIME = HOME / "timesheets-ci"
SNAPSHOT = RUNTIME / "prefix.sql.gz"
RECIPE = RUNTIME / "prefix.json"
PINS = ".github/ci/timesheets-pins.json"
IMAGE_REPOSITORY = "ghcr.io/dinext-pro/dinext-timesheets-ci-bench"
REQUIRED_INPUTS = (
    PINS, ".github/dinext-ci.json", ".github/ci/timesheets_bench.py",
    ".github/workflows/dinext-validation.yml", ".github/workflows/dinext-acceptance.yml", "pyproject.toml",
)
OPTIONAL_INPUTS = ("requirements.txt", "setup.py", "setup.cfg", "package.json", "yarn.lock")
PROFILES = ("unit", "workflow")


def recipe_key(source):
    inputs = REQUIRED_INPUTS + tuple(name for name in OPTIONAL_INPUTS if (source / name).is_file())
    entries = {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in inputs}
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def resolve(source, receipt):
    try:
        record = json.loads(receipt)
        images = {profile: record[profile] for profile in PROFILES}
        expected = re.escape(IMAGE_REPOSITORY) + r"@sha256:[a-f0-9]{64}"
        if record["key"] != recipe_key(source) or any(not re.fullmatch(expected, ref) for ref in images.values()):
            return {}
        for reference in images.values():
            if subprocess.run(["docker", "manifest", "inspect", reference], capture_output=True, timeout=20).returncode:
                return {}
    except (KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired):
        return {}
    return images


def verify_disposable():
    if os.environ.get("CI") != "true" or os.environ.get("DINEXT_DEPLOY_ENABLED") != "false":
        raise RuntimeError("Timesheets snapshots require disposable CI with deployment disabled")


def verify_inputs(source, profile):
    if profile not in PROFILES:
        raise ValueError(f"Unknown Timesheets CI profile: {profile}")
    config = json.loads((source / ".github/dinext-ci.json").read_text())
    if config["app"] != APP or config["mode"] != "frappe-app":
        raise ValueError("Only the Timesheets app is supported by this recipe")
    return config


def prepare(source, profile):
    config = verify_inputs(source, profile)
    pins = json.loads((source / PINS).read_text())
    RUNTIME.mkdir()
    shutil.copytree("/inputs/shared", RUNTIME / "shared")
    sys.path.insert(0, str(RUNTIME / "shared"))
    from bench_tests import Bench, dependency_order

    support = Path("/inputs/unit" if profile == "unit" else "/inputs/workflow-support")
    shutil.copyfile(support / "site_seed.py", RUNTIME / "site_seed.py")
    catalog = json.loads((support / "public-apps.json").read_text())
    catalog["dinext_common"]["ci_sha"] = config["dependency_revisions"]["dinext_common"]
    settings = None
    if profile == "workflow":
        workflow = RUNTIME / "workflow"
        shutil.copytree("/inputs/workflow", workflow)
        workflow_catalog = workflow / "public-apps.json"
        pin_catalog = json.loads(workflow_catalog.read_text())
        pin_catalog["dinext_goals"]["ci_sha"] = pins["goals_ref"]
        workflow_catalog.write_text(json.dumps(pin_catalog))
        runner = runpy.run_path(str(workflow / "workflow_acceptance.py"))
        for app, revision in (runner["DEPENDENCIES"] | {"dinext_common": pins["workflow_ref"]}).items():
            catalog[app]["ci_sha"] = revision
        catalog["dinext_common"]["test_dependencies"] = ["hrms", "doctype_permission", "frappe_comment_xt"]
        settings = {"developer_mode": 1, "workflow_email_test_site": 1, "workflow_scenarios_test_site": 1,
                    "workflow_style_test_site": 1, "host_name": "http://localhost:8000"}

    order = dependency_order(catalog, config)
    for dependency in set(order) | {"frappe"}:
        if dependency != APP and not re.fullmatch(r"[0-9a-f]{40}", catalog[dependency].get("ci_sha", "")):
            raise RuntimeError(f"The Timesheets {profile} dependency {dependency} is unpinned")

    bench = Bench(BENCH, INPUTS)
    bench.prepare_sources(source, APP, catalog, order, settings=settings)
    bench.new_site()
    bench.install(order[:order.index(APP)])
    bench.run("bench", "build", "--apps", ",".join(app for app in ("frappe", *order) if app != APP))
    if profile == "workflow":
        frappe = BENCH / "apps/frappe"
        bench.run("yarn", "add", "cypress@13.17.0", "@4tw/cypress-drag-drop@^2", "cypress-real-events",
                  "@testing-library/cypress@^10", "@testing-library/dom@8.17.1", "@cypress/code-coverage@^3",
                  "--no-lockfile", cwd=frappe)
        bench.run(frappe / "node_modules/.bin/cypress", "verify")
    bench.site("backup")
    backups = list((BENCH / "sites/ci.test/private/backups").glob("*-database.sql.gz"))
    if len(backups) != 1:
        raise RuntimeError("Expected one Timesheets prefix backup")
    backups[0].replace(SNAPSHOT)
    RECIPE.write_text(json.dumps({"key": recipe_key(source), "profile": profile, "order": order}) + "\n")
    shutil.rmtree(INPUTS)
    shutil.rmtree("/tmp/ci-package-downloads", ignore_errors=True)
    hrms = BENCH / "apps/hrms"
    for bundle in ("frontend", "roster"):
        modules = hrms / bundle / "node_modules"
        if (hrms / "hrms/public" / bundle / "index.html").is_file() and modules.is_dir():
            shutil.rmtree(modules)


def restore(source, profile):
    verify_disposable()
    verify_inputs(source, profile)
    recipe = json.loads(RECIPE.read_text())
    if recipe["key"] != recipe_key(source) or recipe["profile"] != profile:
        raise RuntimeError("The prepared Timesheets Bench does not match the current test inputs")
    sys.path.insert(0, str(RUNTIME / "shared"))
    from bench_tests import Bench
    from common_bench import candidate_sha

    head = candidate_sha(source)
    bench = Bench(BENCH, INPUTS)
    checkout = BENCH / "apps" / APP
    bench.run("git", "-c", f"safe.directory={source}", "fetch", "--no-tags", "--depth=1", source, "HEAD", cwd=checkout)
    bench.run("git", "checkout", "--detach", head, cwd=checkout)
    bench.site("restore", SNAPSHOT, "--db-root-password", "ci", "--force")
    bench.install(recipe["order"][recipe["order"].index(APP):])
    bench.finish_setup(app=APP)
    bench.run(BENCH / "env/bin/python", RUNTIME / "site_seed.py", "ci.test", cwd=BENCH / "sites")
    return bench


def unit(source, reports):
    bench = restore(source, "unit")
    from parallel_ci import junit_cases

    report = reports / f"{APP}-unit.xml"
    args = ["run-tests", "--app", APP, f"--junit-xml-output={report}"]
    if verify_inputs(source, "unit").get("skip_test_records"):
        args.append("--skip-test-records")
    bench.site(*args)
    _, cases = junit_cases(report, reject_skipped=False)
    print(f"App unit tests reported {len(cases)} cases")


def main():
    operation, source, *args = sys.argv[1:]
    source = Path(source).resolve()
    if operation == "key":
        print(recipe_key(source))
    elif operation == "pins":
        for name, value in json.loads((source / PINS).read_text()).items():
            print(f"{name}={value}")
    elif operation == "resolve":
        images = resolve(source, os.getenv("TIMESHEETS_CI_IMAGES", ""))
        for profile in PROFILES:
            print(f"{profile}={images.get(profile, '')}")
    elif operation == "prepare":
        verify_disposable()
        prepare(source, args[0])
    elif operation == "restore":
        restore(source, args[0])
    elif operation == "unit":
        unit(source, Path(args[0]))
    else:
        raise SystemExit("Unexpected Timesheets CI operation")


if __name__ == "__main__":
    main()
