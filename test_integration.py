"""Test downstream repository generation."""

import stat
import tomllib
from collections.abc import Callable
from json import loads
from os import environ, getenv
from pathlib import Path
from shlex import quote
from shutil import which
from subprocess import CalledProcessError, check_call, check_output
from typing import Any

from pytest import fixture, mark, raises
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from yaml import safe_dump


def downstream_environment(directory: Path, **overrides: str) -> dict[str, str]:
    """Specify every variable passed to mise."""
    home = Path.home()
    cache = Path(getenv('XDG_CACHE_HOME', home / '.cache'))
    return {
        # Needed (some or all of the time) for completeness or correctness
        # So pre-commit-all stages changes and returns success instead of failing; revisit if we
        # move to pre-push
        'ENVI': 'local',
        **({'GITHUB_TOKEN': token} if (token := getenv('GITHUB_TOKEN')) else {}),
        'HOME': str(home),
        'MISE_TRUSTED_CONFIG_PATHS': str(directory),
        'ORGN': 'biobuddies',
        'PATH': ':'.join(
            str(path)
            for path in (
                directory / '.venv' / 'bin',
                Path(which('mise') or 'mise').parent,
                Path(which('uv') or 'uv').parent,
                home / '.local' / 'bin',
                home / '.local' / 'share' / 'mise' / 'shims',
                '/usr/bin',
                '/bin',
            )
        ),
        # Claude Code on the Web workarounds
        **{
            name: environ[name]
            for name in (
                'GIT_SSL_CAINFO',
                'HTTPS_PROXY',
                'NODE_EXTRA_CA_CERTS',
                'NO_PROXY',
                'SSL_CERT_FILE',
            )
            if name in environ
        },
        # Speedups: reuse the real home's caches and toolchains even when a test replaces HOME
        'CARGO_HOME': str(home / '.cargo'),
        'MISE_CACHE_DIR': str(cache / 'mise'),
        'MISE_DATA_DIR': str(home / '.local' / 'share' / 'mise'),
        'MISE_GITHUB_ATTESTATIONS': 'false',
        'MISE_GPG_VERIFY': 'false',
        'NPM_CONFIG_CACHE': str(home / '.npm'),
        'RUSTUP_HOME': str(home / '.rustup'),
        'UV_CACHE_DIR': str(cache / 'uv'),
        **overrides,
    }


def load_toml(file_path: Path) -> Callable[..., Any]:
    document = tomllib.loads(file_path.read_text())

    def inner(path: str, expected: object = Any) -> Any:
        value = document
        for key in path.split('.'):
            value = value[key]
        if expected is not Any:
            assert value == expected
        return value

    return inner


def load_yaml(file_path: Path) -> Callable[..., Any]:
    document = YAML(typ='safe').load(file_path)

    def inner(path: str, expected: object = Any) -> Any:
        value = document
        for key in path.split('.'):
            value = value[key]
        if expected is not Any:
            assert value == expected
        return value

    return inner


@fixture
def readme_bootstrap(tmp_path: Path) -> Callable[..., tuple[Path, Callable[..., Any]]]:
    repository = Path(__file__).parent
    environment = check_output(['mise', 'envi']).decode().strip()
    tag_or_branch = check_output(['mise', 'tabr']).decode().strip()
    uv_version = check_output(['mise', 'current', 'uv']).decode().strip()
    commands = (
        (repository / 'README.md')
        .read_text()
        .split('```bash\n')[1]
        .split('\n```')[0]
        .split('\nEOF\n', 1)[1]
        .replace('mise use --global uv@latest', f'mise use --global uv@{uv_version}')
    )
    if tag_or_branch != 'main':
        template = quote(str(repository))
        commands = commands.replace('https://github.com/biobuddies/measles.git', template).replace(
            'mise pre-commit-all', f'mise pre-commit-all --edit {template}'
        )

    def inner(
        cookiecutter: dict[str, object], *, has_django: bool, **kwargs: str
    ) -> tuple[Path, Callable[..., Any]]:
        with (tmp_path / '.cookiecutter.yaml').open('w') as cookiecutter_file:
            yaml = YAML()
            yaml.indent(mapping=4, sequence=4)
            yaml.dump(cookiecutter, cookiecutter_file)
        (tmp_path / '.gitignore').write_text((repository / '.gitignore').read_text())
        env = downstream_environment(
            tmp_path,
            HOME=str(tmp_path.parent),
            PWD=str(tmp_path),
            **(
                {'GITHUB_HEAD_REF': tag_or_branch}
                if tag_or_branch and environment == 'github'
                else {}
            ),
            **kwargs,
        )
        check_call(
            ['/usr/bin/env', 'bash', '-c', f'set -o errexit -o nounset -o pipefail\n{commands}'],
            cwd=tmp_path,
            env=env,
        )
        assert_pyproject = load_toml(tmp_path / 'pyproject.toml')
        assert (
            check_output(['mise', 'cona'], cwd=tmp_path, env=env)
            == (kwargs['CONA'] + '\n').encode()
        )
        assert_pyproject(
            'tool.pytest.ini_options.norecursedirs',
            ['.venv', 'node_modules', '{{cookiecutter.dot}}'],
        )
        assert (
            'DJANGO_SETTINGS_MODULE' in assert_pyproject('tool.pytest.ini_options')
        ) == has_django
        assert (tmp_path / '.git' / 'hooks' / 'pre-commit').stat().st_mode & stat.S_IXUSR
        for link, target in (
            ('AGENTS.md', 'CONTRIBUTING.md'),
            ('CLAUDE.md', 'CONTRIBUTING.md'),
            ('.github/copilot-instructions.md', '../CONTRIBUTING.md'),
        ):
            assert (tmp_path / link).is_symlink()
            assert (tmp_path / link).readlink() == Path(target)
        return tmp_path, assert_pyproject

    return inner


