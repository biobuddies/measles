from os import environ
from pathlib import Path
from shutil import copy
from subprocess import check_call


def test_workspace_setup(tmp_path: Path):
    repository = tmp_path / 'measles'
    check_call(['git', 'init', '--initial-branch=main', repository])
    (repository / '.config').mkdir()
    setup = repository / '.config/setup.bash'
    copy('.config/setup.bash', setup)
    setup.chmod(0o644)
    instructions = copy('CONTRIBUTING.md', repository)
    (repository / 'AGENTS.md').symlink_to('CONTRIBUTING.md')
    home = tmp_path / 'home'
    tools = home / '.local/bin'
    tools.mkdir(parents=True)
    (tools / 'mise').symlink_to('/bin/true')
    environment = {'HOME': str(home), 'PATH': environ['PATH'], 'TMPDIR': str(tmp_path)}

    section = Path('README.md').read_text().split('### Codex Cloud')[1]
    codex = section.split('```bash')[1].split('```')[0]
    workspace = tmp_path / 'AGENTS.md'
    check_call(['sh', '-c', codex], cwd=repository, env=environment)
    assert not workspace.is_symlink()
    check_call(['sh', '-c', codex], cwd=tmp_path, env=environment)
    assert workspace.samefile(instructions)
    assert (home / 'code/measles').samefile(repository)

    log = tmp_path / 'setup.log'
    assert ' caller=.config/setup.bash ' in log.read_text()
    (repository / '.codex').mkdir()
    copy('.codex/setup.sh', repository / '.codex')
    check_call(['bash', '.codex/setup.sh'], cwd=repository, env=environment)
    assert ' caller=.codex/setup.sh ' in log.read_text()

    (repository / '.claude/hooks').mkdir(parents=True)
    copy('.claude/hooks/session-start.sh', repository / '.claude/hooks')
    settings = copy('.claude/settings.json', repository / '.claude')
    environment.update(CLAUDE_CODE_REMOTE='true', CLAUDE_PROJECT_DIR=str(repository))
    hook = 'measles/.claude/hooks/session-start.sh'
    check_call(['bash', hook], cwd=tmp_path, env=environment)
    assert f' caller={hook} ' in log.read_text()
    assert (home / '.claude/settings.json').samefile(settings)
    assert (tmp_path / '.claude/settings.json').samefile(settings)
