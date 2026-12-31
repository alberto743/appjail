#!/bin/sh
# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# Run the suite on the guests named (default: debian ubuntu fedora) with one progress line per guest: the tests done
# over the tests collected. Usage: test-guests.sh [GUEST...] [-- PYTEST ARGS]; pytest gets -q first (the progress is
# read from its output).
#
# Each guest is made ready first: created when it has no disk (asking first, in a terminal, when the cloud image has to
# be downloaded; without a terminal the guest is reported and skipped), started when it is not running, and
# provisioned when its stamp from provision.sh is missing or the files provisioning uses have changed. Run one after
# the other, a guest started here is stopped after its run; otherwise guests are left running.
# The guests run in parallel when the host has the memory for all of them (MemAvailable, counting what the guests
# already running hold), else one after the other; PARALLEL=1 or PARALLEL=0 forces the choice.
# Logs: vm/GUEST/run/test.log. Exit status 1 when any guest failed or was skipped.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
vm_root=${VM_DIR:-$here/../../vm}
headroom_mib=2048  # left to the host
interval=1

guests=
while [ $# -gt 0 ]; do
	case $1 in
	--) shift; break ;;
	-h|--help) sed -n '5,/^set /{/^#/s/^# \{0,1\}//p;}' "$0"; exit 0 ;;
	-*) echo "unknown option $1: pytest arguments go after --" >&2; exit 2 ;;
	*)
		case "$guests " in *" $1 "*) echo "the $1 guest is named twice" >&2; exit 2 ;; esac
		guests="$guests $1"; shift ;;
	esac
done
guests=${guests:-debian ubuntu fedora}

args=" '-q'"  # quoted as test.sh quotes, for the collection run
for a in "$@"; do args="$args '$(printf %s "$a" | sed "s/'/'\\\\''/g")'"; done

guest_var() {  # guest_var GUEST NAME: a variable set by guest.sh for that guest
	(GUEST=$1 VM_DIR=$vm_root; . "$here/guest.sh"; eval "printf '%s' \"\${$2}\"")
}

