# Contributing

Contributions must remain directly useful to MaaFramework development or operation.

1. Put reusable workflows under `skills/maa-*` and project-specific workflows under `recipes/`.
2. Keep each skill's `SKILL.md` concise; move detailed tables to `references/` and deterministic tooling to `scripts/`.
3. Do not add personal absolute paths, secrets, copyrighted game assets, MaaMCP source, or MaaFramework binaries.
4. Add or update tests and evals for behavioral changes.
5. Run `python -m pytest`, `python scripts/validate_skills.py`, `npm test`, `npm run release:check`, and `npm pack --dry-run` before submitting a change. Integration changes must also pass the relevant `npm run smoke:create-project` or `npm run smoke:maafw-cli` upstream contract test.

## Release artifact smoke test

CI runs the packaged installer against an isolated project for both Claude and Codex (including upgrade from the published 0.2.1), then runs the installed generator with MaaMCP 1.3.1 and 1.4.0. OCR uses a synthetic landscape frame, pinned real OCR model and native MaaFramework, not a physical device. Actual project files and negative cases are checked.

To reproduce (requires `uv`, Python 3.12 and Node.js):

```bash
npm pack --ignore-scripts
curl --fail --location --retry 3 https://download.maafw.xyz/MaaCommonAssets/OCR/ppocr_v5/ppocr_v5-zh_cn.zip -o /tmp/maamcp-ocr.zip
npm run smoke:artifact -- everything-maa-0.2.2.tgz /tmp/maamcp-ocr.zip
```

Use the tarball filename for the version you are testing and a suitable temporary path on Windows. The smoke checks the archive SHA-256. A manual Release workflow only validates; pushing a matching version tag from main runs validation and publishes the exact tested tarball to npm, then creates the GitHub Release. A registry version with a different integrity is rejected rather than replaced.

By contributing, you agree that your contribution is licensed under the repository's MIT License.
