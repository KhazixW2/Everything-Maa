# CLI and report contract

Use the latest external runtime and read its current integrated Skill or README first as described in [upstream-skill-discovery.md](upstream-skill-discovery.md). Do not compose a project-changing command until that handoff and the current `--help` output have been read.

## Base command

Use the upstream primary npm distribution (Node.js 22.13+). Version 4 has no MCP mode; invoke CLI directly rather than the legacy MCP.

```bash
npx --yes --package create-maa-project@latest -- create-maa-project
```

Verify the resolved CLI before use:

```bash
npx --yes --package create-maa-project@latest -- create-maa-project --cli-version
npx --yes --package create-maa-project@latest -- create-maa-project --help
```

The upstream Skill or README and `--help` define the command contract. Use `--report` for non-interactive agent use unless the operation is only version or help discovery. Add `--yes --no-interactive` and explicit choices only to create; maintenance uses one mode per invocation and `--report`. Preserve `CREATE_MAA_PROJECT_AUTO_UPDATE=0` if set for an offline or reproducible run.

## Create and maintenance routing

Use the smallest operation named by the current upstream contract. Set the process working directory to the target project for maintenance commands. Do not chain partial create operations, invent an update-all operation, or substitute remembered 3.x examples for the current help surface.

Before restore, list backups, inspect the selected backup, run a dry-run preview when available, and obtain explicit confirmation when restoration can replace current work.

## Report fields

When the current contract provides a JSON report, read the structured document rather than human-readable stderr. Preserve command results, pending actions, doctor checks, backup identifiers, Git decisions, log paths, and structured errors verbatim enough for the user to audit the operation.

Do not parse human-readable stderr as the primary result when a JSON report exists.
