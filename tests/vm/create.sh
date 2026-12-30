#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Create the appjail test guest from scratch (works on any machine with qemu, KVM,
# cloud-localds and curl). Safe to re-run: existing files are kept unless --force.
#
# Host packages (Debian 13): qemu-system-x86 qemu-utils cloud-image-utils
# Downloads one binary per guest: GUEST=debian (default) the Debian 13 cloud image (~340 MB), GUEST=ubuntu the Ubuntu 26.04
# cloud image (~860 MB), GUEST=fedora the Fedora 45 cloud image (~580 MB). The checksum is verified against the distribution's
# own SHA512SUMS / SHA256SUMS / CHECKSUM file (fetched over TLS) before use. Run it only when you agree to that download.
#
# Env: GUEST, VM_DIR (default <project>/vm), PACKAGES (guest packages, default tests/vm/packages.txt without the kernel line;
# provision.sh installs the kernel).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/guest.sh"
packages=${PACKAGES:-$("$here/packages.sh" | grep -v '^linux-image\|^kernel$' | tr '\n' ' ' | sed 's/ $//')}
force=0; [ "${1:-}" = --force ] && force=1

mkdir -p "$dl" "$vm/run"

# a guest and its variants share the image and test-guests.sh creates them side by side: one downloads, the others wait
exec 9>"$dl/.lock"
flock -w 4500 9 || { echo "another create.sh has held $dl/.lock for 75 minutes" >&2; exit 1; }  # longer than its two downloads may take
if [ ! -f "$dl/$img" ]; then  # downloaded aside: a file of that name is trusted by the next run, so only a verified one gets it
	rm -rf "$dl/part"  # what a failed run left; the lock is held
	mkdir -p "$dl/part"
	curl -fsSL --connect-timeout 30 --max-time 120 -o "$dl/part/$sums" "$base_url/$sums"
	curl -fsSL --connect-timeout 30 --speed-limit 10240 --speed-time 60 --max-time 3600 -o "$dl/part/$img" "$base_url/$img"  # a stalled one ends after a minute
	(cd "$dl/part" && grep "[ *(]$img[) ]\|[ *(]$img\$" "$sums" | "$sumtool" -c -)  # "hash  file" or the BSD style "SHA256 (file) = hash"
	mv -f "$dl/part/$sums" "$dl/part/$img" "$dl/"
	rmdir "$dl/part"
fi
exec 9>&-

if [ "$force" = 1 ] || [ ! -f "$vm/run/disk.qcow2" ]; then
	rm -f "$vm/run/disk.qcow2" "$vm/run/seed.iso" "$vm/run/known_hosts" "$vm/run/console.log"
	qemu-img create -q -f qcow2 -F qcow2 -b "$(cd "$dl" && pwd)/$img" "$vm/run/disk.qcow2" 20G
	[ -f "$vm/run/id_appjail" ] || ssh-keygen -q -t ed25519 -N '' -C "appjail-$GUEST" -f "$vm/run/id_appjail"
	sed -e "s|@SSH_PUBKEY@|$(cat "$vm/run/id_appjail.pub")|" -e "s|@PACKAGES@|$(echo "$packages" | sed 's/ /, /g')|" \
		-e "s|@HOSTNAME@|appjail-$GUEST|" "$here/user-data.tmpl" > "$vm/run/user-data"
	printf 'instance-id: appjail-%s-%s\nlocal-hostname: appjail-%s\n' "$GUEST" "$(date +%s)" "$GUEST" > "$vm/run/meta-data"
	cloud-localds "$vm/run/seed.iso" "$vm/run/user-data" "$vm/run/meta-data"
fi
echo "guest $GUEST ready: run tests/vm/start.sh, wait for cloud-init (tests/vm/ssh.sh 'sudo cloud-init status --wait'), then tests/vm/provision.sh; or tests/vm/test-guests.sh $GUEST, which does all three"
