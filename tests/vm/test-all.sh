#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Run the suite on several guests (GUESTS, default "debian ubuntu fedora") and show one progress line per guest: the
# tests done over the tests collected. Extra arguments go to pytest, after -q (the progress is read from its output).
# The guests run in parallel when the host has the memory for all of them (MemAvailable, counting what the guests
# already running hold), else one after the other; PARALLEL=1 or PARALLEL=0 forces the choice. A guest that is not
# running is started when its turn comes, and is left running. Logs: vm/GUEST/run/test.log. Exit status 1 when any
# guest failed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
vm_root=${VM_DIR:-$here/../../vm}
guests=${GUESTS:-debian ubuntu fedora}
headroom_mib=2048  # left to the host
interval=1

args=" '-q'"  # quoted as test.sh quotes, for the collection run
for a in "$@"; do args="$args '$(printf %s "$a" | sed "s/'/'\\\\''/g")'"; done

guest_var() {  # guest_var GUEST NAME: a variable set by guest.sh for that guest
	(GUEST=$1 VM_DIR=$vm_root; . "$here/guest.sh"; eval "printf '%s' \"\${$2}\"")
}

kib() {  # kib FIELD FILE: a "Field: N kB" value of /proc/meminfo or /proc/PID/status
	sed -n "s/^$1:[[:space:]]*\([0-9][0-9]*\) kB$/\1/p" "$2"  # /proc/PID/status puts a tab after the colon
}

qemu_pid() {  # the pid of the guest's qemu, when it is running
	f=$vm_root/$1/run/qemu.pid
	[ -f "$f" ] || return 1
	p=$(cat "$f")
	[ -r "/proc/$p/status" ] && printf '%s' "$p"
}

parallel_fits() {  # whether every guest's memory fits in MemAvailable, less what running guests already hold
	need=$((headroom_mib * 1024))
	for g in $guests; do
		want=$(($(guest_var "$g" mem_mib) * 1024))
		held=0
		if p=$(qemu_pid "$g"); then held=$(kib VmRSS "/proc/$p/status"); fi
		[ "$held" -lt "$want" ] && need=$((need + want - held))
	done
	[ "$(kib MemAvailable /proc/meminfo)" -ge "$need" ]
}

state() {  # state GUEST TEXT: what the guest is doing, for the progress line
	printf '%s' "$2" >"$vm_root/$1/run/test.state"
}

ensure_up() {
	GUEST=$1 "$here/ssh.sh" true 2>/dev/null && return 0
	if ! qemu_pid "$1" >/dev/null; then
		state "$1" "starting"
		GUEST=$1 "$here/start.sh"
	fi
	state "$1" "waiting for ssh"
	i=0
	while [ $i -lt 60 ]; do
		GUEST=$1 "$here/ssh.sh" true 2>/dev/null && return 0
		sleep 5
		i=$((i + 1))
	done
	echo "the $1 guest did not answer on ssh" >>"$vm_root/$1/run/test.log"
	return 1
}

run_guest() {  # run_guest GUEST [PYTEST ARGS]: always ends by writing test.status, which the progress loop waits for
	g=$1 d=$vm_root/$1/run
	shift
	: >"$d/test.log"
	if ! ensure_up "$g" || ! GUEST=$g "$here/sync.sh" >>"$d/test.log" 2>&1; then
		echo 1 >"$d/test.status"
		return 0
	fi
	state "$g" "collecting"
	GUEST=$g "$here/ssh.sh" "cd ~/appjail && APPJAIL_INTEGRATION=1 python3 -m pytest --collect-only $args" 2>&1 |
		sed -n 's/^\([0-9][0-9]*\) tests\{0,1\} collected.*/\1/p' >"$d/test.total" || true
	state "$g" "running"
	status=0
	GUEST=$g "$here/test.sh" -q "$@" >>"$d/test.log" 2>&1 || status=$?
	echo "$status" >"$d/test.status"
}

