# Measles

Continuous [cookiecutter](https://github.com/cookiecutter/cookiecutter) featuring
[mise](https://github.com/jdx/mise).

```bash
cat <<'EOF' > .cookiecutter.yaml
default_context:
    languages: Node,Python
    python_dependencies:
        - django
        - gunicorn
EOF
mise use --global uv@latest
uv tool run cookiecutter --config-file .cookiecutter.yaml --no-input --overwrite-if-exists \
    https://github.com/biobuddies/measles.git
mise trust --yes
mise install
mise pre-commit-all
mise test
```

## Autoformat Excludes

To exclude files from autoformatting and linting, add extended regular expressions
for relative paths from the repository root to `.config/autoformat-excludes` like:

```
^public/bundle\.min\.js$
^publickey\.asc$
```

## Jinja Templates

Templates live in `{{cookiecutter.dot}}/`, which renders to `.`: cookiecutter assumes templates
render into a codename folder, but measles renders into the repository root.

Each file ends with its final suffix, so editors offering one syntax highlighter pick the final
form's. An infix marks the template syntax:

- `.j2.` for regular Jinja2, such as `pyproject.j2.toml`
- `.hj.` for Hash Jinja, such as `act.hj.yaml`, which hides Jinja in YAML comments so `prettier`
  can autoformat the template

Hash Jinja configuration, from `measles/__init__.py`:

```python
hash_jinja = {
    'block_end_string': '%#',
    'block_start_string': '#%',
    'comment_end_string': '*#',
    'comment_start_string': '#*',
    'lstrip_blocks': True,
    'trim_blocks': True,
    'variable_end_string': '}#',
    'variable_start_string': '#{',
}
```

## Workflow Tasks

`.github/workflows/act.yaml` runs these mise tasks, which can be overridden in `mise.toml`:

- `build` takes no arguments, so it suits environment-agnostic steps like most Python wheels and
  Docker images. Put environment-specific steps in `deploy`.
- `test` runs locally and on GitHub, so it suits unit and integration tests.
- `deploy` takes the environment: the pull request branch or `main`. Put environment-specific
  JavaScript And Markup (JAM) builds here, and start end-to-end tests that need a real hosted
  environment. Guard production-only steps with `[[ ${1-} == main ]]`.

GitHub deployment links use the same `mise fqdn` result as the build. For branch `toolbump`,
`example.com/docs/` becomes `toolbump.example.com/docs/` and `cona.example.com/` becomes
`cona-toolbump.example.com/`. Both fit the zone's Universal SSL wildcard.

## Retiring previews

Terraform projects run `mise retire` on main every day at 04:17 UTC, including projects
without a public domain. The task uses `deploys/<repository>/terraform`.
Manual runs of act with `retire` selected default to a dry run.
The runner needs the same backend and Cloudflare credentials as deploy.

Use `mise tact workspace "$(mise cona)" main list` to see all workspaces.
Retirement requires a GitHub Actions deployment at least seven days old that matches a
same-repository PR head.
An open PR qualifies if the branch still points to that commit. A closed PR qualifies once its
branch is gone. Tags and protected branches are skipped.

Python discovers workspaces through `mise tact`. Run `mise retire --dry-run` to check plans
for all eligible previews without applying them. Run `mise retire` from a clean checkout of
current main to recheck eligibility, apply each saved plan, delete the empty workspace and
mark the latest deployment inactive.

A new deployment restarts the seven-day clock. To restore an open PR's preview, rerun its deploy
job or push a commit. Retirement leaves the branch and PR intact.

Plans can delete only the preview's Worker, its workers.dev setting and its exact route.
A Worker can retire without a route. Verifying a JAM route requires `domain_name` (`UQDN`).
Shared DNS, tunnels, storage and other managed resources stop retirement for review.
Existing certificate transparency entries remain public.

## First GitHub Action Run

Until `main` has `.github/workflows/act.yaml`, rendering adds `TABR` to its `push`
triggers, so a bootstrap branch runs act before its pull request merges. Once `origin/main` has
the workflow, the next render drops that branch.

## GitHub Actions

```mermaid
flowchart TD
    Context[" `mise set-environment` ($ENVI, $GIHA, $TABR)"]
    Context --> Check[" `mise pre-commit-all` (check)"]
    Context --> Test[" `mise test`"]
    Check -- "Generated diff" --> Retry["Commit and rerun"]
    Retry --> Context
    Check -- Fail --> Stop["Stop"]
    Test -- Fail --> Stop
    Check -- "Clean pass" --> BuildDeploy["Check and test pass"]
    Test -- Pass --> BuildDeploy
    BuildDeploy -- "Push to main" --> Release[" `mise release` (build-deploy), refresh $TABR"]
    BuildDeploy -- Otherwise --> Build[" `mise build` (build-deploy)"]
    Release --> Build
    Build --> Deploy[" `mise deploy $ENVI` (build-deploy)"]
    Deploy -- "Terraform PR" --> Plan[" `mise tplan main` (PR comment)"]
    Plan --> Apply[" `mise tapply $ENVI`"]
    Deploy -- "Other Terraform runs" --> Apply
    Deploy -- "PyPI, ENVI=main" --> Publish[" `uv publish`"]
```

## Agent Sandboxes

Always include Measles in multi-repository sessions.

### Codex Cloud

```bash
#!/usr/bin/env bash
set -eu
export UV_CACHE_DIR="$PWD/.cache/uv"
export npm_config_cache="$PWD/.cache/npm"
# Trust the Codex proxy CA even when startup has no SSL_CERT_FILE.
export UV_SYSTEM_CERTS=true
if [ -f .config/setup.bash ]; then
    exec bash .config/setup.bash
fi
exec bash measles/.config/setup.bash
```

In a multi-repo session, setup links `$HOME/code` to the workspace and `AGENTS.md` to
`measles/AGENTS.md`.

### Claude Code on the web

```sh
grep -qs 'setup\.bash' .claude/hooks/session-start.sh || bash measles/.config/setup.bash
```

The session start hook handles a single checkout. The fallback runs from the workspace root.
