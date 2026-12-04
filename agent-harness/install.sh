#!/usr/bin/env bash
# Installs the harness in its own environment.
#
# WHY ITS OWN ENVIRONMENT
#   The harness is a separate package with its own dependency (click) and its
#   own test stack (pytest). The project's own environment must not grow
#   either of them:
#
#   * `core/code_checks.py` chooses the project's test command by asking
#     whether the project's interpreter has pytest. With pytest in the
#     project's venv it would choose pytest for the project's own script
#     suites — which pytest does not see — and the coding agent would report
#     "no tests ran" as a pass. (Measured: it did exactly that, and
#     `core/_code_checks_tests.py` failed because of it.)
#
#   * the app's dependencies come from `requirements.txt` and nowhere else.
#
# So the harness lives in `agent-harness/.venv`, and the project's venv stays
# exactly as it was.
#
#   bash agent-harness/install.sh

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${HERE}/.venv"
PYTHON_VERSION="3.13"

if [[ ! -x "${VENV}/bin/python" ]]; then
    uv venv --seed --python "${PYTHON_VERSION}" "${VENV}"
fi

"${VENV}/bin/python" -m pip install -q -e "${HERE}"
"${VENV}/bin/python" -m pip install -q pytest

# The command on the PATH of every process: ~/.local/bin is where the
# project's own installer puts `j4rv15`, and it is in the PATH of the login
# shells, of the non-interactive ones and of the agents that are already
# running. A symlink and not a copy: the venv is the one thing that changes.
ln -sfn "${VENV}/bin/cli-anything-j4rv15" "${HOME}/.local/bin/cli-anything-j4rv15"

echo "harness instalado: ${VENV}/bin/cli-anything-j4rv15"
echo "no PATH:           ${HOME}/.local/bin/cli-anything-j4rv15"
"${VENV}/bin/cli-anything-j4rv15" --version

cat <<'NOTE'

Para correr os testes:

    cd agent-harness
    CLI_ANYTHING_FORCE_INSTALLED=1 .venv/bin/python -m pytest cli_anything/j4rv15/tests -v

O comando `cli-anything-j4rv15` já está em ~/.local/bin, que está no PATH de
todo o processo — inclusive dos agentes que já estavam a correr.
NOTE
