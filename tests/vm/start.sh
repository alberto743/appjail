#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Boot a test guest (GUEST, see guest.sh) with KVM and user-mode networking; ssh listens on 127.0.0.1 at the port guest.sh
# gives. The images are in ../../vm; nothing here touches the host outside this directory.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/guest.sh"
exec qemu-system-x86_64 \
	-enable-kvm -cpu host -smp 4 -m "$mem_mib" \
	-drive file="$run/disk.qcow2",if=virtio \
	-drive file="$run/seed.iso",if=virtio,format=raw,readonly=on \
	-nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:$port-:22 \
	-device virtio-gpu-pci \
	-display none -serial file:"$run/console.log" \
	-pidfile "$run/qemu.pid" -daemonize
