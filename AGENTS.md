# Project Rules (AI agents and contributors)

Keep this file identical in meaning to CLAUDE.md.

## What this repository is
Deployment and operations layer for a self-hosted Nod agent (n8n Labs). Nod's own code is not here and is
never modified; server needs are layered with `deploy/nod-mehz/compose.mehz.yaml`.
`leadfinder/` is a lead-finder job that runs inside Nod (helper script, playbook, schedule text); see its README.

## Commands
- Tests: `bash tests/render-caddy.test.sh`, `bash tests/apply-compose-override.test.sh` and `python -m unittest discover -s leadfinder/tests`
- Python lint/types/security (lead finder): `ruff check leadfinder`, `mypy --strict leadfinder/leadfinder.py leadfinder/install_into_nod.py` and `bandit -q -r leadfinder -x leadfinder/tests`
- Lint: `shellcheck deploy/nod-mehz/*.sh deploy/nod-mehz/tests/*.sh tests/*.sh`
- Secret scan: `gitleaks git --redact` (whole history); `pre-commit run --all-files` runs gitleaks on staged changes, shellcheck and the tests
- Manifest: regenerate `deploy/nod-mehz/MANIFEST.sha256` after changing any listed file (see CONTRIBUTING.md)

## Rules
1. No secrets, live hostnames, server IPs, account IDs or personal emails in tracked files. Hostnames come
   from `NOD_PUBLIC_URL` in the private `.env`.
2. Never run `docker compose down -v` on the live project; volumes hold all data.
3. Root steps on the server are run by the owner; agents prepare scripts and verify results.
4. Any change to a deployed file must be proven byte-identical to the live file after deployment (SHA-256).
5. Documentation uses the status labels in `docs/README.md`. Nothing is called done without evidence in `docs/testing.md`.
6. Paid actions need the owner's explicit approval first: every Nod model call is billed per use since
   4 December 2026 (Claude Opus 5.5 on the owner's Anthropic API key), so a chat message or an install run
   through Nod costs money; so do new services.
7. Add a dependency only for a stated need with no existing equivalent.
8. Run the tests and lint after every change.

## Protected areas
- Private, never committed: `CREDENTIALS.md`, `PROJECT-DOSSIER.md`, `memory/`, `study/`, `my-project-view/`,
  `deploy/**/*.env`, `deploy/n8n-mehz/`.

## Design
No user interface is built in this repository (Nod provides it), so a design system document is not applicable.
