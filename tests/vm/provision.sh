#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Bring a running guest to the state the tests expect. Idempotent. In order:
#   1. install the packages (packages.sh) and the pinned ruff (install-ruff.sh);
#   2. on Ubuntu, allow unprivileged user namespaces; on debian-pulse, make PulseAudio the host's sound server;
#   3. add the test user to the video and render groups (access to /dev/dri);
#   4. replace the cloud kernel, which has no DRM, with the regular one (Debian and Ubuntu; Fedora's has it);
#   5. reboot when the kernel or the groups changed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/guest.sh"
ssh_() { "$here/ssh.sh" "$@"; }
# run in the guest; it waits for the lock, which the distribution's own unattended upgrades may hold
apt='sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600'
stamp=$(provision_stamp)  # of the files as read now: one that changes meanwhile makes test-guests.sh provision again
pk="$("$here/packages.sh" | grep -v '^linux-image\|^kernel$' | tr '\n' ' ') $kernel_pkg"

# -- packages ----------------------------------------------------------------------------------------------------------

case $GUEST in debian-compositors|ubuntu-compositors)
	# the GNOME stack recommends plymouth, whose initramfs hook fails in a VM and leaves the kernel unconfigured:
	# a hook that does nothing takes its place
	ssh_ 'set -e
		hook=/etc/initramfs-tools/hooks/plymouth
		sudo mkdir -p /etc/initramfs-tools/hooks
		printf "#!/bin/sh\n[ \"\$1\" = prereqs ] && echo\nexit 0\n" | sudo tee "$hook" >/dev/null
		sudo chmod +x "$hook"' ;;
esac
case $GUEST in
fedora*) ssh_ "sudo dnf install -y -q $pk" ;;
*) ssh_ "$apt update -qq && $apt install -y -qq $pk" ;;
esac
if [ "$GUEST" = debian-compositors ]; then
	# best effort: Hyprland is only in backports, whose dependencies apt takes only on request
	ssh_ "$apt install -y -qq -t trixie-backports hyprland" || echo "hyprland: not installed (backports)"
fi
ssh_ "sh -s -- '$(grep '^ruff==' "$here/../../.github/requirements-ruff.txt")'" < "$here/install-ruff.sh"

# -- settings ----------------------------------------------------------------------------------------------------------

if [ "${GUEST%%-*}" = ubuntu ]; then
	# as the CI action does: Ubuntu restricts unprivileged user namespaces through AppArmor
	ssh_ 'set -e
		allow=kernel.apparmor_restrict_unprivileged_userns=0
		sudo sysctl -qw "$allow"
		echo "$allow" | sudo tee /etc/sysctl.d/99-appjail.conf >/dev/null'
fi
if [ "$GUEST" = debian-pulse ]; then
	# PulseAudio proper is the host's sound server; a sine source stands in for a microphone
	ssh_ 'pipewire="pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service"
		sudo systemctl --global mask $pipewire >/dev/null 2>&1
		rm -f ~/.config/systemd/user/pipewire*.s* ~/.config/systemd/user/wireplumber.service
		sudo mkdir -p /etc/pulse/default.pa.d
		printf "%s\n" \
			"load-module module-sine-source source_name=host-mic frequency=440 rate=48000" \
			"set-default-source host-mic" |
			sudo tee /etc/pulse/default.pa.d/appjail-test.pa >/dev/null
		systemctl --user daemon-reload
		systemctl --user stop $pipewire pulseaudio.service 2>/dev/null
		systemctl --user restart pulseaudio.socket'
fi
ssh_ 'sudo usermod -aG video,render tester'

# -- kernel and reboot -------------------------------------------------------------------------------------------------

cloud_image="^ii  linux-image-.*$cloud_kernel"  # its lines in the output of dpkg -l
if [ "$cloud_kernel" != none ] && ssh_ "dpkg -l | grep -q '$cloud_image'"; then
	ssh_ "$apt purge -y -qq \$(dpkg -l | awk '/$cloud_image/{print \$2}') && sudo update-grub"
fi
reboot_guest() {  # reboot_guest REASON
	echo "$1: rebooting the guest"
	ssh_ 'sudo reboot' || true
	sleep 15
	for _ in $(seq 1 60); do ssh_ true 2>/dev/null && break; sleep 5; done
}
if ssh_ "uname -r | grep -q $cloud_kernel"; then
	reboot_guest "kernel changed"
elif ! ssh_ 'id -Gn | grep -qw render'; then  # the running sessions do not have the groups yet (seen on Ubuntu)
	reboot_guest "group membership not active"
fi
ssh_ 'uname -r; ls /dev/dri 2>&1 | tr "\n" " "; echo'
ssh_ "echo $stamp > $stamp_file"  # test-guests.sh provisions again when the inputs change
