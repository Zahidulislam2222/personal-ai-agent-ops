# Changelog

All notable changes to this repository. Dates are UTC.

## [1.0.0] — 2026-11-28

### Added
- Deployment layer for Nod (revision `d17c097`): checksum-verifying installer, fixed-subnet and CPU-limit override,
  Caddy site template rendered from `NOD_PUBLIC_URL`, nightly backups keeping 14 copies.
- Live failover test `nod-chatgpt-cutoff.sh` that cuts only the agent's ChatGPT connection and restores
  automatically.
- Automated tests for the template renderer (13 checks) and CI for gitleaks, Semgrep and shellcheck.
- Public documentation: architecture, model failover, integrations, security, privacy, legal readiness,
  reliability (99% target), a scalability model and roadmap toward 1M+ users (targets), costs, operations runbook, tests and evidence,
  decision records, roadmap.

### Verified on the live system
- ChatGPT-plan chat with no API cost; DeepSeek backup answering; mid-task failover in about 8 seconds.
- Telegram (text, photo, audio, reminders, approvals) and Slack (read, approved post).

### Changed
- Installer header now describes accurately that it repeats the checks of Nod's own installer.