done_count() {  # tests reported so far in pytest -q output: one character each (. s F E x X)
	grep -E '^[.sFExX]+( +\[ *[0-9]+%\])?$' "$1" | sed 's/ .*//' | tr -d '\n' | wc -c | tr -d ' '
}

bar() {  # bar DONE TOTAL WIDTH
	filled=$(($1 * $3 / $2))
	b= i=0
	while [ $i -lt "$3" ]; do
		if [ $i -lt $filled ]; then b="$b█"; else b="$b░"; fi
		i=$((i + 1))
	done
	printf '%s' "$b"
}

line() {  # the progress line of one guest
	g=$1 d=$vm_root/$1/run
	if [ -f "$d/test.status" ]; then
		summary=$(tail -n 1 "$d/test.log" | sed 's/^=* *//; s/ *=*$//')
		total=$(cat "$d/test.total" 2>/dev/null || true)
		[ -n "$total" ] || total=0
		if [ "$(cat "$d/test.status")" = 0 ]; then mark="ok"; else mark="FAILED"; fi
		if [ "$total" -gt 0 ]; then
			printf '%-7s [%s] %5s/%-5s %-6s %s' "$g" "$(bar "$total" "$total" 24)" "$total" "$total" "$mark" "$summary"
		else
			printf '%-7s %-6s %s' "$g" "$mark" "$summary"
		fi
		return
	fi
	total=$(cat "$d/test.total" 2>/dev/null || true)
	if [ -z "$total" ] || [ "$total" = 0 ]; then
		printf '%-7s %s' "$g" "$(cat "$d/test.state" 2>/dev/null || echo waiting)"
		return
	fi
	n=$(done_count "$d/test.log")
	[ "$n" -le "$total" ] || n=$total
	printf '%-7s [%s] %5s/%-5s %3s%%' "$g" "$(bar "$n" "$total" 24)" "$n" "$total" $((n * 100 / total))
}

all_done() {
	for g in $guests; do [ -f "$vm_root/$g/run/test.status" ] || return 1; done
}

for g in $guests; do
	guest_var "$g" port >/dev/null  # an unknown guest fails here, with guest.sh's message
	mkdir -p "$vm_root/$g/run"
	rm -f "$vm_root/$g/run/test.status" "$vm_root/$g/run/test.total" "$vm_root/$g/run/test.state"
	: >"$vm_root/$g/run/test.log"
done

case ${PARALLEL:-} in
1) parallel=1 ;;
0) parallel=0 ;;
*) if parallel_fits; then parallel=1; else parallel=0; fi ;;
esac
trap 'kill $(jobs -p) 2>/dev/null; exit 130' INT TERM
if [ $parallel = 1 ]; then
	echo "Running on $(echo $guests | sed 's/ /, /g') in parallel."
	for g in $guests; do run_guest "$g" "$@" & done
else
	echo "Not enough free memory for every guest at once: running on $(echo $guests | sed 's/ /, /g') one after the other."
	(for g in $guests; do run_guest "$g" "$@"; done) &
fi

count=$(echo $guests | wc -w)
if [ -t 1 ]; then
	first=1
	while :; do
		[ $first = 1 ] || printf '\033[%sA' "$count"
		first=0
		for g in $guests; do printf '\033[2K%s\n' "$(line "$g")"; done
		all_done && break
		sleep $interval
	done
else  # not a terminal (a log, a coding agent): one block a minute
	while ! all_done; do
		sleep 60
		all_done && break
		date +%H:%M:%S
		for g in $guests; do line "$g"; echo; done
	done
	for g in $guests; do line "$g"; echo; done
fi
wait

failed=0
for g in $guests; do
	if [ "$(cat "$vm_root/$g/run/test.status")" != 0 ]; then
		failed=1
		echo "--- $g: $vm_root/$g/run/test.log"
		grep -E '^(FAILED|ERROR) ' "$vm_root/$g/run/test.log" | head -20 || tail -n 20 "$vm_root/$g/run/test.log"
	fi
done
exit $failed
