"""Integration tests for tools and configuration."""

import stat
import sys
import tomllib
from io import BytesIO
from json import loads
from os import environ, getenv
from pathlib import Path
from re import match
from subprocess import DEVNULL, STDOUT, CalledProcessError, check_call, check_output, run
from tempfile import TemporaryDirectory
from textwrap import dedent
from types import SimpleNamespace
from typing import Any
from urllib.error import HTTPError

from jinja2 import Environment
from pytest import CaptureFixture, MonkeyPatch, fail, fixture, mark, raises

import measles

# Four Letter AbbreviatioNs (FLANs)


def test_four_letter_abbreviations():
    assert check_output(['mise', 'cona'], env={**environ, 'CONA': 'another-repo'}) == b'measles\n'

    assert check_output(['mise', 'envi']) == b'github\n' if getenv('GITHUB_ACTIONS') else b'local\n'

    giha = check_output(['env', '-u', 'GIHA', 'mise', 'giha'])
    assert match(rb'^[0-9a-f]{40}(-dirty)?\n$', giha)
    is_dirty = bool(check_output(['git', 'status', '--porcelain', '--untracked-files=no']))
    assert giha.endswith(b'-dirty\n') == is_dirty

    assert check_output(['mise', 'orgn']) == b'biobuddies\n'

    if tabr := getenv('TABR'):
        assert check_output(['mise', 'tabr']) == f'{tabr}\n'.encode()
        assert check_output(['mise', 'giha']).strip() == environ['GIHA'].encode()
    else:
        assert check_output(
            ['mise', 'tabr'],
            env={
                'MISE_TRUSTED_CONFIG_PATHS': getenv('MISE_TRUSTED_CONFIG_PATHS', ''),
                'PATH': environ['PATH'],
            },
        ) == (
            b''
            if is_dirty
            else check_output(['git', 'rev-parse', '--abbrev-ref', 'HEAD']).strip() + b'\n'
        )

    assert check_output(['mise', 'fqdn']).strip() == b''


@mark.parametrize('task', ('fqdn', 'role'))
@mark.parametrize('value', ('override', ''))
def test_flan_override(task: str, value: str):
    output = check_output(['mise', task], env={**environ, task.upper(): value})
    assert output == f'{value}\n'.encode()


@mark.parametrize('task', ('envi', 'orgn', 'tabr'))
def test_flan_name_override(task: str):
    output = check_output(['mise', task], env={**environ, task.upper(): 'preview-2'})
    assert output == b'preview-2\n'


@mark.parametrize('flan', ('ENVI', 'FQDN', 'GIHA', 'ORGN', 'ROLE', 'TABR'))
@mark.parametrize('task', ('set-environment', 'tabularize'))
def test_invalid_flan_stops_task(flan: str, task: str, tmp_path: Path):
    env = {
        **environ,
        flan: 'two words',
        'GITHUB_ENV': str(tmp_path / 'github-env'),
        'GITHUB_STEP_SUMMARY': str(tmp_path / 'github-summary'),
    }
    with raises(CalledProcessError):
        check_output(['mise', task], env=env)


@mark.parametrize('value', ('-n', 'two words', 'one;two', 'foo*'))
@mark.parametrize('task', ('envi', 'fqdn', 'role'))
def test_invalid_flan_name(task: str, value: str):
    with raises(CalledProcessError) as error:
        check_output(['mise', task], env={**environ, task.upper(): value})
    assert error.value.output == b''


@mark.parametrize(('actions', 'expected'), (('', b'local\n'), ('true', b'github\n')))
def test_empty_envi_uses_default(actions: str, expected: bytes):
    env = {**environ, 'ENVI': '', 'GITHUB_ACTIONS': actions}
    assert check_output(['mise', 'envi'], env=env) == expected


@mark.parametrize(
    ('fqdn', 'error'),
    (
        ('my_host.example/path', b'Invalid FQDN hostname'),
        ('example.com:-1/path', b'Invalid FQDN hostname'),
        ('example.com/bad%xx', b'Invalid FQDN path'),
        ('example.com./path_with_underscore/~user%20name', b''),
    ),
)
def test_fqdn_hostname_and_path(fqdn: str, error: bytes):
    command = ['mise', 'fqdn']
    env = {**environ, 'FQDN': fqdn}
    if error:
        with raises(CalledProcessError) as result:
            check_output(command, env=env, stderr=STDOUT)
        assert error in result.value.output
    else:
        assert check_output(command, env=env) == f'{fqdn}\n'.encode()


