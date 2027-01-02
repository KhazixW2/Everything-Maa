from __future__ import annotations

import json
import re
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _npm_publish_commands(workflow):
    """Enumerate publish occurrences in parsed step bodies, including block YAML."""
    return [
        (job_name, step.get("name"))
        for job_name, job in workflow["jobs"].items()
        for step in job.get("steps", [])
        for _ in re.finditer(r"\bnpm\s+publish\b", step.get("run", ""))
    ]


def test_release_metadata_and_packaged_validator_are_present():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    codex = json.loads(
        (ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    claude = json.loads(
        (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )

    assert package["version"] == codex["version"] == claude["version"]
    assert package["publishConfig"]["access"] == "public"
    assert "scripts/check-release.mjs" in package["files"]
    assert "CHANGELOG.md" in package["files"]
    assert "release:check" in package["scripts"]
    assert "distribution/" in package["files"]


def test_release_workflow_publishes_only_for_tags_with_oidc():
    source = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    # BaseLoader keeps GitHub's "on" key as a string (YAML 1.1 treats it as bool).
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    assert workflow["on"]["push"]["tags"] == ["v*"]
    assert "workflow_dispatch" in workflow["on"]
    assert workflow["permissions"] == {"contents": "read"}

    jobs = workflow["jobs"]
    verify = jobs["verify"]
    publish = jobs["publish"]
    release = jobs["github-release"]
    tag_push = "github.event_name == 'push' && github.ref_type == 'tag'"
    assert publish["if"] == release["if"] == tag_push
    assert publish["needs"] == "verify"
    assert release["needs"] == ["verify", "publish"]
    assert "permissions" not in verify
    assert publish["permissions"] == {"id-token": "write", "contents": "read"}
    assert release["permissions"] == {"contents": "write"}

    steps = {step.get("name"): step for step in verify["steps"] if "name" in step}
    assert "git merge-base --is-ancestor HEAD origin/main" in steps["Confirm exact release source"]["run"]
    assert steps["Check tag and release contract"]["if"] == "github.ref_type == 'tag'"
    assert "npm run release:check -- --tag" in steps["Check tag and release contract"]["run"]
    assert "npm pack --ignore-scripts" in steps["Build tarball once and record integrity"]["run"]
    rehearsal = steps["Rehearse npm publish without credentials"]
    assert rehearsal["env"]["FILENAME"] == "${{ steps.pack.outputs.filename }}"
    assert rehearsal["run"] == 'npm publish "./artifact/$FILENAME" --ignore-scripts --dry-run'
    smoke = steps["Smoke the actual release tarball with both MaaMCP versions"]
    upload = next(step for step in verify["steps"] if step.get("uses", "").startswith("actions/upload-artifact@"))
    assert 'npm run smoke:artifact -- "artifact/$FILENAME"' in smoke["run"]
    assert verify["steps"].index(rehearsal) < verify["steps"].index(upload)
    assert verify["steps"].index(smoke) < verify["steps"].index(upload)

    # Only the privileged, verified tag job may publish; the exact tarball
    # must be checked against the build hash and any already-published version.
    publish_steps = {step.get("name"): step for step in publish["steps"] if "name" in step}
    preflight = publish_steps["Verify exact bytes and check existing npm version"]
    npm_publish = publish_steps["Publish to npm with trusted publishing"]
    assert preflight["id"] == "preflight"
    assert "actual !== INTEGRITY" in preflight["run"]
    assert "data.dist?.integrity !== INTEGRITY" in preflight["run"]
    assert npm_publish["if"] == "steps.preflight.outputs.published != 'true'"
    assert npm_publish["env"]["FILENAME"] == "${{ needs.verify.outputs.filename }}"
    assert npm_publish["run"] == 'npm publish "./artifact/$FILENAME" --ignore-scripts'
    assert "data.dist?.integrity !== INTEGRITY" in publish_steps["Confirm npm published the tested bytes"]["run"]
    # The only other publish command is the credential-free dry run.
    assert _npm_publish_commands(workflow) == [
        ("verify", "Rehearse npm publish without credentials"),
        ("publish", "Publish to npm with trusted publishing"),
    ]
    ci = yaml.load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    contract = ci["jobs"]["release-contract"]
    assert "permissions" not in contract and ci["permissions"] == {"contents": "read"}
    ci_rehearsal = next(step for step in contract["steps"] if step.get("name") == "Rehearse npm publish without credentials")
    assert rehearsal["run"] in ci_rehearsal["run"]
    assert _npm_publish_commands(ci) == [("release-contract", "Rehearse npm publish without credentials")]
    assert "NPM_TOKEN" not in source
    assert "gh release create" in release["steps"][-1]["run"]
