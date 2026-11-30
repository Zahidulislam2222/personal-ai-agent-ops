# Contributing

Thank you for helping. This repository is the deployment and operations layer around Nod; changes to the
Nod application itself belong upstream at https://github.com/n8n-io/nod.

## Before you open a pull request

1. Keep secrets, real hostnames and IP addresses out of every file. Use `nod.example.com` style examples.
2. Run the checks locally:
   ```bash
   bash tests/render-caddy.test.sh
   bash tests/apply-compose-override.test.sh
   python -m unittest discover -s leadfinder/tests
   ruff check leadfinder
   mypy --strict leadfinder/leadfinder.py leadfinder/install_into_nod.py
   bandit -q -r leadfinder -x leadfinder/tests
   shellcheck deploy/nod-mehz/*.sh deploy/nod-mehz/tests/*.sh tests/*.sh
   pre-commit run --all-files   # gitleaks on staged changes, shellcheck, bandit, all the tests above
   gitleaks git --redact         # whole history
   ```
3. If you change any file listed in `deploy/nod-mehz/MANIFEST.sha256`, regenerate it:
   ```bash
   cd deploy/nod-mehz && sha256sum install-nod-mehz.sh render-caddy.sh nod-mehz.caddy.template \
     backup-nod-mehz.sh nod-mehz-backup.cron compose.mehz.yaml apply-compose-override.sh > MANIFEST.sha256
   ```
4. Update the relevant page in `docs/` and add a line to `CHANGELOG.md`.
5. Do not describe anything as done unless a check in `docs/testing.md` shows it.

## Style

- Shell: `set -euo pipefail`, quote variables, no `eval`, root-only steps clearly marked.
- Documentation: plain language, status labels (Verified, Implemented, Built, Failed, Partly verified, Off, Target, Roadmap) as defined in `docs/README.md`.

## Conduct

See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
