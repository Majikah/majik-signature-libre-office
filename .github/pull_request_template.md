## Summary

<!-- What is changing, and why? -->

## Scope

- [ ] Feature
- [ ] Bug fix
- [ ] Security hardening
- [ ] Documentation
- [ ] Build / packaging / CI
- [ ] Refactor

## Changes

<!-- List the meaningful changes. Link relevant issues or masterplan phases. -->

## Validation

- [ ] Unit tests
- [ ] Rust bridge tests
- [ ] LibreOffice / UNO integration tests
- [ ] `.oxt` package validation
- [ ] Install / update / uninstall test
- [ ] Manual test (describe below)
- [ ] Tests not run (explain why)

**Commands and results:**

<!-- Include exact commands, supported versions, and results. Do not claim skipped tests passed. -->

## Security review

- [ ] No private keys, recovery phrases, passphrases, or customer documents added.
- [ ] No secrets are placed in command-line arguments, environment variables, logs, or persistent configuration.
- [ ] Filesystem paths and subprocess arguments are validated; no shell interpolation is introduced.
- [ ] Signature verification does not treat embedded public keys or self-reported metadata as trusted identity.
- [ ] Any security-sensitive behavior and threat-model impact are documented.
- [ ] Not applicable (explain why).

## Compatibility

- LibreOffice version(s):
- OS / architecture:
- Module(s): Writer / Calc / Impress / Draw
- Document format(s):

## Documentation

- [ ] README / user docs updated.
- [ ] Architecture or masterplan updated where decisions changed.
- [ ] Checklist updated where work was completed.
- [ ] Changelog updated when applicable.

## Release / packaging impact

- [ ] No packaging impact.
- [ ] `.oxt` contents or metadata changed and validated.
- [ ] Native bridge binaries or platform matrix changed.
- [ ] License / third-party notices changed.
- [ ] Compatibility or catalog claims changed.

## Screenshots or recordings

<!-- Include only when UI behavior changes. Avoid real or sensitive documents. -->

## Related issues

<!-- Closes # / Related to # -->
