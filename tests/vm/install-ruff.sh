#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Install the pinned ruff from PyPI into /usr/local (needs sudo and python3-pip): Debian 13 and Ubuntu 26.04 have no ruff
# package, and Fedora's is another release. Only for development: tests/test_lint.py skips without it.
# Used by provision.sh, which runs this script in the guest over ssh, and by the CI workflow.
set -eu
# The version is the one in .github/requirements-ruff.txt, which Dependabot keeps current: provision.sh passes the
# requirement as the argument; CI runs the script from the checkout, and it reads the file.
spec=${1:-$(grep '^ruff==' "$(dirname "$0")/../../.github/requirements-ruff.txt")}
sudo env PIP_BREAK_SYSTEM_PACKAGES=1 python3 -m pip install -q --no-input "$spec"
ruff --version
