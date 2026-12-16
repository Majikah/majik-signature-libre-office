# Contributing

Thank you for helping improve Majik Signature for LibreOffice.

This repository is an integration project. Cryptographic behavior must come from the existing Majik Signature and Majik Key SDKs; do not implement or modify cryptographic primitives in the Python/UNO layer.

## Before opening a pull request

1. Read [MASTERPLAN.md](./MASTERPLAN.md) and [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md).
2. Check [CHECKLIST.md](./CHECKLIST.md) and related issues to avoid duplicate work.
3. Keep changes scoped to one independently reviewable outcome.
4. Add or update tests and user/developer documentation with behavior changes.
5. Include security considerations whenever a change handles files, keys, signatures, subprocesses, or trust decisions.

## Branch and commit conventions

Use descriptive branches, for example:

- `feat/writer-detached-signing`
- `feat/rust-bridge-protocol`
- `fix/sidecar-overwrite-check`
- `docs/official-catalog-submission`
- `chore/release-packaging`

Use clear conventional commit messages where practical:

- `feat:` user-facing capability
- `fix:` defect correction
- `test:` tests or fixtures
- `docs:` documentation
- `chore:` maintenance and tooling
- `security:` security-hardening changes

## Security and test data

- Never commit private Majik Key backups, recovery phrases, passphrases, or real customer documents.
- Use synthetic keys and generated documents for tests.
- Do not include secrets in command-line arguments, environment variables, fixtures, logs, CI output, or crash reports.
- Keep subprocess invocation shell-free and validate all filesystem paths.
- Treat signature envelopes and all document metadata as untrusted input.
- Verification identity must come from an independently trusted signer source, not merely a key embedded in the artifact.

Read [SECURITY.md](./SECURITY.md) before working on sensitive code.

## Tests

Run the tests relevant to your change and record the commands/results in the PR. As implementation lands, the expected validation layers will include:

- Python/UNO unit tests under `tests/python`.
- Rust unit and bridge-contract tests.
- OXT packager unit tests and extension XML validation.
- Installed-OXT/headless LibreOffice integration scripts under `tests/integration` (these currently exist but are not run by the active GitHub Actions workflows).
- Interactive LibreOffice validation for the document modules, OSes, and versions claimed by a release.

Do not mark an integration test as passing if it was skipped because LibreOffice or a platform runtime was unavailable. State clearly whether CI ran a test, a local installed build was tested, or only adapter/unit coverage exists.

## Pull requests

Use the repository's pull-request template. Keep the PR focused, describe user-visible behavior, list tests performed, and explain security and compatibility impact. PRs that change architecture must update the masterplan or architecture documentation.
