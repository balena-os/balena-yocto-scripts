"""Container images: the Docker Bake targets, the Dockerfile stages they build,
each stage's base image, the repository files copied into it, and the workflow
jobs that build the targets.
"""

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from projections import result  # noqa: E402
from repo import code_lines, evidence, job_entity, jobs, link, read_text, tracked_files, workflows  # noqa: E402

BAKE_FILE = "docker-bake.hcl"
BAKE_TARGET = re.compile(r'^target\s+"([^"]+)"\s*\{(.*?)^\}', re.MULTILINE | re.DOTALL)
BAKE_ATTRIBUTE = re.compile(r'^\s*(\w+)\s*=\s*"([^"]*)"', re.MULTILINE)
FROM = re.compile(r"^FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", re.IGNORECASE)
COPY = re.compile(r"^(?:COPY|ADD)\s+(.*)$", re.IGNORECASE)


def instructions(text):
    """Dockerfile instructions with line continuations joined and comments dropped."""
    joined = re.sub(r"\\\n", " ", text)
    return [line.strip() for line in code_lines(joined) if line.strip()]


def copy_sources(arguments):
    """Sources of a COPY/ADD from the build context; copies from a stage are skipped."""
    words = arguments.split()
    if any(word.startswith("--from=") for word in words):
        return []
    words = [word for word in words if not word.startswith("--")]
    return words[:-1]


files = tracked_files()
tracked = set(files)
entities = {}
relationships = []
stages_by_dockerfile = {}


def add_dockerfile(path, context):
    """Add a Dockerfile, its stages, base images and copied files; return stage IDs by name."""
    if path in stages_by_dockerfile:
        return stages_by_dockerfile[path]
    dockerfile_id = f"dockerfile:{path}"
    stages = stages_by_dockerfile[path] = {}
    entities[dockerfile_id] = {
        "kind": "dockerfile", "label": path, "data": {"missing": path not in tracked},
        "evidence": evidence(path),
    }
    if path not in tracked:
        return stages
    stage_id = None
    for line in instructions(read_text(path)):
        base = FROM.match(line)
        if base:
            reference, name = base.group(1), base.group(2)
            stage_name = name or f"stage-{len(stages)}"
            stage_id = f"stage:{path}#{stage_name}"
            stages[stage_name] = stage_id
            entities[stage_id] = {"kind": "stage", "label": stage_name, "evidence": evidence(path)}
            link(relationships, "defines", dockerfile_id, stage_id)
            if reference in stages:
                link(relationships, "from", stages[reference], stage_id)
                continue
            image, _, digest = reference.partition("@")
            image_id = f"base-image:{image}"
            entities[image_id] = {
                "kind": "base-image", "label": image, "data": {"digest": digest},
                "evidence": evidence(path),
            }
            link(relationships, "from", image_id, stage_id)
            continue
        copy = COPY.match(line)
        if copy and stage_id:
            for source in copy_sources(copy.group(1)):
                file_path = os.path.normpath(os.path.join(context, source))
                file_id = f"file:{file_path}"
                entities[file_id] = {
                    "kind": "file", "label": file_path, "data": {"missing": file_path not in tracked},
                    "evidence": evidence(path),
                }
                link(relationships, "copied-into", file_id, stage_id)
    return stages


if BAKE_FILE in tracked:
    for name, body in BAKE_TARGET.findall(read_text(BAKE_FILE)):
        attributes = dict(BAKE_ATTRIBUTE.findall(body))
        context = attributes.get("context", ".")
        dockerfile = os.path.normpath(os.path.join(context, attributes.get("dockerfile", "Dockerfile")))
        target_id = f"bake-target:{name}"
        entities[target_id] = {"kind": "bake-target", "label": name, "evidence": evidence(BAKE_FILE)}
        stages = add_dockerfile(dockerfile, context)
        stage = attributes.get("target")
        if stage in stages:
            link(relationships, "builds", target_id, stages[stage])
        else:
            link(relationships, "builds", target_id, f"dockerfile:{dockerfile}")

# Dockerfiles that no bake target names.
for path in files:
    if os.path.basename(path).startswith("Dockerfile"):
        add_dockerfile(path, os.path.dirname(path))

for path, document in workflows(files):
    for job_id, job in jobs(document):
        targets = str((job.get("with") or {}).get("bake_targets", "")).strip()
        if not targets:
            continue
        job_id_full, entities[job_id_full] = job_entity(path, job_id, job)
        for name in re.split(r"[\s,]+", targets):
            target_id = f"bake-target:{name}"
            entities.setdefault(target_id, {
                "kind": "bake-target", "label": name, "data": {"missing": True}, "evidence": evidence(path),
            })
            link(relationships, "bakes", job_id_full, target_id)

result(entities=entities, relationships=relationships)