@mark.parametrize('suffix', ('', '-dirty'))
def test_giha_override(suffix: str):
    value = 'a' * 40 + suffix
    assert check_output(['mise', 'giha'], env={**environ, 'GIHA': value}) == f'{value}\n'.encode()


def verbatim_mise_task(name: str) -> str:
    return loads(check_output(['mise', 'tasks', 'info', name, '--json']))['run'][0].replace(
        '\\n', '\n'
    )


def replaced_mise_task(name: str, replacements: dict[str, str]) -> str:
    task = verbatim_mise_task(name)
    for old, new in replacements.items():
        assert old in task
        task = task.replace(old, new)
    return task


def tabr_with_local_flan(**replacements: str) -> str:
    tabr = replaced_mise_task('tabr', {'mise flan TABR': 'flan TABR', **replacements})
    return f'flan() {{\n{verbatim_mise_task("flan")}\n}}\n{tabr}'


@mark.parametrize(
    ('git_describe', 'tabr'),
    (
        # Happy paths
        ('remotes/origin/mybranch', 'mybranch'),
        ('heads/mybranch', 'mybranch'),
        ('tags/v2025.02.03', 'v2025.02.03'),
        # Error
        ('heads/mybranch-dirty', ''),
    ),
)
def test_tabr(git_describe: str, tabr: str):
    assert (
        check_output(
            [
                '/usr/bin/env',
                'bash',
                '-c',
                tabr_with_local_flan(**{
                    'git describe --all --dirty --exact-match': f'echo {git_describe}'
                }),
            ],
            env={},
        )
        .decode()
        .strip()
        == tabr
    )


def test_checkout(tmp_path: Path):
    checkout = tomllib.loads((Path(__file__).parent / '.config/mise.toml').read_text())['tasks'][
        'checkout'
    ]['run']
    write_mock_executable(tmp_path / 'mise', 'echo $ENVI')
    git = ['git', '-c', 'user.email=test@example.com', '-c', 'user.name=Test']
    for repository in ('org/required', 'org/extra', 'org/nested', 'biobuddies/measles'):
        source = tmp_path / 'source' / repository
        check_call(['git', 'init', '--initial-branch=main', str(source)])
        for version in ('v2026.40.3', 'main'):
            (source / 'version').write_text(version)
            check_call([*git, 'add', 'version'], cwd=source)
            check_call([*git, 'commit', f'--message={version}'], cwd=source)
            if version != 'main':
                check_call(['git', 'tag', version], cwd=source)
        check_call([
            'git',
            'clone',
            '--bare',
            str(source),
            str(tmp_path / 'github' / f'{repository}.git'),
        ])
    work = tmp_path / 'work dir' / 'downstream'
    check_call(['git', 'init', str(work)])
    (work / '.cookiecutter.yaml').write_text(
        'default_context:\n    peer_checkouts:\n        - org/required\n'
    )
    environment = {
        'ENVI': 'local',
        'GIT_CONFIG_COUNT': '1',
        'GIT_CONFIG_KEY_0': f'url.file://{tmp_path}/github/.insteadOf',
        'GIT_CONFIG_VALUE_0': 'https://github.com/',
        'HOME': str(tmp_path / 'home dir'),
        'PATH': f'{tmp_path}:{environ["PATH"]}',
    }
    command = [sys.executable, '-c', checkout, 'org/extra@v2026.40.3', 'measles']

    check_call(command, cwd=work, env=environment)
    assert (work.parent / 'required' / 'version').read_text() == 'main'
    assert (work.parent / 'extra' / 'version').read_text() == 'v2026.40.3'
    assert (work.parent / 'measles' / 'version').read_text() == 'main'
    code = tmp_path / 'home dir' / 'code'
    assert {path.name: path.resolve() for path in code.iterdir()} == {
        name: work.parent / name for name in ('downstream', 'extra', 'measles', 'required')
    }

    (work.parent / 'required' / 'version').write_text('local work')
    check_call(command, cwd=work, env=environment)
    assert (work.parent / 'required' / 'version').read_text() == 'local work'
    assert (work.parent / 'required/.git/FETCH_HEAD').exists()

    check_call(['git', 'clone', str(tmp_path / 'github/org/nested.git'), str(work / 'nested')])
    check_call(
        [sys.executable, '-c', checkout, 'org/nested'],
        cwd=work,
        env={**environment, 'ENVI': 'github'},
    )
    assert (work.parent / 'nested').resolve() == work / 'nested'
    assert (work / 'nested/.git/FETCH_HEAD').exists()


