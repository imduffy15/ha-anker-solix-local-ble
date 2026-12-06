## Summary

<!-- Describe what changed and why. -->

## Related Issue

<!-- Fixes #... -->

## Checklist

- [ ] Tests added or updated and `.venv/bin/pytest --cov` passes (≥90% branch coverage)
- [ ] `.venv/bin/ruff check custom_components tests` and `.venv/bin/ruff format --check custom_components tests` pass
- [ ] `.venv/bin/mypy` passes with zero errors
- [ ] `strings.json` and `translations/en.json` remain in exact sync (if user-facing strings changed)
- [ ] Documentation updated (`README.md`, `docs/`, `CHANGELOG.md`) where applicable
- [ ] No credentials, auth tokens, or decrypted protocol payloads are logged or persisted
- [ ] No configuration writes are retried automatically or performed during discovery/polling
