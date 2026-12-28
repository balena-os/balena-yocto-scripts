"""Script wiring: which workflow jobs, composite actions and scripts source or
run the build and automation scripts.

A reference is found by name in code lines (comment lines are skipped), so
every edge is marked inferred.
"""

import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from projections import request, result  # noqa: E402
from repo import (  # noqa: E402
    code_lines, evidence, job_entity, jobs, link, load_yaml, read_text, tracked_files, workflows,
)

SCRIPT_DIRS = ("build/", "automation/")
SCRIPT_EXTENSIONS = (".sh", ".inc", ".py", ".js")
SOURCE = re.compile(r"^\s*(?:source|\.)\s+(\S+)")
LOCAL_ACTION = re.compile(r"^\./(\.github/actions/[^@]+?)/?$")
INFERRED = {"confidence": "inferred"}


def is_script(path):
    if not path.startswith(SCRIPT_DIRS):
        return False
    if path.endswith(SCRIPT_EXTENSIONS):
        return True
    if "." in os.path.basename(path):
        return False
    with open(os.path.join(request.root, path), "rb") as handle:
        return handle.read(2) == b"#!"


def references(text, by_name, self_path=None):
    """(kind, script path) pairs that the code lines of `text` source or run."""
    found = {}
    for line in code_lines(text):
        sourced = SOURCE.match(line)
        if sourced:
            name = os.path.basename(sourced.group(1).strip("\"'"))
            if name in by_name:
                found[by_name[name]] = "sources"
            continue
        for name, path in by_name.items():
            if path != self_path and re.search(rf"/{re.escape(name)}(?![\w.-])", line):
                found.setdefault(path, "runs")
    return sorted((kind, path) for path, kind in found.items())


def steps_text(steps):
    return "\n".join(str(step.get("run", "")) for step in steps or [] if isinstance(step, dict))


files = tracked_files()
scripts = [path for path in files if is_script(path)]
names = Counter(os.path.basename(path) for path in scripts)
# A basename that two scripts share can't be resolved by name, so it is left out.
by_name = {os.path.basename(path): path for path in scripts if names[os.path.basename(path)] == 1}

entities = {
    f"script:{path}": {"kind": "script", "label": path, "evidence": evidence(path)}
    for path in scripts
}
relationships = []

for path in scripts:
    for kind, target in references(read_text(path), by_name, self_path=path):
        link(relationships, kind, f"script:{path}", f"script:{target}", **INFERRED)

for path in files:
    if path.startswith(".github/actions/") and os.path.basename(path) in ("action.yml", "action.yaml"):
        action_id = f"action:{os.path.dirname(path)}"
        entities[action_id] = {"kind": "action", "label": os.path.dirname(path), "evidence": evidence(path)}
        steps = (load_yaml(path).get("runs") or {}).get("steps")
        for kind, target in references(steps_text(steps), by_name):
            link(relationships, kind, action_id, f"script:{target}", **INFERRED)

for path, document in workflows(files):
    for job_id, job in jobs(document):
        targets = references(steps_text(job.get("steps")), by_name)
        actions = {
            f"action:{match.group(1)}"
            for step in job.get("steps") or [] if isinstance(step, dict)
            for match in [LOCAL_ACTION.match(str(step.get("uses", "")))] if match
        }
        if not targets and not actions:
            continue
        job_id_full, entities[job_id_full] = job_entity(path, job_id, job)
        for kind, target in targets:
            link(relationships, kind, job_id_full, f"script:{target}", **INFERRED)
        for action_id in sorted(actions & entities.keys()):
            link(relationships, "uses", job_id_full, action_id)

result(entities=entities, relationships=relationships)
