# Security Policy

## Reporting a vulnerability

Please report security issues in this repository privately through GitHub's
**"Report a vulnerability"** button (Security tab). Do not open a public issue.

Include what you found, how to reproduce it and the impact you expect. You will receive an acknowledgement
within 5 business days and a status update within 14 days.

Vulnerabilities in the Nod application itself belong to its maintainers:
https://github.com/n8n-io/nod/security

## Scope

In scope: the deployment scripts, templates, tests and documentation in this repository.
Out of scope: third-party services (model providers, Slack, Telegram, Cloudflare), and denial-of-service
testing against any live system.

## Supported versions

Only the latest commit on `main` is supported.

## How this repository protects secrets

- No secrets, live hostnames or server addresses are committed; configuration comes from a private `.env`.
- gitleaks runs before every commit and in CI; Semgrep and shellcheck run in CI.
- See [docs/security.md](docs/security.md) for the threat model, controls and residual risks.
