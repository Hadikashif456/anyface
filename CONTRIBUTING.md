# Contributing to anyface

Thanks for helping! Bug reports, ideas and pull requests are all welcome.

Questions and early ideas go in [Discussions](https://github.com/Tejo0507/anyface/discussions). Issues are for bugs and agreed pieces of work. To take an issue, comment on it and it will be assigned to you.

## A person behind every change

Using AI to help is completely fine. We just don't accept work done fully by AI with no human involved, so we check this with everyone.

If there's a person behind your pull request, or you'd like to take an issue, please star the repo and say hi in a comment. That's how we know it's a person and not only a bot or an AI, since an AI working alone usually can't star a repo.

## Set up

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Tejo0507/anyface)
Or skip the local setup: open the repo in GitHub Codespaces and the dev container installs everything for you.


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
pytest -q -n auto
ruff check .
ruff format .
mypy
```

`mypy` checks `src/` and `examples/` in strict mode, with its settings in `pyproject.toml`. Fix the code rather than adding a `# type: ignore`.

A change that affects how a value is read or returned belongs in `tests/test_conformance.py`, which sends the same input through all four interfaces and expects the same outcome. If you change something that users wait for, run [`benchmarks/run.py`](benchmarks/README.md) before and after.

To run the tests with coverage and see which lines are missing, run:

```text
pytest -q --cov=anyface --cov-report=term-missing
```

CI runs the same checks on Python 3.10 to 3.14 on Linux, and on Windows and macOS. It also tests the oldest supported versions of the dependencies, MCP SDK 1.x, the core without any extras, and a clean install of the built package.

## Code style

- Use plain, readable names. A good name beats a comment.
- No docstrings or comments in the library code. If something needs explaining, rename it, or write it down in `docs/architecture.md`.
- Keep the core dependency-free. FastAPI and the MCP SDK are optional extras, imported only inside the adapters that need them.
- Add a test only when it protects real behavior. No tests that just repeat the code.

## Adding a tool to "Built with anyface"

Built a tool with anyface? Add it to the "Built with anyface" list in the README by opening a pull request that adds one line at the end of the list, in the same format as the entries already there: the tool's name linked to where people can find it, the interfaces it uses (CLI, web form, REST API, MCP), and one line on what it does. Small scripts count too. Please don't use emojis. If you would rather not open a pull request, share the link and a one-line description in [Discussions](https://github.com/Tejo0507/anyface/discussions) instead.

## How the code is organized

[How it works](docs/architecture.md) lists every file and the rules the design keeps. In short: `spec.py` and `params.py` read a function into a `FunctionSpec`, `execution.py` runs it, and `cli.py`, `web.py`, `rest.py` and `mcp_server.py` are adapters around those two. A new interface is one new adapter. Nothing else has to change.

## Releasing (maintainers)

anyface follows [Semantic Versioning](https://semver.org/). From 1.0 on, a patch release only fixes bugs, a minor release adds features, and only a major release may break the documented behavior. The public API is what `anyface.__all__` exports, the command-line flags, and the shape of REST and MCP answers. Everything else is internal.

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
