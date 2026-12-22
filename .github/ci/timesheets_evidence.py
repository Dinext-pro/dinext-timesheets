"""Publish complete Timesheets Workflow acceptance evidence for the tested revision."""

import json
import os
from pathlib import Path
import shutil
import sys

from parallel_ci import verify_groups


SUITES = {"browser": 5, "server": 2}


def assemble(groups, output, revision):
    verify_groups(groups, SUITES, revision)
    output.mkdir(parents=True, exist_ok=True)
    revisions = None
    installed = None
    for suite, count in SUITES.items():
        for group in range(count):
            prefix = f"common-ci-{suite}-{group}-attempt-"
            attempt = max((path for path in groups.glob(prefix + "*") if path.name.removeprefix(prefix).isdigit()),
                          key=lambda path: int(path.name.removeprefix(prefix)))
            current = json.loads((attempt / "revisions.json").read_text())
            actual = json.loads((attempt / "installed-revisions.json").read_text())
            if (current.get("dinext_timesheets") != revision or actual.get("dinext_timesheets") != revision
                    or any(current.get(app) != sha for app, sha in actual.items())
                    or (revisions is not None and (revisions, installed) != (current, actual))):
                raise ValueError(f"Dependency revisions differ in {attempt.name}")
            revisions = current
            installed = actual
            for report in attempt.glob("*.xml"):
                with (output / report.name).open("xb") as destination, report.open("rb") as source:
                    shutil.copyfileobj(source, destination)
    (output / "revisions.json").write_text(json.dumps(revisions, indent=2) + "\n")
    (output / "installed-revisions.json").write_text(json.dumps(installed, indent=2) + "\n")


if __name__ == "__main__":
    groups, output = map(Path, sys.argv[1:])
    assemble(groups, output, os.environ["GITHUB_SHA"])