def test_missing_cookiecutter_yaml(
    readme_bootstrap: Callable[..., tuple[Path, Callable[..., Any]]],
):
    with raises(CalledProcessError):
        readme_bootstrap({}, has_django=False, CONA='speedrun')


def test_new_repository_not_django(
    readme_bootstrap: Callable[..., tuple[Path, Callable[..., Any]]],
):
    github_actions_env = CommentedMap({
        'AMBIGUOUS_CONFIGURATION': 'true',
        'EXAMPLE_CONFIGURATION': 'customized',
    })
    github_actions_env.yaml_set_comment_before_after_key(
        'EXAMPLE_CONFIGURATION', before='Explain customization', indent=8
    )
    tmp_path, assert_pyproject = readme_bootstrap(
        {
            'default_context': {
                'description': 'Enforce append-only Write Once, Read Many (WORM) data flows',
                'github_actions_env': github_actions_env,
                'languages': 'Node,Python,Rust,Terraform',
                'node_dependencies': {'react': '^19.0.0'},
                'node_dev_dependencies': {'vite': '^7.0.0'},
                'python_dependencies': ['click'],
                'python_optional_dependencies': {'test': ['pytest-httpserver']},
            }
        },
        has_django=False,
        CONA='wriggle',
    )

    package = loads((tmp_path / 'package.json').read_text())
    assert_mise = load_toml(tmp_path / '.config' / 'mise.toml')
    assert_pyproject(
        'project.description', 'Enforce append-only Write Once, Read Many (WORM) data flows'
    )
    assert_pyproject('project.version', '0')
    assert package['dependencies']['react'] == '^19.0.0'
    assert package['devDependencies']['vite'] == '^7.0.0'
    assert_mise('tools.rust', 'stable')
    assert_pyproject('project.dependencies', ['click', 'helicopyter'])
    assert_mise('tasks.retire.run', 'python -m helicopyter.retire "$@"')
    assert 'test -z "${GITHUB_HEAD_REF:-}" || mise tplan main\nmise tapply "$@"\n' in assert_mise(
        'tasks.deploy.run'
    )
    assert 'uv publish' not in assert_mise('tasks.deploy.run')
    assert_pyproject(
        'project.optional-dependencies.test', ['pytest', 'pytest-cov', 'pytest-httpserver']
    )
    assert 'build' not in assert_pyproject('project.optional-dependencies')
    assert 'check-django' not in assert_mise('tasks')
    assert assert_mise('tasks.lychee.run') == 'lychee --no-progress "$@" .'
    assert 'setuptools' not in assert_pyproject('project.optional-dependencies.pre-commit')
    assert not (tmp_path / 'manage.py').exists()
    assert not (tmp_path / 'config' / 'settings.py').exists()
    assert not (tmp_path / 'pypi_compatible_build.py').exists()
    assert 'test_arrangement' not in (tmp_path / 'test_boilerplate.py').read_text()
    workflow_path = tmp_path / '.github' / 'workflows' / 'act.yaml'
    assert_yaml = load_yaml(workflow_path)
    workflow = workflow_path.read_text()
    assert "    AMBIGUOUS_CONFIGURATION: 'true'\n" in workflow
    assert '    # Explain customization\n' in workflow
    assert '    EXAMPLE_CONFIGURATION: customized\n' in workflow
    assert_yaml('env.AMBIGUOUS_CONFIGURATION', 'true')
    assert_yaml('env.EXAMPLE_CONFIGURATION', 'customized')
    assert_yaml('env.TENV_GITHUB_TOKEN', '${{ github.token }}')
    assert_yaml('env.TF_INPUT', 'false')
    steps = assert_yaml('jobs.build-deploy.steps')
    assert_yaml('jobs.build-deploy.needs', ['check', 'test'])
    assert 'url' not in assert_yaml('jobs.build-deploy.environment')
    assert steps[3]['run'].startswith('mise release\n')
    assert steps[5] == {
        'env': {'ENVI': '${{ github.head_ref || github.ref_name }}'},
        'run': (
            'ENVI=$(mise envi)\n'
            '# shellcheck disable=SC2086 # Characters checked by mise envi.\n'
            'mise deploy $ENVI\n'
        ),
    }
    assert (
        'git push --force-with-lease=refs/heads/prod:$expected origin HEAD:prod' in steps[6]['run']
    )