def test_tabr_prefers_latest_tag(tmp_path: Path):
    check_call(['git', 'init'], cwd=tmp_path)
    check_call(
        [
            'git',
            '-c',
            'user.email=test@example.com',
            '-c',
            'user.name=Test',
            'commit',
            '--allow-empty',
            '--message=Test',
        ],
        cwd=tmp_path,
    )
    for tag in ('v2026.34.99', 'v2026.35.01', 'v2026.35.10', 'v2026.35.02'):
        check_call(['git', 'tag', tag], cwd=tmp_path)
    assert (
        check_output(
            ['/usr/bin/env', 'bash', '-c', tabr_with_local_flan()],
            cwd=tmp_path,
            env={'GITHUB_REF_NAME': 'main', 'PATH': environ['PATH']},
        )
        == b'v2026.35.10\n'
    )


@mark.parametrize(
    'case',
    (
        # Upstream, local, feature branch, files
        ('measles', {}, 'fix-something-in-measles', [], '.'),
        # Upstream, GitHub Actions, feature branch, files
        # mise tabr uses GITHUB_HEAD_REF
        (
            'measles',
            {'GITHUB_ACTIONS': 'true', 'GITHUB_WORKSPACE': '/home/runner/work/measles/measles'},
            'fix-something-in-measles',
            [],
            '.',
        ),
        # Upstream, GitHub Actions, main branch, HTTPS
        (
            'measles',
            {'GITHUB_ACTIONS': 'true', 'GITHUB_WORKSPACE': '/home/runner/work/measles/measles'},
            'main',
            [],
            'https://github.com/biobuddies/measles.git',
        ),
        # Downstream, local, files
        ('speedrun', {}, 'downstream-feature', ['--edit'], str(Path.home() / 'code' / 'measles')),
        # Downstream, local, HTTPS
        ('speedrun', {}, 'downstream-feature', [], 'https://github.com/biobuddies/measles.git'),
        # Downstream, GitHub Actions, HTTPS
        (
            'speedrun',
            {'GITHUB_ACTIONS': 'true', 'GITHUB_WORKSPACE': '/home/runner/work/speedrun/speedrun'},
            'downstream-feature',
            [],
            'https://github.com/biobuddies/measles.git',
        ),
    ),
)
def test_cookiecutter(case: tuple[str, dict[str, str], str, list[str], str]):
    codename, environment, branch, arguments, expected = case
    assert (
        check_output(
            [
                '/usr/bin/env',
                'bash',
                '-c',
                replaced_mise_task(
                    'cookiecutter',
                    {'cookiecutter --config-file': 'echo cookiecutter --config-file'},
                ),
                'cookiecutter',
                *arguments,
            ],
            env={
                'CONA': codename,
                'HOME': str(Path.home()),
                'MISE_TRUSTED_CONFIG_PATHS': str(Path(__file__).resolve().parent),
                'ORGN': 'biobuddies',
                'PATH': environ['PATH'],
                'TABR': branch,
                **environment,
            },
        )
        .decode()
        .split()[1:]
    ) == ['--config-file', '.cookiecutter.yaml', '--no-input', '--overwrite-if-exists', expected]


@mark.parametrize(
    ('tabr', 'domain', 'fqdn'),
    (
        ('main', '', ''),
        ('', 'cov.ing', ''),
        ('main', 'cov.ing', 'cov.ing'),
        ('my-feature', '', ''),
        ('my-feature', 'cov.ing', 'my-feature.cov.ing'),
        ('my-feature', 'cov.ing/covey/', 'my-feature.cov.ing/covey/'),
        ('my-feature', 'cov.ing/path_with_underscore/', 'my-feature.cov.ing/path_with_underscore/'),
        ('my-feature', 'rt.biobuddi.es/', 'rt-my-feature.biobuddi.es/'),
        ('my-feature', 'localhost', 'my-feature.localhost'),
        ('main', 'rt.biobuddi.es/', 'rt.biobuddi.es/'),
    ),
)
def test_fqdn(tmp_path: Path, tabr: str, domain: str, fqdn: str):
    template = (
        (Path(__file__).parent / '{{cookiecutter.dot}}' / '.config' / 'mise.j2.toml')
        .read_text()
        .split('[tasks.fqdn]\n', 1)[1]
        .split('[tasks.giha]')[0]
    )
    environment = Environment(autoescape=False)  # noqa: S701 shell task template
    fqdn_task = environment.from_string(template).render(cookiecutter={'domain_name': domain})
    (tmp_path / '.config').mkdir()
    (tmp_path / '.config' / 'mise.toml').write_text(
        f"""[tasks.tabr]\nrun = 'echo $TABR'\n\n[tasks.fqdn]\n{fqdn_task}\n"""
    )
    (tmp_path / 'requirements.txt').write_text(
        (Path(__file__).parent / 'requirements.txt').read_text()
    )
    # Like tabularize after a mise cache hit: no project .venv
    path = ':'.join(
        entry for entry in environ['PATH'].split(':') if entry != str(Path(sys.prefix) / 'bin')
    )
    env = {'MISE_TRUSTED_CONFIG_PATHS': str(tmp_path), 'PATH': path, 'TABR': tabr}
    output = check_output(['mise', 'fqdn'], cwd=tmp_path, env=env).decode().strip()
    assert output == fqdn
    if domain and tabr:
        env.update(GITHUB_REF_NAME='main', TABR='v2026.42.1')
        assert check_output(['mise', 'fqdn'], cwd=tmp_path, env=env).decode().strip() == domain
        env.update(GITHUB_HEAD_REF=tabr, GITHUB_REF_NAME='128/merge')
        assert check_output(['mise', 'fqdn'], cwd=tmp_path, env=env).decode().strip() == fqdn


