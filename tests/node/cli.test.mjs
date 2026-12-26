import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const CLI = path.join(REPO_ROOT, "packages", "cli", "bin", "everything-maa.js");

function run(args, cwd) {
  const result = spawnSync(process.execPath, [CLI, ...args], {
    cwd,
    encoding: "utf8",
  });
  assert.equal(result.status, 0, `stderr:\n${result.stderr}\nstdout:\n${result.stdout}`);
  return result.stdout;
}

function runFailure(args, cwd) {
  const result = spawnSync(process.execPath, [CLI, ...args], {
    cwd,
    encoding: "utf8",
  });
  assert.notEqual(result.status, 0, `command unexpectedly succeeded:\n${result.stdout}`);
  return `${result.stdout}${result.stderr}`;
}

function tempProject(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "everything-maa-test-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

test("maafw-cli smoke resolves latest once and pins all operations including cleanup", (t) => {
  const root = tempProject(t);
  const preloadPath = path.join(root, "mock-uvx.mjs");
  const callsPath = path.join(root, "calls.jsonl");
  fs.writeFileSync(preloadPath, `
    import childProcess from "node:child_process";
    import fs from "node:fs";
    import { syncBuiltinESMExports } from "node:module";
    let daemonChecks = 0;
    childProcess.spawnSync = (command, args) => {
      fs.appendFileSync(${JSON.stringify(callsPath)}, JSON.stringify({ command, args }) + "\\n");
      let output;
      if (args[0] === "--upgrade") output = "1.2.3\\n";
      else if (args.includes("--version")) output = "maafw-cli 1.2.3\\n";
      else if (args.includes("daemon")) {
        output = JSON.stringify({ status: args.includes("stop") || daemonChecks++ === 0 ? "stopped" : "running" });
      } else if (args.includes("resource")) output = JSON.stringify({ ocr_model: true, ocr_path: "/models" });
      else if (args.includes("pipeline")) output = JSON.stringify({ valid: true, nodes: ["Start"] });
      else throw new Error("Unexpected invocation: " + JSON.stringify(args));
      return { status: 0, stdout: output, stderr: "" };
    };
    syncBuiltinESMExports();
  `);
  const result = spawnSync(process.execPath, [
    "--import", pathToFileURL(preloadPath).href,
    path.join(REPO_ROOT, "scripts", "smoke-maafw-cli.mjs"),
  ], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
  const calls = fs.readFileSync(callsPath, "utf8").trim().split("\n").map(JSON.parse);
  assert.deepEqual(calls[0], {
    command: "uvx",
    args: ["--upgrade", "--from", "maafw-cli", "python", "-c",
      'from importlib.metadata import version; print(version("maafw-cli"))'],
  });
  for (const call of calls.slice(1)) {
    assert.equal(call.command, "uvx");
    assert.deepEqual(call.args.slice(0, 3), ["--from", "maafw-cli==1.2.3", "maafw-cli"]);
    assert.ok(!call.args.includes("--upgrade"));
  }
  assert.deepEqual(calls.at(-1).args.slice(3), ["--json", "daemon", "stop"]);
  assert.match(result.stdout, /smoke passed: maafw-cli 1\.2\.3/);
});

test("list reports all skills and MCP profiles", () => {
  const output = run(["list"], REPO_ROOT);
  assert.match(output, /maa-project-init/);
  assert.match(output, /maa-wiki/);
  assert.match(output, /skills-only/);
  assert.match(output, /authoring: maa-mcp\r?\n/);
  assert.match(output, /full: maa-mcp, playwright/);
});

test("dry-run does not create installation directories", (t) => {
  const root = tempProject(t);
  const output = run(
    ["install", "--target", "codex", "--profile", "full", "--dry-run"],
    root,
  );
  assert.match(output, /no files were changed/);
  assert.equal(fs.existsSync(path.join(root, ".agents")), false);
  assert.equal(fs.existsSync(path.join(root, ".codex")), false);
});

test("Claude project install is idempotent, preserves unrelated MCP, and uninstalls cleanly", (t) => {
  const root = tempProject(t);
  const mcpPath = path.join(root, ".mcp.json");
  fs.writeFileSync(
    mcpPath,
    JSON.stringify({ mcpServers: { existing: { command: "existing-server" } } }, null, 2),
  );

  run(["install", "--target", "claude", "--profile", "full"], root);
  run(["install", "--target", "claude", "--profile", "full"], root);

  const skillRoot = path.join(root, ".claude", "skills");
  const expectedSkillCount = fs
    .readdirSync(path.join(REPO_ROOT, "skills"), { withFileTypes: true })
    .filter((entry) => entry.isDirectory()).length;
  assert.equal(fs.readdirSync(skillRoot).length, expectedSkillCount);
  const installedMcp = JSON.parse(fs.readFileSync(mcpPath, "utf8"));
  assert.equal(installedMcp.mcpServers.existing.command, "existing-server");
  assert.deepEqual(installedMcp.mcpServers["maa-mcp"].args, [
    "--upgrade",
    "--from",
    "maa-mcp",
    "maa-mcp",
  ]);
  assert.equal(installedMcp.mcpServers["create-maa-project"], undefined);
  assert.equal(installedMcp.mcpServers.playwright.args.at(-1), "--isolated");

  run(["uninstall", "--target", "claude"], root);
  assert.equal(fs.existsSync(skillRoot), true);
  assert.equal(fs.readdirSync(skillRoot).length, 0);
  const remainingMcp = JSON.parse(fs.readFileSync(mcpPath, "utf8"));
  assert.deepEqual(remainingMcp.mcpServers, { existing: { command: "existing-server" } });
  assert.equal(fs.existsSync(path.join(root, ".claude", ".everything-maa.json")), false);
});

test("Codex project install uses a managed TOML block and preserves other config", (t) => {
  const root = tempProject(t);
  const configPath = path.join(root, ".codex", "config.toml");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  fs.writeFileSync(configPath, 'model = "gpt-5"\n', "utf8");

  run(["install", "--target", "codex", "--profile", "full"], root);
  const installed = fs.readFileSync(configPath, "utf8");
  assert.match(installed, /# BEGIN EVERYTHING-MAA MCP/);
  assert.match(installed, /\[mcp_servers\.maa-mcp\]/);
  assert.doesNotMatch(installed, /\[mcp_servers\.create-maa-project\]/);
  assert.doesNotMatch(installed, /CREATE_MAA_PROJECT_AUTO_UPDATE/);
  const playwrightSection = installed.replaceAll("\r\n", "\n").split("[mcp_servers.playwright]\n")[1]
    ?.split(/\n(?:\[|# END EVERYTHING-MAA MCP)/)[0];
  assert.ok(playwrightSection, "Playwright MCP section is present");
  assert.match(playwrightSection, /^command = "npx"$/m);
  const args = playwrightSection.match(/^args = (\[.*\])$/m);
  assert.ok(args, "Playwright MCP args are present");
  assert.deepEqual(JSON.parse(args[1]), ["--yes", "@playwright/mcp@latest", "--isolated"]);

  run(["uninstall", "--target", "codex"], root);
  assert.equal(fs.readFileSync(configPath, "utf8"), 'model = "gpt-5"\n');
  assert.equal(fs.existsSync(path.join(root, ".codex", ".everything-maa.json")), false);
});

test("legacy authoring profile is an alias for core without Playwright", (t) => {
  const root = tempProject(t);
  run(["install", "--target", "claude", "--profile", "authoring"], root);
  const document = JSON.parse(fs.readFileSync(path.join(root, ".mcp.json"), "utf8"));
  assert.deepEqual(Object.keys(document.mcpServers).sort(), ["maa-mcp"]);
});

test("uninstall preserves a locally modified skill and keeps recovery state", (t) => {
  const root = tempProject(t);
  run(["install", "--target", "claude", "--profile", "skills-only"], root);
  const modified = path.join(root, ".claude", "skills", "maa-project-init", "local-note.txt");
  fs.writeFileSync(modified, "keep me\n", "utf8");

  const output = run(["uninstall", "--target", "claude"], root);
  assert.match(output, /Preserved modified skill maa-project-init/);
  assert.equal(fs.existsSync(modified), true);
  assert.equal(fs.existsSync(path.join(root, ".claude", ".everything-maa.json")), true);
});

test("conflicts are detected before any installation files are written", (t) => {
  const root = tempProject(t);
  fs.writeFileSync(
    path.join(root, ".mcp.json"),
    JSON.stringify({ mcpServers: { "maa-mcp": { command: "custom" } } }),
  );

  const output = runFailure(["install", "--target", "claude"], root);
  assert.match(output, /MCP server maa-mcp already exists/);
  assert.equal(fs.existsSync(path.join(root, ".claude")), false);
});

const legacyCmp = {
  command: "uvx",
  args: ["--upgrade", "--from", "create-maa-project", "create-maa-project", "--mcp"],
};
function jsonFile(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}
function saveJson(file, data) {
  fs.writeFileSync(file, `${JSON.stringify(data, null, 2)}\n`);
}
function legacyClaude(t) {
  const root = tempProject(t);
  const mcpPath = path.join(root, ".mcp.json");
  saveJson(mcpPath, { mcpServers: { external: { command: "unrelated" } }, custom: true });
  run(["install", "--target", "claude", "--profile", "full"], root);
  const statePath = path.join(root, ".claude", ".everything-maa.json");
  const state = jsonFile(statePath);
  state.packageVersion = "0.2.0";
  state.mcp.servers["create-maa-project"] = legacyCmp;
  saveJson(statePath, state);
  const document = jsonFile(mcpPath);
  document.mcpServers["create-maa-project"] = legacyCmp;
  saveJson(mcpPath, document);
  return { root, mcpPath, statePath };
}
function legacyCodex(t) {
  const root = tempProject(t);
  const configPath = path.join(root, ".codex", "config.toml");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  const unrelated = 'model = "gpt-5"\n\n[mcp_servers.external]\ncommand = "unrelated"\n';
  fs.writeFileSync(configPath, unrelated);
  run(["install", "--target", "codex", "--profile", "full"], root);
  const statePath = path.join(root, ".codex", ".everything-maa.json");
  const state = jsonFile(statePath);
  state.packageVersion = "0.2.0";
  const oldBlock = state.mcp.block.replace("# END EVERYTHING-MAA MCP", [
    "", "[mcp_servers.create-maa-project]", 'command = "uvx"',
    `args = ${JSON.stringify(legacyCmp.args)}`, "# END EVERYTHING-MAA MCP",
  ].join("\n"));
  fs.writeFileSync(configPath, fs.readFileSync(configPath, "utf8").replace(state.mcp.block, oldBlock));
  state.mcp.block = oldBlock;
  state.mcp.servers["create-maa-project"] = legacyCmp;
  saveJson(statePath, state);
  return { root, configPath, statePath, unrelated };
}
test("Claude upgrade removes recorded legacy CMP and keeps unrelated MCP/config; dry run is non-mutating", (t) => {
  const { root, mcpPath, statePath } = legacyClaude(t);
  const oldConfig = fs.readFileSync(mcpPath, "utf8");
  const oldState = fs.readFileSync(statePath, "utf8");
  run(["install", "--target", "claude", "--profile", "full", "--dry-run"], root);
  assert.equal(fs.readFileSync(mcpPath, "utf8"), oldConfig);
  assert.equal(fs.readFileSync(statePath, "utf8"), oldState);
  run(["install", "--target", "claude", "--profile", "full"], root);
  const document = jsonFile(mcpPath);
  assert.deepEqual(Object.keys(document.mcpServers).sort(), ["external", "maa-mcp", "playwright"]);
  assert.deepEqual(document.mcpServers.external, { command: "unrelated" });
  assert.equal(document.custom, true);
  assert.equal(jsonFile(statePath).mcp.servers["create-maa-project"], undefined);
  run(["uninstall", "--target", "claude"], root);
  assert.deepEqual(jsonFile(mcpPath), { mcpServers: { external: { command: "unrelated" } }, custom: true });
});
test("Codex upgrade removes recorded legacy CMP, preserves unrelated TOML and uninstalls cleanly", (t) => {
  const { root, configPath, statePath, unrelated } = legacyCodex(t);
  run(["install", "--target", "codex", "--profile", "full"], root);
  const document = fs.readFileSync(configPath, "utf8");
  assert.doesNotMatch(document, /\[mcp_servers\.create-maa-project\]/);
  assert.match(document, /\[mcp_servers\.maa-mcp\]/);
  assert.match(document, /\[mcp_servers\.playwright\]/);
  assert.ok(document.startsWith(unrelated));
  assert.equal(jsonFile(statePath).mcp.servers["create-maa-project"], undefined);
  run(["uninstall", "--target", "codex"], root);
  assert.equal(fs.readFileSync(configPath, "utf8"), unrelated);
});
test("upgrade refuses modified legacy CMP in either installer state without writing config or state", (t) => {
  const claude = legacyClaude(t);
  const document = jsonFile(claude.mcpPath);
  document.mcpServers["create-maa-project"] = { command: "user-owned-legacy-mcp" };
  saveJson(claude.mcpPath, document);
  const oldClaudeState = fs.readFileSync(claude.statePath, "utf8");
  assert.match(runFailure(["install", "--target", "claude", "--profile", "full"], claude.root), /modified MCP server create-maa-project/);
  assert.deepEqual(jsonFile(claude.mcpPath), document);
  assert.equal(fs.readFileSync(claude.statePath, "utf8"), oldClaudeState);
  const codex = legacyCodex(t);
  const modified = fs.readFileSync(codex.configPath, "utf8").replace('[mcp_servers.create-maa-project]\ncommand = "uvx"', '[mcp_servers.create-maa-project]\ncommand = "user-owned-legacy-mcp"');
  fs.writeFileSync(codex.configPath, modified);
  const oldCodexState = fs.readFileSync(codex.statePath, "utf8");
  assert.match(runFailure(["install", "--target", "codex", "--profile", "full"], codex.root), /was modified/);
  assert.equal(fs.readFileSync(codex.configPath, "utf8"), modified);
  assert.equal(fs.readFileSync(codex.statePath, "utf8"), oldCodexState);
});
test("unmanaged legacy CMP entries remain untouched through fresh install and uninstall", (t) => {
  const claude = tempProject(t);
  const mcpPath = path.join(claude, ".mcp.json");
  const custom = { mcpServers: { "create-maa-project": { command: "custom-legacy" } } };
  saveJson(mcpPath, custom);
  run(["install", "--target", "claude", "--profile", "full"], claude);
  run(["uninstall", "--target", "claude"], claude);
  assert.deepEqual(jsonFile(mcpPath), custom);
  const codex = tempProject(t);
  const configPath = path.join(codex, ".codex", "config.toml");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  const legacy = '[mcp_servers.create-maa-project]\ncommand = "custom-legacy"\n';
  fs.writeFileSync(configPath, legacy);
  run(["install", "--target", "codex", "--profile", "authoring"], codex);
  run(["uninstall", "--target", "codex"], codex);
  assert.equal(fs.readFileSync(configPath, "utf8"), legacy);
});
test("Codex refuses an untracked marked MCP block before changing any files", (t) => {
  const root = tempProject(t);
  const configPath = path.join(root, ".codex", "config.toml");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  const existing = '# BEGIN EVERYTHING-MAA MCP\n[mcp_servers.create-maa-project]\ncommand = "user-legacy"\n# END EVERYTHING-MAA MCP\n';
  fs.writeFileSync(configPath, existing);
  assert.match(runFailure(["install", "--target", "codex", "--profile", "full"], root), /untracked/);
  assert.equal(fs.readFileSync(configPath, "utf8"), existing);
  assert.equal(fs.existsSync(path.join(root, ".agents")), false);
});

test("Codex resumes a first install interrupted after config write and before state write", (t) => {
  const root = tempProject(t);
  const configPath = path.join(root, ".codex", "config.toml");
  const statePath = path.join(root, ".codex", ".everything-maa.json");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  const unrelated = 'model = "gpt-5"\n';
  fs.writeFileSync(configPath, unrelated);
  run(["install", "--target", "codex", "--profile", "full"], root);
  const installed = fs.readFileSync(configPath, "utf8");
  fs.rmSync(statePath);
  // Recovery requires the exact requested profile, not simply the marker.
  assert.match(runFailure(["install", "--target", "codex", "--profile", "core"], root), /untracked/);
  assert.equal(fs.readFileSync(configPath, "utf8"), installed);
  assert.equal(fs.existsSync(statePath), false);
  run(["install", "--target", "codex", "--profile", "full", "--dry-run"], root);
  assert.equal(fs.existsSync(statePath), false);
  run(["install", "--target", "codex", "--profile", "full"], root);
  assert.equal(fs.readFileSync(configPath, "utf8"), installed);
  assert.equal(jsonFile(statePath).profile, "full");
  run(["uninstall", "--target", "codex"], root);
  assert.equal(fs.readFileSync(configPath, "utf8"), unrelated);
});
test("Codex resumes a legacy CMP upgrade interrupted after skills and config writes", (t) => {
  const { root, configPath, statePath, unrelated } = legacyCodex(t);
  const staleState = jsonFile(statePath);
  staleState.skills["maa-project-create"].hash = "pre-upgrade-hash";
  run(["install", "--target", "codex", "--profile", "full"], root);
  const upgraded = fs.readFileSync(configPath, "utf8");
  const newState = jsonFile(statePath);
  saveJson(statePath, staleState); // Simulate old state left by interrupted write.
  run(["install", "--target", "codex", "--profile", "full"], root);
  assert.equal(fs.readFileSync(configPath, "utf8"), upgraded);
  assert.deepEqual(jsonFile(statePath), newState);
  assert.equal(newState.mcp.servers["create-maa-project"], undefined);
  run(["uninstall", "--target", "codex"], root);
  assert.equal(fs.readFileSync(configPath, "utf8"), unrelated);
});
test("Codex exact-config recovery still refuses modified skill content before rewriting state", (t) => {
  const root = tempProject(t);
  run(["install", "--target", "codex", "--profile", "full"], root);
  const configPath = path.join(root, ".codex", "config.toml");
  const statePath = path.join(root, ".codex", ".everything-maa.json");
  const config = fs.readFileSync(configPath, "utf8");
  fs.rmSync(statePath);
  const note = path.join(root, ".agents", "skills", "maa-project-create", "local-note.txt");
  fs.writeFileSync(note, "modified by user\n");
  assert.match(runFailure(["install", "--target", "codex", "--profile", "full"], root), /modified skill/);
  assert.equal(fs.readFileSync(note, "utf8"), "modified by user\n");
  assert.equal(fs.readFileSync(configPath, "utf8"), config);
  assert.equal(fs.existsSync(statePath), false);
});
test("doctor reports optional CMP Node version prerequisites without failing the installer baseline", (t) => {
  const root = tempProject(t);
  const preload = path.join(root, "doctor-runtime.mjs");
  fs.writeFileSync(preload, `
    import childProcess from "node:child_process";
    import { syncBuiltinESMExports } from "node:module";
    Object.defineProperty(process.versions, "node", { value: process.env.TEST_NODE_VERSION });
    childProcess.spawnSync = (command) => ({ status: 0, stdout: command === process.execPath ? "v" + process.versions.node : "test-tool 1.0.0", stderr: "" });
    syncBuiltinESMExports();
  `);
  for (const [version, ready] of [["18.20.0", false], ["22.12.0", false], ["22.13.0", true], ["24.0.0", true]]) {
    const result = spawnSync(process.execPath, ["--import", pathToFileURL(preload).href, CLI, "doctor"], {
      cwd: root, encoding: "utf8", env: { ...process.env, TEST_NODE_VERSION: version },
    });
    assert.equal(result.status, 0, result.stderr || result.stdout);
    const cmpLine = result.stdout.split(/\r?\n/).find((line) => line.includes("[optional cli] create-maa-project:"));
    assert.ok(cmpLine, result.stdout);
    if (ready) assert.match(cmpLine, /local CLI prerequisites met/);
    else {
      assert.match(cmpLine, /not ready: requires Node\.js >=22\.13/);
      assert.ok(cmpLine.includes(`found ${version}`));
    }
  }
});