def test_new_repository_yes_django(
    readme_bootstrap: Callable[..., tuple[Path, Callable[..., Any]]],
):
    tmp_path, assert_pyproject = readme_bootstrap(
        {
            'default_context': {
                'python_dependencies': ['djangorestframework', 'gunicorn', 'requests'],
                'python_optional_dependencies': {'test': ['pytest-httpserver']},
            }
        },
        has_django=True,
        CONA='speedrun',
    )

    assert_pyproject(
        'project.optional-dependencies.test',
        ['pytest', 'pytest-cov', 'pytest-django', 'pytest-httpserver'],
    )
    assert_mise = load_toml(tmp_path / '.config' / 'mise.toml')
    assert assert_mise('tasks.check-django.run').splitlines() == [
        'python -m manage check',
        'python -m manage makemigrations --check',
        'python -m gunicorn config.wsgi --check-config',
    ]
    assert 'check-django' in assert_mise('tasks.keep-lines.depends')
    assert 'rust' not in assert_mise('tools')
    assert (tmp_path / 'config' / 'settings.py').exists()
    assert (
        'def test_manage_check(monkeypatch: MonkeyPatch) -> None:'
        in (tmp_path / 'test_boilerplate.py').read_text()
    )


def test_new_repository_publishes_to_pypi(
    readme_bootstrap: Callable[..., tuple[Path, Callable[..., Any]]], tmp_path: Path
):
    (tmp_path / 'peppier.py').write_text('"""Peppier."""\n')
    _, assert_pyproject = readme_bootstrap(
        {
            'default_context': {
                'classifiers': ['Topic :: System :: Systems Administration'],
                'domain_name': 'biobuddi.es',
                'github_actions_env': {},
                'license': 'MPL-2.0',
                'publish_to_pypi': True,
            }
        },
        has_django=False,
        CONA='peppier',
    )

    assert_pyproject('build-system.backend-path', [''])
    assert_pyproject('build-system.build-backend', 'pypi_compatible_build')
    assert_pyproject('build-system.requires', ['setuptools>=77', 'setuptools_scm'])
    assert_pyproject('project.classifiers', ['Topic :: System :: Systems Administration'])
    assert_pyproject('project.dependencies', ['helicopyter'])
    assert_pyproject('project.dynamic', ['version'])
    assert_pyproject('project.license', 'MPL-2.0')
    assert_pyproject('project.optional-dependencies.build', ['setuptools'])
    assert_pyproject('project.readme', 'README.md')
    assert_pyproject('project.urls.source', 'https://github.com/biobuddies/peppier')
    assert 'setuptools' not in assert_pyproject('project.optional-dependencies.pre-commit')
    assert_pyproject('tool.setuptools.packages.find', {'include': ['peppier*']})
    assert not (tmp_path / 'peppier.py').exists()
    assert (tmp_path / 'peppier' / '__init__.py').read_text() == '"""Peppier."""\n'
    assert (tmp_path / 'peppier' / 'py.typed').exists()
    assert_pyproject(
        'tool.setuptools_scm',
        {'git_describe_command': "git describe --dirty --tags --long --match 'v*'"},
    )
    assert (tmp_path / 'MANIFEST.in').read_text() == 'include pypi_compatible_build.py\n'
    assert (tmp_path / 'pypi_compatible_build.py').exists()
    assert "distributions(name='peppier')" in (tmp_path / 'test_boilerplate.py').read_text()

    workflow_path = tmp_path / '.github' / 'workflows' / 'act.yaml'
    assert_yaml = load_yaml(workflow_path)
    assert '\nenv:\n' not in workflow_path.read_text()
    environment = assert_yaml('jobs.build-deploy.environment')
    steps = assert_yaml('jobs.build-deploy.steps')
    assert_yaml('jobs.build-deploy.needs', ['check', 'test'])
    assert environment['name'] == '${{ github.head_ref || github.ref_name }}'
    tabr = getenv('GITHUB_HEAD_REF') or getenv('GITHUB_REF_NAME', '')
    assert_yaml('on.push.branches', [*([tabr] if tabr not in ('', 'main') else []), 'main'])
    assert environment['url'] == 'https://${{ env.FQDN }}'
    checkout = steps[0]
    assert checkout['with'] == {
        'fetch-depth': 0,
        'ref': '${{ github.event.pull_request.head.sha || github.sha }}',
        'submodules': True,
    }
    for job in ('check', 'tabularize', 'test'):
        assert assert_yaml(f'jobs.{job}.steps')[0] == checkout
    assert steps[3] == {
        'env': {'GH_TOKEN': '${{ github.token }}'},
        'if': "github.event_name == 'push' && github.ref == 'refs/heads/main'",
        'run': (
            'mise release\n'
            'tabr=$(env -u TABR mise tabr)\n'
            '# shellcheck disable=SC2086 # Characters checked by mise tabr.\n'
            'echo TABR=$tabr >> "$GITHUB_ENV"\n'
        ),
    }
    assert steps[4] == {'run': 'mise build'}
    assert steps[5] == {
        'env': {'ENVI': '${{ github.head_ref || github.ref_name }}'},
        'run': (
            'ENVI=$(mise envi)\n'
            '# shellcheck disable=SC2086 # Characters checked by mise envi.\n'
            'mise deploy $ENVI\n'
        ),
    }
    assert (
        'git push --force-with-lease=refs/heads/prod:$expected origin HEAD:prod' in steps[6]['run']
    )

    assert_mise = load_toml(tmp_path / '.config' / 'mise.toml')
    assert assert_mise('tasks.deploy.run').endswith(
        '\n[[ ${1-} != main ]] || uv publish --trusted-publishing always\n'
    )
    assert assert_mise('tasks.lychee.run') == (
        'lychee --base-url=https://biobuddi.es --no-progress "$@" .'
    )
    assert 'rm -rf dist\nuv build\nuv publish --dry-run dist/*' in assert_mise('tasks.build.run')
    assert 'uv tool run twine check --strict dist/*' in assert_mise('tasks.build.run')
    assert "python -c 'import peppier'" in assert_mise('tasks.build.run')


