from pathlib import Path
from tomllib import loads

from jinja2 import Environment
from pytest import mark

from measles import hash_jinja


@mark.parametrize('domain', ('', 'speedrun.example.com/docs/'))
def test_retire_workflow(domain: str):
    path = Path('{{cookiecutter.dot}}/.github/workflows/act.hj.yaml')
    env = Environment(**hash_jinja)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': domain, 'languages': 'Terraform'}
    assert 'schedule:' not in template.render(cookiecutter={**context, 'languages': 'Python'})
    workflow = template.render(cookiecutter=context)
    assert 'schedule:' in workflow
    assert 'discover:' not in workflow
    assert 'matrix:' not in workflow
    assert "mise retire ${{ inputs.dry_run && '--dry-run' || '' }}" in workflow


@mark.parametrize('domain', ('', 'speedrun.example.com/docs/'))
def test_retire_task(domain: str):
    path = Path('{{cookiecutter.dot}}/.config/mise.j2.toml')
    env = Environment(autoescape=False)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': domain, 'languages': 'Python,Terraform'}
    config = template.render(cookiecutter=context, ORGN='biobuddies', CONA='speedrun')
    task = loads(config)['tasks']['retire']
    assert task['run'] == 'python -m helicopyter.retire "$@"'
    assert task['env'] == {'CONA': 'speedrun', 'ORGN': 'biobuddies', 'UQDN': domain}
    assert '[tasks.retire]' not in template.render(cookiecutter={**context, 'languages': 'Python'})
