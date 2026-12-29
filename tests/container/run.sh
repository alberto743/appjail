#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Documentation and static checks in a rootless podman container: the repository is mounted read-only and the container
# has no network, except for `serve`, which can also write site/ and .cache/ and publishes
# 127.0.0.1:$PORT (default 62080: above the range Linux hands out to outgoing connections, 32768-60999 by default).
# Nothing here runs appjail or a jail; docs/develop/testing.md#the-tooling-container describes it.
#   run.sh image   build the image (needs network: the base image, the apt packages, and the requirements of
#                  .github/requirements-docs.txt and .github/requirements-ruff.txt)
#   run.sh build   zensical build --strict --clean; the site lands in ./site (ignored by git)
#   run.sh serve   zensical serve with live reload at http://127.0.0.1:$PORT (PORT=62080 unless set)
#   run.sh check   ruff, reuse lint and the tests that need no jail (lint, reuse, docs, the CI scripts)
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
img=localhost/appjail-tools
cmd=${1:-}
port=${PORT:-62080}
case $port in *[!0-9]*|"") echo "PORT must be a number" >&2; exit 2 ;; esac
[ "$port" -ge 1024 ] && [ "$port" -le 65535 ] || { echo "PORT must be between 1024 and 65535" >&2; exit 2; }
# zensical writes its cache next to the sources: work on a copy in a tmpfs (without the
# guests' vm/ directory), so the mounted repository stays read-only
# (a directory of the user's own inside the tmpfs, which belongs to root: git refuses a worktree of someone else)
prep='mkdir /work/src && cd /src && tar --anchored --exclude=vm -cf - $(ls -A) | tar -C /work/src -xf - && cd /work/src'
run() { podman run --rm --userns=keep-id --security-opt=no-new-privileges --cap-drop=all \
	--tmpfs /tmp/home:rw,mode=1777 --tmpfs /work:rw,exec,mode=1777 -v "$root:/src:ro" "$@"; }
case "$cmd" in
image) exec podman build -t "$img" -f "$root/tests/container/Containerfile" "$root" ;;
build) rm -rf "$root/site"; mkdir -p "$root/site"
	run --network=none -v "$root/site:/out:rw" "$img" sh -c "$prep && zensical build --strict --clean && cp -r site/. /out/"
	echo "site: site/index.html" ;;
# serve reads the live sources through the read-only mount; zensical writes only site/ and .cache/, both ignored by git
serve) mkdir -p "$root/site" "$root/.cache"
	podman run --rm -it --userns=keep-id --security-opt=no-new-privileges --cap-drop=all --tmpfs /tmp/home:rw,mode=1777 \
		-p "127.0.0.1:$port:8000" -v "$root:/src:ro" -v "$root/site:/src/site:rw" -v "$root/.cache:/src/.cache:rw" \
		"$img" zensical serve -a 0.0.0.0:8000
	;;
check) run --network=none "$img" sh -c "$prep && rm -rf site .cache && "'ruff check --no-cache src tests .claude/hooks && reuse lint -q &&
	/usr/bin/python3 -m pytest -q -p no:cacheprovider tests/test_lint.py tests/test_reuse.py tests/test_docs.py \
	tests/test_check_platforms.py tests/test_bump_tools.py tests/test_commit_hygiene.py tests/test_release_notes.py' ;;
*) echo "usage: $0 image|build|serve|check" >&2; exit 2 ;;
esac