# (5+ letter) line keepers


def write_mock_executable(path: Path, body: str) -> None:
    path.write_text(
        '#!/usr/bin/env bash\nset -o errexit -o nounset -o pipefail\n' + dedent(body).lstrip()
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@mark.parametrize('docker_files', ((), ('Dockerfile',), ('Dockerfile', 'compose.yaml')))
def test_build(tmp_path: Path, docker_files: tuple[str, ...]):
    calls = tmp_path / 'calls'
    environment = {'CALLS': str(calls), 'PATH': f'{tmp_path}:{environ["PATH"]}'}
    for executable in ('docker', 'uv'):
        write_mock_executable(
            tmp_path / executable,
            f"""
            printf '{executable} %s\\n' "$*" >> "$CALLS"
            if [[ {executable} == uv && ${{1-}} == build ]]; then
                mkdir dist
                touch dist/package-1.tar.gz dist/package-1.whl
            fi
            """,
        )
    for docker_file in docker_files:
        (tmp_path / docker_file).touch()

    check_call(
        ['/usr/bin/env', 'bash', '-c', verbatim_mise_task('build'), 'build', '--pull'],
        cwd=tmp_path,
        env=environment,
    )

    assert calls.read_text().splitlines() == [
        'uv build',
        'uv publish --dry-run dist/package-1.tar.gz dist/package-1.whl',
        'uv tool run twine check --strict dist/package-1.tar.gz dist/package-1.whl',
        f'uv tool run --directory dist --from {tmp_path}/dist/package-1.whl'
        ' python -c import measles',
        *(('docker compose --progress=plain build --pull',) if len(docker_files) == 2 else ()),
    ]


@mark.parametrize(
    ('environment', 'calls'),
    (('main', ['uv publish --trusted-publishing always']), ('some-cool-feature', [])),
)
def test_deploy(tmp_path: Path, environment: str, calls: list[str]):
    log = tmp_path / 'calls'
    write_mock_executable(tmp_path / 'uv', '''printf 'uv %s\\n' "$*" >> "$CALLS"''')
    check_call(
        ['/usr/bin/env', 'bash', '-c', verbatim_mise_task('deploy'), 'deploy', environment],
        cwd=tmp_path,
        env={'CALLS': str(log), 'PATH': f'{tmp_path}:{environ["PATH"]}'},
    )
    assert (log.read_text().splitlines() if log.exists() else []) == calls


@mark.parametrize(
    ('conas', 'arguments', 'calls'),
    (
        (
            ('wriggle',),
            ('init',),
            (
                'python -m helicopyter --format_with=tofu wriggle',
                'tofu -chdir=deploys/wriggle/terraform init',
            ),
        ),
        (
            ('wriggle',),
            ('init', 'main', '-upgrade'),
            (
                'python -m helicopyter --format_with=tofu wriggle',
                'tofu -chdir=deploys/wriggle/terraform init -upgrade',
                'tofu -chdir=deploys/wriggle/terraform workspace select -or-create main',
            ),
        ),
        (
            ('speedrun', 'wriggle'),
            ('init', 'speedrun', 'main'),
            (
                'python -m helicopyter --format_with=tofu speedrun',
                'tofu -chdir=deploys/speedrun/terraform init',
                'tofu -chdir=deploys/speedrun/terraform workspace select -or-create main',
            ),
        ),
        (
            ('wriggle',),
            ('apply', 'main', '-auto-approve'),
            (
                'python -m helicopyter --format_with=tofu wriggle',
                'tofu -chdir=deploys/wriggle/terraform init',
                'tofu -chdir=deploys/wriggle/terraform workspace select -or-create main',
                'tofu main -chdir=deploys/wriggle/terraform apply -auto-approve',
            ),
        ),
        (
            ('speedrun', 'wriggle'),
            ('plan', 'speedrun', 'some-cool-feature'),
            (
                'python -m helicopyter --format_with=tofu speedrun',
                'tofu -chdir=deploys/speedrun/terraform init',
                'tofu -chdir=deploys/speedrun/terraform workspace select -or-create'
                ' some-cool-feature',
                'tofu some-cool-feature -chdir=deploys/speedrun/terraform plan',
            ),
        ),
        (
            ('wriggle',),
            ('validate',),
            (
                'python -m helicopyter --format_with=tofu wriggle',
                'tofu -chdir=deploys/wriggle/terraform init',
                'tofu  -chdir=deploys/wriggle/terraform validate',
            ),
        ),
        (
            ('fqdn',),
            ('init', 'fqdn'),
            (
                'python -m helicopyter --format_with=tofu fqdn',
                'tofu -chdir=deploys/fqdn/terraform init',
            ),
        ),
        (
            ('wriggle',),
            ('show', 'wriggle', 'toolbump', '-json', 'retire.tfplan'),
            (
                'python -m helicopyter --format_with=tofu wriggle',
                'tofu -chdir=deploys/wriggle/terraform init',
                'tofu -chdir=deploys/wriggle/terraform workspace select -or-create toolbump',
                'tofu toolbump -chdir=deploys/wriggle/terraform show -json retire.tfplan',
            ),
        ),
        (('speedrun', 'wriggle'), ('init', 'main'), None),
        (('wriggle',), ('init', 'default'), None),
        (('wriggle',), ('apply',), None),
    ),
)
def test_tact(
    tmp_path: Path,
    conas: tuple[str, ...],
    arguments: tuple[str, ...],
    calls: tuple[str, ...] | None,
):
    for executable in ('python', 'tofu'):
        write_mock_executable(
            tmp_path / executable,
            f"""
            printf '{executable} %s%s\\n' "${{TF_WORKSPACE+$TF_WORKSPACE }}" "$*" | tee -a calls
            """,
        )
    write_mock_executable(tmp_path / 'mise', 'echo stub')
    for cona in conas:
        (tmp_path / 'deploys' / cona / 'terraform').mkdir(parents=True)
    command = ['/usr/bin/env', 'bash', '-c', verbatim_mise_task('tact'), 'tact', *arguments]
    environment = {'INSH_TF': 'tofu', 'PATH': f'{tmp_path}:{environ["PATH"]}'}

    if calls is None:
        with raises(CalledProcessError):
            check_call(command, cwd=tmp_path, env=environment)
        assert not (tmp_path / 'calls').exists()
    else:
        output = check_output(command, cwd=tmp_path, env=environment, text=True)
        assert tuple((tmp_path / 'calls').read_text().splitlines()) == calls
        assert output.splitlines() == [calls[1] if arguments[0] == 'init' else calls[-1]]


@mark.parametrize(
    ('git_output', 'output'),
    (
        ('bad path.py\\0', 'bad path.py\n'),
        ('bad\\tpath.py\\0', 'bad\tpath.py\n'),
        ('bad\\npath.py\\0', 'bad\npath.py\n'),
    ),
)
def test_no_field_separators(tmp_path: Path, git_output: str, output: str):
    task = replaced_mise_task('no-field-separators', {'git ls-files -z': f'printf "{git_output}"'})
    with raises(CalledProcessError) as error:
        check_output(['/usr/bin/env', 'bash', '-c', task], cwd=tmp_path, stderr=-1)
    assert error.value.returncode == 1
    assert error.value.output.decode().endswith(output)


def test_check_branch(tmp_path: Path):
    """Unlike tabr, this reads the branch of the dirty worktree every commit has."""
    # Arrange good name
    check_call(['git', 'init', '--quiet', '--initial-branch', 'good-name', str(tmp_path)])
    (tmp_path / 'dirty.py').write_text('dirty = 1\n')
    command = ['/usr/bin/env', 'bash', '-c', verbatim_mise_task('check-branch')]
    environment = {'GITHUB_HEAD_REF': '', 'PATH': environ['PATH']}

    # Act on good name
    check_output(command, cwd=tmp_path, env=environment, stderr=STDOUT)

    # Arrange bad name
    check_call(['git', '-C', str(tmp_path), 'switch', '--quiet', '--create', 'bad/name'])

    # Act on and assert bad name
    with raises(CalledProcessError) as error:
        check_output(command, cwd=tmp_path, env=environment, stderr=STDOUT)
    assert error.value.output == (
        b'Branch names must use lowercase letters and digits separated by single hyphens.\n'
    )

    check_output(
        command,
        cwd=tmp_path,
        env={**environment, 'GITHUB_REF_NAME': 'dispatch-branch'},
        stderr=STDOUT,
    )

    # Arrange bad head reference
    check_call(['git', '-C', str(tmp_path), 'switch', '--quiet', '--create', 'good-name'])
    environment['GITHUB_HEAD_REF'] = 'bad/name'

    # Act on and assert bad head reference
    with raises(CalledProcessError) as error:
        check_output(command, cwd=tmp_path, env=environment, stderr=STDOUT)
    assert error.value.output == (
        b'Branch names must use lowercase letters and digits separated by single hyphens.\n'
    )


@mark.parametrize(
    'head_ref', ('Bad-name', 'bad--name', 'bad.name', 'bad_name', 'bad$(touch pwned)')
)
def test_check_branch_rejects_weird_head_references(tmp_path: Path, head_ref: str):
    command = ['/usr/bin/env', 'bash', '-c', verbatim_mise_task('check-branch')]
    environment = {'GITHUB_HEAD_REF': head_ref, 'PATH': environ['PATH']}

    with raises(CalledProcessError):
        check_output(command, cwd=tmp_path, env=environment, stderr=STDOUT)
    assert not (tmp_path / 'pwned').exists()


def test_run_on_sources(tmp_path: Path):
    """Noglob keeps brace globs literal so git pathspecs reach nested sources; -I skips binaries."""
    # Arrange
    check_call(['git', 'init', '--quiet', str(tmp_path)])
    (tmp_path / 'top.py').write_text('top = 1\n')
    (tmp_path / 'speedrun').mkdir()
    (tmp_path / 'speedrun' / '__init__.py').write_text('nested = 1\n')
    (tmp_path / 'binary.py').write_bytes(b'PK\x03\x04\x00\n')
    check_call(['git', '-C', str(tmp_path), 'add', '--all'])
    command = [
        '/usr/bin/env',
        'bash',
        '-c',
        verbatim_mise_task('run-on-sources'),
        'run-on-sources',
        'echo',
        '*.py{,i}',
    ]
    environment = {'HOME': environ['HOME'], 'PATH': environ['PATH']}

    # Act on and assert unset excludes
    with raises(CalledProcessError) as error:
        check_output(command, cwd=tmp_path, env=environment, stderr=STDOUT)
    assert 'AUTOFORMAT_EXCLUDES' in error.value.output.decode()

    # Arrange empty excludes
    environment['AUTOFORMAT_EXCLUDES'] = ''

    # Act on and assert empty excludes
    assert set(
        check_output(command, cwd=tmp_path, env=environment, stderr=DEVNULL).decode().split()
    ) == {'speedrun/__init__.py', 'top.py'}

    # Arrange top-level excludes
    environment['AUTOFORMAT_EXCLUDES'] = '^top\\.py$'

    # Act on and assert top-level excludes
    assert set(
        check_output(command, cwd=tmp_path, env=environment, stderr=DEVNULL).decode().split()
    ) == {'speedrun/__init__.py'}


@mark.parametrize('week', (0, 9, 10, 34))
@mark.parametrize(('latest', 'release'), (('', 1), ('8', 9), ('9', 10)))
def test_release(tmp_path: Path, week: int, latest: str, release: int):
    calls = tmp_path / 'calls'
    environment = {
        'CALLS': str(calls),
        'LATEST': f'v2026.{week}.{latest}' if latest else '',
        'PATH': f'{tmp_path}:{environ["PATH"]}',
        'WEEK': str(week),
    }
    write_mock_executable(
        tmp_path / 'date',
        """
        [[ $* == '-u +v%Y.%-U.' ]]
        echo "v2026.$WEEK." # Sunday-based week number
        """,
    )
    write_mock_executable(tmp_path / 'gh', '''printf 'gh %s\n' "$*" >> "$CALLS"''')
    write_mock_executable(
        tmp_path / 'git',
        """
        if [[ $1 == fetch ]]; then
            printf 'git %s\n' "$*" >> "$CALLS"
        elif [[ $1 == rev-parse ]]; then
            echo 0123456789abcdef0123456789abcdef01234567
        elif [[ $1 == tag ]]; then
            printf 'git %s\n' "$*" >> "$CALLS"
            echo "$LATEST"
        fi
        """,
    )

    check_call(
        ['/usr/bin/env', 'bash', '-c', verbatim_mise_task('release')], cwd=tmp_path, env=environment
    )

    assert calls.read_text().splitlines() == [
        'git fetch --tags',
        f'git tag --list v2026.{week}.* --sort=-version:refname',
        f'gh release create v2026.{week}.{release} --generate-notes'
        ' --target=0123456789abcdef0123456789abcdef01234567',
        'git fetch --tags',
    ]


# Line changers


@fixture
def gitignore_request(monkeypatch: MonkeyPatch) -> SimpleNamespace:
    captured_request = SimpleNamespace(request=None)

    def inner(url: str) -> BytesIO:
        if captured_request.request is not None:
            fail('urlopen called twice')
        captured_request.request = url
        return BytesIO(b'/site\n')

    monkeypatch.setattr(measles, 'urlopen', inner)
    return captured_request


def test_gitignore_no_sed_substitution(gitignore_request: SimpleNamespace):
    assert (
        measles.gitignore('Python') == '# Python=c9490a532095e6a3836919652bd5b05851b9df60\n/site\n'
    )
    assert (
        gitignore_request.request
        == 'https://raw.githubusercontent.com/github/gitignore/main/Python.gitignore'
    )


@mark.usefixtures('gitignore_request')
def test_gitignore_sed_substitution(monkeypatch: MonkeyPatch, tmp_path: Path):
    (tmp_path / '.gitignore.sed').write_text('s,^/site$,/site/ton/,\n')
    monkeypatch.chdir(tmp_path)

    assert measles.gitignore('Python').endswith('\n/site/ton/\n')


def raise_http_error(_: Any) -> Any:
    raise HTTPError(
        'https://raw.githubusercontent.com/github/gitignore/main/Python.gitignore',
        429,
        'Too Many Requests',
        None,  # pyrefly: ignore[bad-argument-type]
        None,
    )


def test_gitignore_fallback_on_http_error(monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]):
    existing_gitignore = '# header\n# hashes\n# Node=01d\n# Python=f00d\n# Logs\nlogs\n'

    def inner(path: Path) -> str:
        if path.name == '.gitignore':
            return existing_gitignore
        raise AssertionError(path)

    monkeypatch.setattr(measles.Path, 'read_text', inner)
    monkeypatch.setattr(measles, 'stderr', sys.stderr)
    monkeypatch.setattr(measles, 'urlopen', raise_http_error)

    result = measles.gitignore('Node,Python')
    captured = capsys.readouterr()

    assert result == '# Node=01d\n# Python=f00d\n# Logs\nlogs\n'
    assert captured.err == (
        'Warning: skipping .gitignore update after GitHub fetch failed: '
        'HTTP 429 Too Many Requests\n'
    )


