#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Print the packages a guest needs (GUEST, see guest.sh), one name per line: those of packages.txt, and
#   *-compositors: those of packages-compositors.txt too; not hyprland on Debian, where it is in backports (provision.sh);
#   debian-pulse: PulseAudio proper too, which provision.sh makes the host's sound server; pipewire-pulse stays installed
#     for the private graph;
#   fedora*: the Fedora names of packages-fedora.map instead of the Debian ones.
here=$(dirname "$0")
guest=${GUEST:-}

listed() {  # the names in the lists, without comments
	{
		cat "$here/packages.txt"
		case $guest in *-compositors) cat "$here/packages-compositors.txt" ;; esac
	} | sed 's/#.*//' | tr -s ' \t' '\n\n' | grep -v '^$'
}

fedora_names() {  # each line of the map: a Debian name, then the Fedora names that replace it (none: leave it out)
	awk -v map="$here/packages-fedora.map" '
		BEGIN {
			while ((getline line < map) > 0) {
				sub(/#.*/, "", line)
				if (split(line, field, " ")) { name = field[1]; sub(/^[ \t]*[^ \t]+/, "", line); mapped[name] = line }
			}
		}
		$0 in mapped { n = split(mapped[$0], field, " "); for (i = 1; i <= n; i++) print field[i]; next }
		{ print }'
}

case $guest in
debian-pulse) listed | sed 's/^pipewire-pulse$/pipewire-pulse\npulseaudio/' ;;
debian-compositors) listed | grep -v '^hyprland$' ;;
fedora*) listed | fedora_names ;;
*) listed ;;
esac
