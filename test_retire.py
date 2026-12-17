from pathlib import Path
from tomllib import loads

from jinja2 import Environment
from pytest import mark

from measles import hash_jinja


@mark.parametrize('domain', ('', 'cona.example.com/docs/'))
def test_retire_workflow(domain: str):
    path = Path('{{cookiecutter.dot}}/.github/workflows/act.hj.yaml')
    env = Environment(**hash_jinja)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': domain, 'languages': 'Terraform'}
    assert 'schedule:' not in template.render(cookiecutter={**context, 'languages': 'Python'})
    workflow = template.render(cookiecutter=context)
    assert 'schedule:' in workflow
    assert 'mise tact workspace "$(mise cona)" main list -no-color' in workflow
    assert 'mise retire "${args[@]}"' in workflow
    assert workflow.count('concurrency: deploy-') == 2


@mark.parametrize('domain', ('', 'cona.example.com/docs/'))
def test_retire_task(domain: str):
    path = Path('{{cookiecutter.dot}}/.config/mise.j2.toml')
    env = Environment(autoescape=False)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': domain, 'languages': 'Python,Terraform'}
    config = template.render(cookiecutter=context, ORGN='org', CONA='cona')
    task = loads(config)['tasks']['retire']
    assert task['run'] == 'python -m helicopyter.retire "$@"'
    assert task['env'] == {'CONA': 'cona', 'ORGN': 'org', 'UQDN': domain}
    assert '[tasks.retire]' not in template.render(cookiecutter={**context, 'languages': 'Python'})