guest_stamp() {  # the provisioning stamp the guest should carry
	(GUEST=$1 VM_DIR=$vm_root; . "$here/guest.sh"; provision_stamp)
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

created() {
	[ -f "$vm_root/$1/run/disk.qcow2" ] && [ -f "$vm_root/$1/run/seed.iso" ]
}

image_present() {
	[ -f "$(guest_var "$1" dl)/$(guest_var "$1" img)" ]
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

wait_ssh() {
	i=0
	while [ $i -lt 60 ]; do
		GUEST=$1 "$here/ssh.sh" true 2>/dev/null && return 0
		sleep 5
		i=$((i + 1))
	done
	echo "the $1 guest did not answer on ssh" >>"$vm_root/$1/run/test.log"
	return 1
}

prepare() {  # prepare GUEST: created, running and provisioned, or a failure written to the log
	g=$1 log=$vm_root/$1/run/test.log
	if ! created "$g"; then
		state "$g" "creating"
		GUEST=$g "$here/create.sh" >>"$log" 2>&1 || return 1
	fi
	if ! GUEST=$g "$here/ssh.sh" true 2>/dev/null; then
		if ! qemu_pid "$g" >/dev/null; then
			state "$g" "starting"
			GUEST=$g "$here/start.sh" >>"$log" 2>&1 || return 1
			qemu_pid "$g" >"$vm_root/$g/run/test.started" || true  # one after the other, this process is stopped after its run
		fi
		state "$g" "waiting for ssh"
		wait_ssh "$g" || return 1
	fi
	# always: a guest created by hand may be at its first boot still (it returns at once when cloud-init has ended)
	state "$g" "waiting for cloud-init"
	rc=0
	GUEST=$g timeout -k 10 900 "$here/ssh.sh" 'sudo cloud-init status --wait' >>"$log" 2>&1 || rc=$?
	case $rc in 124|137)  # any other status is cloud-init's own verdict, which provision.sh does not depend on
		echo "cloud-init had not finished in the $g guest after 15 minutes" >>"$log"
		return 1 ;;
	esac
	want=$(guest_stamp "$g")
	have=$(GUEST=$g "$here/ssh.sh" "cat $(guest_var "$g" stamp_file) 2>/dev/null" 2>/dev/null || true)
	if [ "$have" != "$want" ]; then
		state "$g" "provisioning"
		GUEST=$g "$here/provision.sh" >>"$log" 2>&1 || return 1
		wait_ssh "$g" || return 1
	fi
}

run_guest() {  # run_guest GUEST [PYTEST ARGS]: always ends by writing test.status, which the progress loop waits for
	g=$1 d=$vm_root/$1/run
	shift
	if ! prepare "$g" || ! GUEST=$g "$here/sync.sh" >>"$d/test.log" 2>&1; then
		echo "the $g guest could not be made ready; see above" >>"$d/test.log"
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
	total=$(cat "$d/test.total" 2>/dev/null || true)
	[ -n "$total" ] || total=0
	if [ -f "$d/test.status" ]; then
		summary=$(tail -n 1 "$d/test.log" | sed 's/^=* *//; s/ *=*$//')
		if [ "$(cat "$d/test.status")" = 0 ]; then mark="ok"; else mark="FAILED"; fi
		if [ "$total" -gt 0 ]; then
			printf '%-7s [%s] %5s/%-5s %-6s %s' "$g" "$(bar "$total" "$total" 24)" "$total" "$total" "$mark" "$summary"
		else
			printf '%-7s %-6s %s' "$g" "$mark" "$summary"
		fi
		return
	fi
	if [ "$total" = 0 ]; then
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

ready=
for g in $guests; do
	guest_var "$g" port >/dev/null  # an unknown guest fails here, with guest.sh's message
	d=$vm_root/$g/run
	mkdir -p "$d"
	rm -f "$d/test.status" "$d/test.total" "$d/test.state" "$d/test.started"
	: >"$d/test.log"
	if ! created "$g" && ! image_present "$g"; then  # creating it downloads a cloud image: only with consent
		url="$(guest_var "$g" base_url)/$(guest_var "$g" img)"
		answer=n
		if [ -t 0 ] && [ -t 1 ]; then
			printf 'The %s guest does not exist. Create it? This downloads %s [y/N] ' "$g" "$url"
			read -r answer || answer=n
		fi
		case $answer in
		y|Y|yes) ;;
		*)
			echo "the $g guest does not exist and was not created: run GUEST=$g tests/vm/create.sh" \
				"(it downloads $url)" >>"$d/test.log"
			echo 1 >"$d/test.status"
			continue ;;
		esac
	fi
	ready="$ready $g"
done

case ${PARALLEL:-} in
1) parallel=1 ;;
0) parallel=0 ;;
*) if parallel_fits; then parallel=1; else parallel=0; fi ;;
esac
trap 'kill $(jobs -p) 2>/dev/null; exit 130' INT TERM
if [ -n "$ready" ]; then
	if [ $parallel = 1 ]; then
		echo "Running on$ready in parallel."
		for g in $ready; do run_guest "$g" "$@" & done
	else
		echo "Not enough free memory for every guest at once: running on$ready one after the other."
		(for g in $ready; do
			run_guest "$g" "$@"
			# started for this run, and not again since: give its memory back
			started=$(cat "$vm_root/$g/run/test.started" 2>/dev/null || true)
			if [ -n "$started" ] && [ "$started" = "$(qemu_pid "$g" || true)" ]; then
				GUEST=$g "$here/down.sh" >/dev/null 2>&1 || true
			fi
		done) &
	fi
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
	log=$vm_root/$g/run/test.log
	if [ "$(cat "$vm_root/$g/run/test.status")" != 0 ]; then
		failed=1
		echo "--- $g: $log"
		if grep -qE '^(FAILED|ERROR) ' "$log"; then grep -E '^(FAILED|ERROR) ' "$log" | head -20; else tail -n 20 "$log"; fi
	fi
done
exit $failed