@mark.parametrize(
    ('codename', 'dependencies', 'has_django'),
    (('speedrun', ['django', 'gunicorn'], True), ('wriggle', ['sqlglot'], False)),
    ids=('yes-django', 'not-django'),
)
def test_existing_repository(codename: str, dependencies: list[str], has_django: bool):
    downstream = Path.home() / 'code' / codename
    cookiecutter_yaml = downstream / '.cookiecutter.yaml'
    env = downstream_environment(downstream, CONA=codename)
    if not cookiecutter_yaml.exists():
        cookiecutter_yaml.write_text(
            safe_dump({
                'default_context': {'languages': 'Python', 'python_dependencies': dependencies}
            })
        )
        check_call(
            [
                *('uv', 'tool', 'run'),
                'cookiecutter',
                '--config-file',
                '.cookiecutter.yaml',
                '--no-input',
                '--overwrite-if-exists',
                str(Path(__file__).parent),
            ],
            cwd=downstream,
            env=env,
        )
    load_yaml(cookiecutter_yaml)('default_context.languages')
    assert check_output(['mise', 'cona'], cwd=downstream, env=env) == f'{codename}\n'.encode()
    assert (
        check_output(
            ['mise', 'x', '--', 'python', '-c', 'from pathlib import Path; print(Path.cwd().name)'],
            cwd=downstream,
            env=env,
        )
        == f'{codename}\n'.encode()
    )

    check_call(['mise', 'install'], cwd=downstream, env=env)
    try:
        check_call(['mise', 'pre-commit-all', '--edit'], cwd=downstream, env=env)
    except CalledProcessError:
        (downstream / '.git' / 'index.lock').unlink(missing_ok=True)
        check_call(['mise', 'pre-commit'], cwd=downstream, env=env)
    # In case mise cookiecutter updated the postinstall hook in .config/mise.toml
    check_call(['mise', 'install'], cwd=downstream, env=env)

    assert_pyproject = load_toml(downstream / 'pyproject.toml')
    pytest_options = assert_pyproject('tool.pytest.ini_options')
    assert (downstream / '.biobuddies' / 'ruff.toml').exists()
    assert (downstream / '.gitignore').exists()
    assert set(dependencies) <= set(assert_pyproject('project.dependencies'))
    assert assert_pyproject('project.optional-dependencies.test') == [
        'pytest',
        'pytest-cov',
        *(['pytest-django'] if has_django else []),
    ]
    assert pytest_options['norecursedirs'] == ['.venv', 'node_modules', '{{cookiecutter.dot}}']
    assert ('DJANGO_SETTINGS_MODULE' in pytest_options) == has_django
    assert (downstream / '.git' / 'hooks' / 'pre-commit').stat().st_mode & stat.S_IXUSR
    assert (downstream / 'manage.py').exists() == has_django
    assert (downstream / 'config' / 'settings.py').exists() == has_django