def test_typos():
    input_path = Path('wxperiment-\xb5.yml')  # noqa: RUF100  # noqa: typos
    output_path = Path('experiment-\u03bc.yaml')
    try:
        input_path.write_text('wxperiment:\n  - \xb5\n  yml\n')  # noqa: RUF100  # noqa: typos
        check_output(
            ['mise', 'typos', str(input_path)],
            env={'AUTOFORMAT_EXCLUDES': '', 'HOME': environ['HOME'], 'PATH': environ['PATH']},
        )
        assert output_path.read_text() == 'experiment:\n  - \u03bc\n  yaml\n'
    finally:
        input_path.unlink(missing_ok=True)
        output_path.unlink(missing_ok=True)


def test_python_version():
    template = Path(__file__).parent / '{{cookiecutter.dot}}'
    context = {'CONA': 'speedrun', 'cookiecutter': SimpleNamespace(python_version='3.13')}
    environment = Environment(autoescape=False)  # noqa: S701
    assert "requires-python = '>=3.13'" in environment.from_string(
        (template / 'pyproject.j2.toml').read_text().split('dependencies = [', 1)[0]
    ).render(context)
    assert "target-version = 'py313'" in environment.from_string(
        (template / '.biobuddies' / 'ruff.j2.toml').read_text()
    ).render(context)
    assert '--python-version 3.13' in environment.from_string(
        (template / '.config' / 'mise.j2.toml').read_text()
    ).render({**context, 'cookiecutter': SimpleNamespace(languages='', python_version='3.13')})


