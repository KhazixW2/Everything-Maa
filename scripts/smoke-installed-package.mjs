#!/usr/bin/env node
// Validate the actual packed npm artifact, not a source checkout.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
assert.equal(args.length, 2, "Usage: npm run smoke:artifact -- <package.tgz> <ocr-model.zip>");
const tarball = fs.realpathSync(args[0]);
const archive = fs.realpathSync(args[1]);
const version = JSON.parse(fs.readFileSync(path.join(ROOT, "package.json"), "utf8")).version;
const original = createHash("sha512").update(fs.readFileSync(tarball)).digest("base64");
const temp = fs.mkdtempSync(path.join(os.tmpdir(), "everything-maa-install-smoke-"));
assert(!temp.startsWith(ROOT + path.sep), "test workspace must be outside checkout");
const npmCli = process.env.npm_execpath;
assert(npmCli, "Run this with npm run smoke:artifact so npm_execpath is defined");
const python = process.env.SMOKE_PYTHON || "python";

function run(command, argv, cwd, env = process.env) {
  const r = spawnSync(command, argv, { cwd, env, encoding: "utf8", timeout: 600_000, maxBuffer: 10 * 1024 * 1024 });
  if (r.error || r.status !== 0) {
    throw new Error(`Command failed (${r.status}): ${command} ${argv.join(" ")}\n${r.error ?? ""}\n${r.stdout}\n${r.stderr}`);
  }
  return r.stdout;
}
function npm(argv, cwd, env) {
  return run(process.execPath, [npmCli, ...argv], cwd, env);
}
function homeEnv(home) {
  fs.mkdirSync(home, { recursive: true });
  const env = { ...process.env, HOME: home, USERPROFILE: home, APPDATA: path.join(home, "appdata"),
    LOCALAPPDATA: path.join(home, "localappdata"), XDG_DATA_HOME: path.join(home, "data"),
    XDG_CONFIG_HOME: path.join(home, "config"), XDG_CACHE_HOME: path.join(home, "cache"),
    WIN_PD_OVERRIDE_LOCAL_APPDATA: path.join(home, "localappdata"),
    WIN_PD_OVERRIDE_APPDATA: path.join(home, "appdata"),
    npm_config_cache: path.join(temp, "npm-cache"), PYTHONUTF8: "1", PYTHONNOUSERSITE: "1",
  };
  // Avoid inheriting a developer's source checkout/interpreter/project paths.
  for (const key of ["PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "MAAHUB_ROOT", "PROJECT_ROOT",
    "SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT", "CODEX_HOME", "CLAUDE_CONFIG_DIR"]) delete env[key];
  for (const key of ["APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"]) {
    fs.mkdirSync(env[key], { recursive: true });
  }
  return env;
}
function installPackage(prefix, spec, env) {
  fs.mkdirSync(prefix, { recursive: true });
  npm(["install", "--prefix", prefix, "--no-save", "--no-package-lock", "--ignore-scripts",
    "--no-audit", "--no-fund", spec], temp, env);
  const pkg = path.join(prefix, "node_modules", "everything-maa");
  assert(fs.existsSync(path.join(pkg, "packages", "cli", "bin", "everything-maa.js")));
  return pkg;
}
function installer(pkg, argv, project, env) {
  // Execute the actual package's CLI from the installed location.
  return run(process.execPath, [path.join(pkg, "packages", "cli", "bin", "everything-maa.js"), ...argv],
    project, env);
}
function makeProject(target, label, pkg, old, env) {
  const project = path.join(temp, label);
  fs.mkdirSync(project);
  const cliArgs = ["install", "--target", target, "--profile", "core"];
  if (target === "claude") {
    fs.writeFileSync(path.join(project, ".mcp.json"), JSON.stringify({ mcpServers: { sentinel: { command: "sentinel" } } }));
  } else {
    fs.mkdirSync(path.join(project, ".codex"));
    fs.writeFileSync(path.join(project, ".codex", "config.toml"), 'model = "sentinel"\n');
  }
  // Test real upgrade from published 0.2.1 as well as idempotent re-install.
  installer(old, cliArgs, project, env);
  installer(pkg, cliArgs, project, env);
  installer(pkg, cliArgs, project, env);
  const skillDir = path.join(project, target === "claude" ? ".claude" : ".agents",
    "skills", "maa-pipeline-generate");
  const script = path.join(skillDir, "scripts", "generate_node.py");
  const packaged = path.join(pkg, "skills", "maa-pipeline-generate", "scripts", "generate_node.py");
  assert.deepEqual(fs.readFileSync(script), fs.readFileSync(packaged), "installed skill is not the new packaged script");
  if (target === "claude") {
    const mcp = JSON.parse(fs.readFileSync(path.join(project, ".mcp.json"), "utf8"));
    assert.equal(mcp.mcpServers.sentinel.command, "sentinel");
    assert(mcp.mcpServers["maa-mcp"]);
  } else {
    const config = fs.readFileSync(path.join(project, ".codex", "config.toml"), "utf8");
    assert(config.includes('model = "sentinel"'));
    assert(config.includes("[mcp_servers.maa-mcp]"));
  }
  return { project, script };
}
try {
  const baseEnv = homeEnv(path.join(temp, "installer-home"));
  const pkg = installPackage(path.join(temp, "new-npm"), tarball, baseEnv);
  assert.equal(JSON.parse(fs.readFileSync(path.join(pkg, "package.json"), "utf8")).version, version);
  const old = installPackage(path.join(temp, "old-npm"), "everything-maa@0.2.1", baseEnv);
  assert.equal(JSON.parse(fs.readFileSync(path.join(old, "package.json"), "utf8")).version, "0.2.1");

  for (const provider of ["1.3.1", "1.4.0"]) {
    const home = path.join(temp, `home-${provider}`);
    const env = homeEnv(home);
    const venv = path.join(temp, `venv-${provider}`);
    run(python, ["-m", "venv", venv], temp, env);
    const installedPython = path.join(venv, process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    // Pin the provider and framework used by this acceptance test; runtime
    // tools still retain the existing latest/explicit-version policy.
    run("uv", ["pip", "install", "--python", installedPython, `maa-mcp==${provider}`, "maafw==6.0.0"], temp, env);
    for (const target of ["codex", "claude"]) {
      const { project, script } = makeProject(target, `${target}-${provider}`, pkg, old, env);
      const result = run(installedPython, [path.join(ROOT, "scripts", "smoke-installed-pipeline.py"),
        "--script", script, "--provider", provider, "--ocr-archive", archive, "--home", home], project, env);
      assert(result.includes("PASS installed generator"), result);
      console.log(`${target} upgraded; ${result.trim().split("\n").at(-1)}`);
    }
  }
  assert.equal(createHash("sha512").update(fs.readFileSync(tarball)).digest("base64"), original);
  console.log(`PASS exact npm artifact everything-maa@${version}, 2 providers × 2 installed workflows; sha512-${original}`);
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
