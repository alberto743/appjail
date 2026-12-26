#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Copy files made in the guest back to the host (GUEST=debian|ubuntu|fedora):
#   tests/vm/fetch.sh drawn                 src/appjail/gui/drawn.zip, from the guest's ~/appjail
#   tests/vm/fetch.sh shots GUESTDIR HOSTDIR  the PNG files directly in GUESTDIR (screenshots) into HOSTDIR
#   tests/vm/fetch.sh results NAME.json     a results file of tests/compositors/ into docs/compositor-assessment
#                                           (GUEST may be a *-compositors guest)
# The guest runs untrusted AppImages, so nothing from it is unpacked here: each file is read with `cat` over ssh into a
# name this script checked (letters, digits, '.', '_', '-'; no path), in a directory that already exists, and only
# replaces the old file once it was read whole and looks like what it should be.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
MAX=20000000  # bytes; far above a screenshot or the archive

fetch() {  # fetch GUESTPATH HOSTFILE MAGIC
	tmp="$2.fetch"
	rm -f "$tmp"
	"$here/ssh.sh" "f=$1; test -f \"\$f\" && test ! -L \"\$f\" && head -c $((MAX + 1)) \"\$f\"" > "$tmp" || { rm -f "$tmp"; echo "cannot read $1 in the guest" >&2; exit 1; }
	if [ "$(wc -c < "$tmp")" -gt "$MAX" ]; then  # cut short: not the whole file
		rm -f "$tmp"
		echo "$1 is larger than $MAX bytes" >&2
		exit 1
	fi
	if [ "$(head -c 4 "$tmp" | od -An -tx1 | tr -d ' \n')" != "$3" ]; then
		rm -f "$tmp"
		echo "$1 is not the file expected" >&2
		exit 1
	fi
	mv -f "$tmp" "$2"
	echo "$2"
}

case ${1:-} in
drawn)
	fetch '~/appjail/src/appjail/gui/drawn.zip' "$root/src/appjail/gui/drawn.zip" 504b0304 ;;
results)  # a results file of tests/compositors/, written with --out into the guest's docs/compositor-assessment
	[ $# -eq 2 ] || { echo "usage: $0 results NAME.json" >&2; exit 2; }
	case $2 in *[!a-z0-9.-]*|.*|*[!n]) echo "NAME: lower-case letters, digits, '.' and '-', ending in .json" >&2; exit 2 ;; esac
	case $2 in *.json) ;; *) echo "NAME must end in .json" >&2; exit 2 ;; esac
	fetch "~/appjail/docs/compositor-assessment/$2" "$root/docs/compositor-assessment/$2" 7b0a2022 ;;
shots)
	[ $# -eq 3 ] || { echo "usage: $0 shots GUESTDIR HOSTDIR" >&2; exit 2; }
	case $2 in -*|*[!A-Za-z0-9/._~-]*) echo "GUESTDIR: letters, digits and / . _ ~ - only, and no - first (find would read an option)" >&2; exit 2 ;; esac
	[ -d "$3" ] && [ ! -L "$3" ] || { echo "$3 is not a directory" >&2; exit 2; }
	names=$("$here/ssh.sh" "find $2 -maxdepth 1 -type f -name '*.png' -printf '%f\n'")  # regular files: no links
	set -f
	IFS='
'
	for name in $names; do
		case $name in
		*[!A-Za-z0-9._-]*|.*) ;;  # not a plain name: left in the guest
		*.png) fetch "$2/$name" "$3/$name" 89504e47 ;;
		esac
	done ;;
*)
	echo "usage: $0 drawn | shots GUESTDIR HOSTDIR | results NAME.json" >&2
	exit 2 ;;
esac
