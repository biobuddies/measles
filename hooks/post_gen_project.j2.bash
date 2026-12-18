#!/bin/bash
# shellcheck disable=1054,1056,1072,1073,1083
set -o errexit -o nounset -o pipefail -o xtrace
: CONA={{ CONA }} ORGN={{ ORGN }} template=hooks/post_gen_project.j2.bash via="$0"
# shellcheck disable=SC1009
{% if has_django %}
[[ -f manage.py ]] || uv tool run --from django django-admin startproject config .
sed -i.bak "/^SECRET_KEY = /{ /# noqa/! s/$/  # noqa: S105, typos/; }" config/settings.py
rm config/settings.py.bak
{% endif %}
{% if cookiecutter.publish_to_pypi %}
module='{{ CONA|replace("-", "_") }}'
mkdir -p "$module"
[[ ! -f $module.py || -e $module/__init__.py ]] || mv "$module"{.py,/__init__.py}
touch "$module/py.typed"
{% else %}
rm -f MANIFEST.in pypi_compatible_build.py
{% endif %}
{% if 'terraform' not in cookiecutter.languages | lower %}
rm -f .github/workflows/replan.yaml
{% endif %}
# https://developers.openai.com/codex/guides/agents-md
# https://forgecode.dev/docs/custom-rules/
ln -sf CONTRIBUTING.md AGENTS.md
# https://code.claude.com/docs/en/best-practices#write-an-effective-claude-md
ln -sf CONTRIBUTING.md CLAUDE.md
ln -sf ../CONTRIBUTING.md .github/copilot-instructions.md
# Supporting multiple files:
# https://code.visualstudio.com/docs/copilot/customization/custom-instructions
# https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions
# https://zed.dev/docs/ai/rules
