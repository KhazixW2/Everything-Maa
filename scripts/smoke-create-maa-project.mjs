import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

// npm is the upstream primary distribution. Resolve latest once so that every
// operation in this smoke uses the same CLI, even if another release appears.
const npmCli = process.env.npm_execpath;
if (!npmCli) throw new Error("Run this smoke via npm run smoke:create-project");
const env = { ...process.env, CREATE_MAA_PROJECT_AUTO_UPDATE: "0" };
function runNpm(args, cwd) {
  const result = spawnSync(process.execPath, [npmCli, ...args], {
    cwd, env, encoding: "utf8", timeout: 120_000,
  });
  if (result.error) throw result.error;
  return result;
}
const versionResult = runNpm(["view", "create-maa-project@latest", "version", "--json"], process.cwd());
if (versionResult.status !== 0) throw new Error(`npm view failed: ${versionResult.stderr}`);
const version = JSON.parse(versionResult.stdout);
if (typeof version !== "string" || !/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?$/.test(version)) {
  throw new Error(`Unexpected create-maa-project version: ${JSON.stringify(version)}`);
}
const baseArgs = ["exec", "--yes", "--package", `create-maa-project@${version}`, "--", "create-maa-project"];
function runCli(args, cwd, allowedStatuses = [0]) {
  const result = runNpm([...baseArgs, ...args], cwd);
  if (!allowedStatuses.includes(result.status)) {
    throw new Error(`Command failed (${result.status}): ${result.stderr || result.stdout}`);
  }
  return result;
}
function runReport(args, cwd, command, allowedStatuses = [0]) {
  const result = runCli([...args, "--report"], cwd, allowedStatuses);
  let report;
  try {
    report = JSON.parse(result.stdout);
  } catch (error) {
    throw new Error(`Expected a JSON report, received: ${result.stdout || result.stderr}`, { cause: error });
  }
  if (report.schemaVersion !== 1 || report.tool !== "create-maa-project" ||
      report.command !== command || report.exitCode !== result.status ||
      report.ok !== (result.status === 0) || !Array.isArray(report.pending)) {
    throw new Error(`Unexpected ${command} report: ${JSON.stringify(report)}`);
  }
  return report;
}
function safeRemoveTemp(target) {
  const tempRoot = path.resolve(os.tmpdir());
  const relative = path.relative(tempRoot, path.resolve(target));
  if (!relative || relative.startsWith("..") || path.isAbsolute(relative)) {
    throw new Error(`Refusing unsafe temporary cleanup target: ${target}`);
  }
  fs.rmSync(target, { recursive: true, force: true });
}
const parent = fs.mkdtempSync(path.join(os.tmpdir(), "everything-maa-create-smoke-"));
const target = path.join(parent, "sample-project");
try {
  const runtime = runCli(["--cli-version"], parent).stdout.trim();
  if (runtime !== version) throw new Error(`Expected CLI ${version}, received ${runtime}`);
  const help = runCli(["--help"], parent).stdout;
  for (const flag of ["--doctor", "--report", "--sync", "--list-backups", "--show-backup"]) {
    if (!help.includes(flag)) throw new Error(`CLI help is missing ${flag}`);
  }
  const create = runReport([
    target, "--template", "pipeline", "--slug", "sample-project", "--controller", "Adb",
    "--license", "MIT", "--add", "dev-tools", "--add", "github", "--no-git",
    "--skip-download", "--no-interactive", "--yes",
  ], parent, "create");
  for (const relative of ["interface.json", "maa-project.json", "package.json"]) {
    if (!fs.existsSync(path.join(target, relative))) throw new Error(`Created project is missing ${relative}`);
  }
  if (create.git?.committed || fs.existsSync(path.join(target, ".git"))) {
    throw new Error("Create unexpectedly initialized Git with --no-git");
  }
  const doctor = runReport(["--doctor"], target, "doctor", [0, 1]);
  if (!Array.isArray(doctor.doctor?.checks) || !doctor.doctor.checks.length) {
    throw new Error(`Missing structured doctor checks: ${JSON.stringify(doctor)}`);
  }
  const sync = runReport(["--sync", "version", "--version", "0.2.0"], target, "sync");
  const projectInterface = JSON.parse(fs.readFileSync(path.join(target, "interface.json"), "utf8"));
  if (projectInterface.version !== "v0.2.0" || !sync.backupId) {
    throw new Error(`Sync did not update the interface version (${JSON.stringify(projectInterface.version)}) and create a backup: ${JSON.stringify(sync)}`);
  }
  const backups = runReport(["--list-backups"], target, "backup");
  if (backups.backup?.operation !== "list" || !backups.backup.backups.some((item) => item.id === sync.backupId)) {
    throw new Error(`Sync backup missing from list: ${JSON.stringify(backups)}`);
  }
  const inspection = runReport(["--show-backup", sync.backupId], target, "backup");
  if (inspection.backup?.operation !== "show" || inspection.backup.backup.id !== sync.backupId) {
    throw new Error(`Unexpected backup inspection: ${JSON.stringify(inspection)}`);
  }
  const interfaceBeforePreview = fs.readFileSync(path.join(target, "interface.json"), "utf8");
  const preview = runReport(["--restore", sync.backupId, "--dry-run"], target, "backup");
  if (preview.backup?.operation !== "restore-preview" ||
      fs.readFileSync(path.join(target, "interface.json"), "utf8") !== interfaceBeforePreview) {
    throw new Error("Restore dry-run did not preserve the project interface");
  }
  console.log(`create-maa-project CLI smoke passed: ${version}; ${create.written.length} files, ${create.pending.length} pending actions; ${doctor.doctor.checks.length} doctor checks; sync, backup inspection and restore preview passed. Downloads intentionally deferred.`);
} finally {
  safeRemoveTemp(parent);
}
