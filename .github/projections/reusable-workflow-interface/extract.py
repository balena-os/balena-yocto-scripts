"""Reusable workflow interface: the inputs, secrets and outputs that each
`workflow_call` workflow declares, the jobs that read them, and the in-repo
callers that pass them.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from projections import result  # noqa: E402
from repo import evidence, job_entity, jobs, link, tracked_files, triggers, workflows  # noqa: E402

LOCAL_CALL = re.compile(r"^\./(\.github/workflows/[^@]+)$")
INPUT_FIELDS = ("type", "required", "default")


def reads(text, context, name):
    """Whether an expression in `text` reads `context.name` or `context['name']`."""
    pattern = rf"\b{context}(\.{re.escape(name)}(?![\w-])|\[\s*['\"]{re.escape(name)}['\"]\s*\])"
    return re.search(pattern, text) is not None


entities = {}
relationships = []
documents = dict(workflows(tracked_files()))

# Declarations and the jobs that read them.
for path, document in documents.items():
    call = triggers(document).get("workflow_call")
    if call is None:
        continue
    call = call or {}
    workflow_id = f"workflow:{path}"
    entities[workflow_id] = {"kind": "workflow", "label": os.path.basename(path), "evidence": evidence(path)}
    declared = {
        "input": call.get("inputs") or {},
        "secret": call.get("secrets") or {},
        "output": call.get("outputs") or {},
    }
    for kind, items in declared.items():
        for name, spec in items.items():
            spec = spec or {}
            data = ({"value": spec.get("value")} if kind == "output"
                    else {field: spec[field] for field in INPUT_FIELDS if field in spec})
            item_id = f"{kind}:{path}#{name}"
            entities[item_id] = {"kind": kind, "label": name, "data": data, "evidence": evidence(path)}
            link(relationships, "declares", workflow_id, item_id)

    for job_id, job in jobs(document):
        job_id_full, entities[job_id_full] = job_entity(path, job_id, job)
        text = json.dumps(job)
        for kind, context in (("input", "inputs"), ("secret", "secrets")):
            for name in declared[kind]:
                if reads(text, context, name):
                    link(relationships, "reads", f"{kind}:{path}#{name}", job_id_full)

# Callers inside this repository.
for caller_path, document in documents.items():
    for job_id, job in jobs(document):
        match = LOCAL_CALL.match(str(job.get("uses", "")))
        callee_id = f"workflow:{match.group(1)}" if match else None
        if callee_id not in entities:
            continue
        callee = match.group(1)
        caller = f"caller:{caller_path}#{job_id}"
        entities[caller] = {
            "kind": "caller", "label": f"{os.path.basename(caller_path)}: {job_id}",
            "evidence": evidence(caller_path),
        }
        link(relationships, "calls", caller, callee_id)
        for name in job.get("with") or {}:
            target = f"input:{callee}#{name}"
            # An input the callee does not declare: show it, so the break is visible.
            entities.setdefault(target, {
                "kind": "input", "label": name, "data": {"undeclared": True},
                "evidence": evidence(caller_path),
            })
            link(relationships, "passes", caller, target)
        secrets = job.get("secrets")
        if secrets == "inherit":
            link(relationships, "inherits-secrets", caller, callee_id)
        for name in secrets if isinstance(secrets, dict) else {}:
            target = f"secret:{callee}#{name}"
            if target in entities:
                link(relationships, "passes", caller, target)

result(entities=entities, relationships=relationships)