@mark.parametrize(
    ('languages', 'has_rust'),
    (('Node,Python', False), ('Node,Python,Rust', True), ('node,python,rust', True)),
)
def test_rust_tool(languages: str, has_rust: bool):
    assert (
        "rust = 'stable'"
        in Environment(autoescape=False)  # noqa: S701
        .from_string(
            (Path(__file__).parent / '{{cookiecutter.dot}}' / '.config' / 'mise.j2.toml')
            .read_text()
            .split('[tools]\n', 1)[1]
        )
        .render(cookiecutter=SimpleNamespace(languages=languages))
    ) == has_rust


@mark.parametrize('terraform', (False, True), ids=('measles', 'terraform-template'))
def test_mise_postinstall_is_posix(terraform: bool):
    root = Path(__file__).parent
    if terraform:
        template = (root / '{{cookiecutter.dot}}/.config/mise.j2.toml').read_text()
        environment = Environment(autoescape=False)  # noqa: S701 shell task template
        config = environment.from_string(template).render(
            CONA='speedrun',
            cookiecutter={'languages': 'Python,Terraform', 'python_version': '3.12'},
        )
    else:
        config = (root / '.config/mise.toml').read_text()
    hook = tomllib.loads(config)['hooks']['postinstall']
    run(['shellcheck', '--shell=sh', '-'], check=True, input=hook, text=True)


