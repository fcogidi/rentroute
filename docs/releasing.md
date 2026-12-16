# Releasing RentRoute

This guide covers the GitHub and PyPI release process for maintainers. The
current release line is `0.1.x`; releases use semantic versioning for public
Python and JSON interfaces after `0.1.0`.

## One-time repository setup

Before the first tag:

1. In GitHub repository settings, enable GitHub Pages with **GitHub Actions** as
   the source. The `Docs` workflow deploys the site and copies `showcase/` to
   `/showcase/`.
2. Enable private vulnerability reporting so the security advisory link in
   [`SECURITY.md`](https://github.com/fcogidi/rentroute/blob/main/SECURITY.md) works.
3. In the repository environment settings, create an environment named `pypi`
   and require manual approval for deployments. The release workflow uses it
   for PyPI trusted publishing.
4. In PyPI, configure a trusted publisher or pending trusted publisher for the
   project `rentroute` with these values:
   - Owner: `fcogidi`
   - Repository: `rentroute`
   - Workflow name: `release.yml`
   - Environment name: `pypi`
5. Confirm that GitHub Actions is allowed to run on tag pushes. The `CI`
   workflow runs tests on every push, including tags. The `Release` workflow
   repeats verification before publishing.

The release workflow uses OIDC for PyPI and does not require a long-lived PyPI
token in repository secrets.

## Pre-release checks

Choose the next version and update all version locations:

- `pyproject.toml` under `[project] version`
- `src/rentroute/__init__.py` under `__version__`
- `mcpb/manifest.json` under `version`
- `mcpb/pyproject.toml` under `[project] version`

Update `CHANGELOG.md` with the release date and public changes. Add or update a
versioned release notes file at `docs/release-notes/<version>.md`. Keep the
changelog entry, release notes, package version, and tag name consistent.

Run the complete offline checks:

```bash
uv sync --group dev
uv run python -m pytest -q
uv run ruff check src tests examples docs/examples
uv run ruff format --check src tests examples docs/examples
uv run mypy
uv build
uv run python scripts/build_mcpb.py
```

Smoke-test the built wheel in a clean environment:

```bash
uv venv /tmp/rentroute-wheel --python 3.12
uv pip install --python /tmp/rentroute-wheel/bin/python --no-index --no-deps dist/*.whl
/tmp/rentroute-wheel/bin/rentroute --version
/tmp/rentroute-wheel/bin/python -m rentroute --version
/tmp/rentroute-wheel/bin/rentroute providers
```

Inspect `dist/` for the wheel, source distribution, MCPB bundle, packaged
schemas, license, and absence of credentials, tests, or bytecode. Keep detailed
qualification records outside the public repository; record public request
counts and limitations in the changelog or release notes when provider or
routing behavior changed. Live checks use user-supplied free-tier credentials and must not run in
CI.

Review the release notes, changelog, and open issues before creating the tag.
No known release blocker should remain open.

## Tag and publish

Commit the release changes, then create and push the tag:

```bash
git tag -a v0.1.0 -m "RentRoute 0.1.0"
git push origin v0.1.0
```

The tag-triggered `Release` workflow:

1. Verifies that the tag matches the package version.
2. Runs the test suite, Ruff, formatting, and mypy.
3. Builds the wheel, source distribution, and Claude Desktop MCPB bundle, and
   smoke-tests the wheel in a clean environment.
4. Uploads the distributions and MCPB bundle as workflow artifacts.
5. Creates the GitHub release using `docs/release-notes/<version>.md`, or
   generated notes when no versioned notes file exists. Tags containing a
   hyphen, such as `v0.1.0rc1`, are marked as prereleases.
6. Publishes stable tags to PyPI through the `pypi` environment and trusted
   publishing. Prerelease tags skip PyPI.

After the workflow completes, verify:

- The GitHub release has `rentroute-<version>-py3-none-any.whl`,
  `rentroute-<version>.tar.gz`, and `rentroute-<version>.mcpb`.
- The PyPI project page shows the same version and the `mcp` extra.
- The GitHub Pages deployment from `main` shows the release notes, schema links,
  provider guide, and service policies.
- A new environment can run `pip install rentroute==<version>`,
  `rentroute --version`, `python -m rentroute --version`, and
  `rentroute providers`.

## Release candidates and rollback

For a release candidate, tag a version such as `v0.1.0rc1`. The workflow
creates a GitHub prerelease and skips PyPI. TestPyPI publication is a manual
maintainer check using the same built distributions.

PyPI files are immutable. If a published release is defective, publish a new
patch version with a changelog note and migration guidance. Use GitHub release
notes to identify the issue; do not silently replace an existing tagged
artifact.
