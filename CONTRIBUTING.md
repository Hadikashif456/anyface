# Contributing to anyface

Thanks for helping! Bug reports, ideas and pull requests are all welcome.

Questions and early ideas go in [Discussions](https://github.com/Tejo0507/anyface/discussions). Issues are for bugs and agreed pieces of work. To take an issue, comment on it and it will be assigned to you.

## Set up

```text
git clone https://github.com/Tejo0507/anyface
cd anyface
python -m venv .venv
.venv/bin/pip install -e ".[dev]"        # Windows: .venv\Scripts\pip install -e ".[dev]"
.venv/bin/pre-commit install             # Windows: .venv\Scripts\pre-commit install
```

## Branches and commits

Never commit straight to `main`. Make one branch per change, named after what it does:

| Prefix | Use for | Example |
|---|---|---|
| `feat/` | New behavior | `feat/pydantic-parameters` |
| `fix/` | Bug fixes | `fix/web-form-origin-check` |
| `docs/` | Documentation only | `docs/readme-plain-style` |
| `chore/` | Tooling, CI, dependencies | `chore/ci-python-3.14` |

Split the work into small commits that each make sense on their own, and write subjects in the imperative mood, such as "Add multi-file uploads to the web form". Push the branch and open a pull request. It is merged into `main` once CI passes.

`main` is protected by a repository ruleset: changes only arrive through pull requests, every CI job must pass, review threads must be resolved, and force-pushes and deletion are blocked. Pull requests are merged with a merge commit, or squashed when the commits are untidy.

## Before you open a pull request

```text
pytest -q
ruff check .
ruff format .
```

CI runs the same checks on Python 3.10 to 3.14 on Linux, and on Windows and macOS.

## Code style

- Use plain, readable names. A good name beats a comment.
- No docstrings in the library code. Add a short `#` comment only when the *why* isn't obvious.
- Keep the core dependency-free. FastAPI and the MCP SDK are optional extras, imported only inside the adapters that need them.
- Add a test only when it protects real behavior. No tests that just repeat the code.

## How the code is organized

| File | Job |
|---|---|
| `spec.py` | Reads a function's signature, type hints and help text into a `FunctionSpec` |
| `cli.py` | Builds the command line with `argparse` |
| `web.py` | The web form, using only the standard library |
| `rest.py` | The REST API, built on FastAPI |
| `mcp_server.py` | The MCP server, supporting MCP SDK 1.x and 2.x |
| `schema.py` | JSON types shared by the REST and MCP adapters |
| `security.py` | Host and origin checks, and the public-bind warning |
| `launcher.py` | The `anyface script.py:func` command |
| `app.py` | The `@anyface` decorator and `run()` |

A new interface is one new adapter that reads `FunctionSpec`. Nothing else has to change.

## Releasing (maintainers)

anyface follows [Semantic Versioning](https://semver.org/). While it's below 1.0, a minor bump (0.1 to 0.2) may change behavior, and a patch bump (0.1.0 to 0.1.1) only fixes bugs.

1. On a `chore/release-X.Y.Z` branch, set `__version__` in `src/anyface/__init__.py`. That's the only place the version lives.
2. In `CHANGELOG.md`, move the `Unreleased` notes under a new `## [X.Y.Z] - YYYY-MM-DD` heading, and update the links at the bottom.
3. Merge the branch through a pull request.
4. Tag the merge commit on `main` and push the tag:

   ```text
   git tag -a vX.Y.Z -m "anyface X.Y.Z"
   git push origin vX.Y.Z
   ```

The release workflow then tests and builds the package, checks that the tag matches the version, publishes to PyPI through trusted publishing, and creates the GitHub release using that version's changelog notes.

Release tags (`v*`) are protected: once pushed, they can't be moved or deleted, so a published version always points at the same commit. If a release goes wrong, fix it in a new patch version instead.

When the CI matrix changes (for example, a new Python version), update the required checks in the "Protect main" ruleset under Settings, Rules, so the new job names are required and old ones don't block merges.

## Reporting security issues

Please follow [SECURITY.md](SECURITY.md) and don't open a public issue.