def test_post_gen_project_bash(tmp_path: Path):
    hook = (
        Environment(autoescape=False)  # noqa: S701
        .from_string((Path(__file__).parent / 'hooks' / 'post_gen_project.j2.bash').read_text())
        .render(
            CONA='speedrun',
            ORGN='biobuddies',
            cookiecutter=SimpleNamespace(publish_to_pypi=False),
            has_django=True,
        )
    )
    (tmp_path / '.github').mkdir()
    (tmp_path / 'CONTRIBUTING.md').write_text('')
    (tmp_path / 'pypi_compatible_build.py').write_text('')
    write_mock_executable(
        tmp_path / 'uv',
        """
            mkdir -p config
            touch manage.py
            echo "SECRET_KEY = 'django-insecure-test-key'" > config/settings.py
        """,
    )
    (tmp_path / 'run-post-gen.bash').write_text(hook)
    assert check_output(
        ['/usr/bin/env', 'bash', 'run-post-gen.bash'],
        cwd=tmp_path,
        env={'PATH': f'{tmp_path}:{environ["PATH"]}'},
        stderr=STDOUT,
    ).decode().splitlines()[0] == (
        '+ : CONA=speedrun ORGN=biobuddies '
        'template=hooks/post_gen_project.j2.bash via=run-post-gen.bash'
    )
    assert (tmp_path / 'manage.py').exists()
    assert (tmp_path / 'config' / 'settings.py').read_text() == (
        "SECRET_KEY = 'django-insecure-test-key'  # noqa: S105, typos\n"
    )
    assert not (tmp_path / 'config' / 'settings.py.bak').exists()
    assert not (tmp_path / 'pypi_compatible_build.py').exists()

    for link, target in (
        ('AGENTS.md', 'CONTRIBUTING.md'),
        ('CLAUDE.md', 'CONTRIBUTING.md'),
        ('.github/copilot-instructions.md', '../CONTRIBUTING.md'),
    ):
        assert (tmp_path / link).is_symlink()
        assert (tmp_path / link).readlink() == Path(target)


def test_end_of_file_fixer():
    test_path = Path('test.sed')
    try:
        test_path.write_text('s/old/new/\n\n')
        with TemporaryDirectory() as tmpdir:
            mock_git = Path(tmpdir) / 'git'
            mock_git.write_text(f'#!/usr/bin/env bash\necho {test_path}\n')
            mock_git.chmod(mock_git.stat().st_mode | stat.S_IEXEC)
            with raises(CalledProcessError):
                check_output(
                    ['mise', 'end-of-file-fixer'],
                    env={
                        'AUTOFORMAT_EXCLUDES': '',
                        'HOME': environ['HOME'],
                        'PATH': f'{tmpdir}:{environ["PATH"]}',
                    },
                )
        assert test_path.read_text() == 's/old/new/\n'
    finally:
        test_path.unlink(missing_ok=True)
