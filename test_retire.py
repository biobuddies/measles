from datetime import UTC, datetime
from json import dumps
from pathlib import Path
from subprocess import CalledProcessError
from unittest.mock import patch

from jinja2 import Environment
from pytest import MonkeyPatch, fixture, raises

from measles import hash_jinja, retire


@fixture(autouse=True)
def preview(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv('RETIRE_REPO', 'org/cona')
    monkeypatch.setenv('RETIRE_DOMAIN', 'cona.example.com/docs/')


def test_candidates():
    old = '2020-01-01T00:00:00Z'
    now = datetime.now(UTC).isoformat()
    names = [
        'main',
        'prod',
        'flan',
        'branch',
        'tag',
        'open',
        'building',
        'permanent',
        'production',
        'changed',
        'new',
        'foreign',
    ]
    pulls = [
        {
            'head': {'ref': name, 'sha': 'abc', 'repo': {'full_name': 'org/cona'}},
            'state': 'open' if name in {'open', 'building', 'new', 'permanent'} else 'closed',
        }
        for name in names
    ]
    pulls[-1]['head']['repo']['full_name'] = 'fork/site'
    deployments = [
        {
            'id': index,
            'environment': name,
            'ref': name,
            'sha': 'abc',
            'created_at': now if name == 'new' else old,
            'production_environment': name == 'production',
            'performed_via_github_app': {'slug': 'github-actions'},
        }
        for index, name in enumerate(names)
    ]
    deployments.append({**deployments[-3], 'id': 99, 'sha': 'def'})
    branches = [
        {
            'name': name,
            'protected': name == 'permanent',
            'commit': {'sha': 'def' if name == 'building' else 'abc'},
        }
        for name in ('branch', 'open', 'building', 'new', 'permanent')
    ]
    responses = [[{'name': 'tag'}], branches, pulls, deployments]
    with patch.object(retire, 'github', autospec=True, side_effect=responses):
        assert retire.candidates() == {'flan': 2, 'open': 5}


def test_retire():
    route = {
        'mode': 'managed',
        'address': 'cloudflare_workers_route.this',
        'change': {
            'actions': ['delete'],
            'before': {'script': 'cona-flan', 'pattern': 'cona-flan.example.com/docs/*'},
        },
    }
    plan = dumps({'resource_changes': [route]})
    with (
        patch.object(retire, 'tofu', autospec=True) as tofu,
        patch.object(retire, 'check_output', autospec=True) as post,
        patch.object(retire, 'candidates', autospec=True) as candidates,
    ):
        tofu.return_value = plan
        retire.retire('flan', 2, dry_run=True)
        assert [call.args[0] for call in tofu.call_args_list] == ['plan', 'show']
        candidates.return_value = {}
        with raises(ValueError, match='changed'):
            retire.retire('flan', 2, dry_run=False)
        candidates.return_value = {'flan': 2}
        tofu.side_effect = ['', plan, CalledProcessError(1, 'apply')]
        with raises(CalledProcessError):
            retire.retire('flan', 2, dry_run=False)
        post.assert_not_called()
        assert all(call.args[0] != 'workspace' for call in tofu.call_args_list)
        tofu.side_effect = None
        retire.retire('flan', 2, dry_run=False)
        saved, show, apply, delete = tofu.call_args_list[-4:]
        assert saved.args[-1] == f'-out={show.args[-1]}'
        assert apply.args == ('apply', '-input=false', show.args[-1])
        assert delete.args == ('workspace', 'delete', 'flan')
        assert 'repos/org/cona/deployments/2/statuses' in post.call_args.args[0]

    with raises(ValueError, match='Unexpected'):
        retire.validate({'resource_changes': [route]}, 'other')
    dns = {**route, 'address': 'cloudflare_dns_record.this'}
    with raises(ValueError, match='dns_record'):
        retire.validate({'resource_changes': [route, dns]}, 'flan')


def test_retire_workflow():
    path = Path('{{cookiecutter.dot}}/.github/workflows/act.hj.yaml')
    env = Environment(**hash_jinja)  # noqa: S701
    template = env.from_string(path.read_text())
    context = {'domain_name': 'example.com/', 'languages': 'Terraform'}
    for override in ({'domain_name': ''}, {'languages': 'Python'}):
        assert 'schedule:' not in template.render(cookiecutter={**context, **override})
    workflow = template.render(cookiecutter=context)
    assert 'schedule:' in workflow
    assert 'mise retire --list' in workflow
    assert workflow.count('concurrency: deploy-') == 2
