# Supply chain

## Rule

Every Python dependency is pinned to one exact version with SHA-256 hashes.
The site installs only from `requirements.txt` and `requirements-dev.txt` using
`pip install --require-hashes`. No floating range may be added to either file.

## Scans

- `python scripts/dependency_scan.py` runs pip-audit against the pinned file and
  fails on any known vulnerability, printing one result line followed by the
  finding list.
- `python scripts/secrets_scan.py` fails if a key-looking string, token,
  password, high-entropy value, or one of the site's own environment values
  reaches the repository, page text or logs.

## Live checks

The daily live site check fails when page text contains a secret.

## Updating a pin on purpose

1. Change only the intended package version in the source range or lock input.
2. Regenerate `requirements.txt` and `requirements-dev.txt` with hashes, for
   example with `pip-compile --generate-hashes`.
3. Run `python scripts/dependency_scan.py`.
4. Run `python scripts/secrets_scan.py`.
5. Run `python -m pytest tests/test_dependency_pins.py`.
6. Run the full CI-equivalent checks before merging.

## Job-specific access tokens

See docs/tokens.md. Tokens are created per job with a scope, salted hash
only, revocation, and one audit line per use.
