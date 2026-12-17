from pathlib import Path
from tomllib import loads

from jinja2 import Environment

from measles import hash_jinja


def test_retire_workflow():
    path = Path('{{cookiecutter.dot}}/.github/workflows/act.hj.yaml')
    env = Environment(**hash_jinja)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': 'example.com/', 'languages': 'Terraform'}
    for override in ({'domain_name': ''}, {'languages': 'Python'}):
        assert 'schedule:' not in template.render(cookiecutter={**context, **override})
    workflow = template.render(cookiecutter=context)
    assert 'schedule:' in workflow
    assert 'workspace list -no-color' in workflow
    assert 'TF_WORKSPACE: main' in workflow
    assert 'mise retire "${args[@]}"' in workflow
    assert workflow.count('concurrency: deploy-') == 2


def test_retire_task():
    path = Path('{{cookiecutter.dot}}/.config/mise.j2.toml')
    env = Environment(autoescape=False)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': 'cona.example.com/', 'languages': 'Python,Terraform'}
    config = template.render(cookiecutter=context, ORGN='org', CONA='cona')
    task = loads(config)['tasks']['retire']
    assert task['run'] == 'python -m helicopyter.retire "$@"'
    assert task['env'] == {'CONA': 'cona', 'ORGN': 'org', 'RETIRE_DOMAIN': 'cona.example.com/'}
    for override in ({'domain_name': ''}, {'languages': 'Python'}):
        assert '[tasks.retire]' not in template.render(cookiecutter={**context, **override})
