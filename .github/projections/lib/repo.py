"""Helpers shared by this repository's custom projection extractors.

Every path is relative to the examined revision's root, never to this file.
"""

import json
import os
import re
import subprocess
import sys

from projections import request

WORKFLOW_DIR = ".github/workflows"
COMMENT_LINE = re.compile(r"^\s*(#|//)")
IN_PLACE = "in-place"


def tracked_files():
    """The examined revision's files.

    In place, the root is the user's checkout, so ask Git and leave ignored
    build output out. Other revisions are extracted in a workspace that holds
    only the revision's files, so list the directory.
    """
    root = request.root
    if request.repository.get("mode") == IN_PLACE:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root, check=True, capture_output=True, text=True,
        ).stdout
        return sorted(path for path in out.splitlines() if os.path.isfile(os.path.join(root, path)))
    files = []
    for directory, subdirectories, names in os.walk(root):
        if ".git" in subdirectories:
            subdirectories.remove(".git")
        files.extend(os.path.relpath(os.path.join(directory, name), root) for name in names)
    return sorted(files)


def read_text(path):
    with open(os.path.join(request.root, path), encoding="utf-8", errors="replace") as handle:
        return handle.read()


def load_yaml(path):
    """Parse YAML with mikefarah yq (YAML 1.2, so the `on:` key stays a string)."""
    try:
        out = subprocess.run(
            ["yq", "-o=json", ".", path], cwd=request.root, check=True, capture_output=True, text=True,
        ).stdout
    except FileNotFoundError:
        sys.exit("yq (https://github.com/mikefarah/yq) is required to read workflow YAML")
    return json.loads(out) if out.strip() else {}


def workflows(files):
    """Yield (path, parsed document) for each GitHub Actions workflow."""
    for path in files:
        if os.path.dirname(path) == WORKFLOW_DIR and path.endswith((".yml", ".yaml")):
            yield path, load_yaml(path) or {}


def triggers(document):
    """The workflow's `on:` value as a dict of trigger name to config."""
    on = document.get("on", {})
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return dict.fromkeys(on)
    return on or {}


def jobs(document):
    """Yield (job ID, job dict) for each job of a workflow."""
    for job_id, job in (document.get("jobs") or {}).items():
        yield job_id, job or {}


def job_entity(path, job_id, job):
    """The (ID, entity) of a workflow job, named the same in every projection."""
    return f"job:{path}#{job_id}", {
        "kind": "job", "label": f"{os.path.basename(path)}: {job.get('name') or job_id}",
        "evidence": evidence(path),
    }


def link(relationships, kind, source, target, **fields):
    """Append a `kind` relationship from `source` to `target`."""
    relationships.append({
        "id": f"{kind}:{source}->{target}", "kind": kind, "from": source, "to": target, **fields,
    })


def code_lines(text):
    """Lines of shell or script text with comment-only lines removed."""
    return [line for line in text.splitlines() if not COMMENT_LINE.match(line)]


def evidence(path):
    return [{"kind": "file", "source": path}]
