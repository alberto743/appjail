# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

# The measurements of docs/develop/a11y-evidence.md, in the Debian guest (needs tests/vm/packages.txt: weston, gir1.2-gtk-3.0,
# gir1.2-atspi-2.0, python3-pyqt6, python3-dbus). Copy this directory to ~/a11y in the guest first; it needs ~/appjail
# (tests/vm/sync.sh). Prints what each scenario saw; read it next to the evidence page.
set -u
cd ~/a11y
H="python3 harness.py"
export WAYLAND_DISPLAY=wl-a11y
# by its socket: another weston may be running; the one started here ends with the script
if ! pgrep -f "^weston .*--socket=$WAYLAND_DISPLAY( |\$)" >/dev/null; then
	weston --backend=headless --socket=$WAYLAND_DISPLAY >weston.log 2>&1 </dev/null &
	trap "kill $!" EXIT
	sleep 3
fi
status() { gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus --method org.freedesktop.DBus.Properties.Set \
	org.a11y.Status IsEnabled "<$1>" >/dev/null; }
status true

echo "== 1. a GTK 3 and a Qt 6 app behind the proxy are seen by a screen reader (tree) and send it events"
for tk in gtk qt; do
	python3 at.py events 15 &  # beyond the app's end: the window's closing is an event too
	events=$!
	sleep 1
	timeout -k 5 30 $H proxy python3 /a11y/apps.py $tk 9 >/dev/null 2>&1 &
	app=$!
	sleep 3; python3 at.py tree apps 2>&1 | grep -v dbind
	wait $app; [ $? -lt 124 ] || echo "NOT VALID: the $tk app did not end by itself"
	wait $events  # one app at a time: every event is this one's
done

there() {  # there COMMAND: whether it succeeds within 20 tries
	n=0
	until eval "$1"; do
		n=$((n + 1))
		[ $n -lt 20 ] || return 1
		sleep 0.5
	done
}

hostile() {  # hostile MODE: the client, with a neighbor app and a keystroke listener that are there before it and outlive it
	timeout -k 5 80 $H proxy python3 /a11y/apps.py gtk 60 >/dev/null 2>&1 &
	neighbor=$!
	there 'timeout 5 python3 at.py tree apps 2>/dev/null | grep -q frame'; window=$?
	: >keys.log  # emptied before the wait below reads it: an earlier listener left its line there
	timeout -k 5 65 python3 at.py keys 45 >keys.log 2>&1 &
	keys=$!
	there 'grep -q "^listening" keys.log'; listening=$?
	timeout -k 5 30 $H "$1" python3 /a11y/probe.py; client=$?  # refused calls are printed and leave it at 0
	if [ $client -ne 0 ]; then echo "NOT VALID: the client ended with status $client before it was through"
	elif [ $window -ne 0 ]; then echo "NOT VALID: the neighbor app showed no window"
	elif [ $listening -ne 0 ]; then echo "NOT VALID: the keystroke listener was not registered"
	elif kill -0 $keys && kill -0 $neighbor; then echo "the listener and the neighbor app were there from before to the end"
	else echo "NOT VALID: the listener or the neighbor app had ended before the client"; fi
	wait $keys $neighbor
	cat keys.log
}
echo "== 2. a hostile client behind the proxy, with a neighbor app and a keystroke listener"
hostile proxy

echo "== 3. the same client on the raw bus, with the same company"
hostile raw

echo "== 4. which of Flatpak's rules a toolkit needs (tree nodes seen with one rule removed)"
for tk in gtk qt; do
	for drop in "" --sloppy-names GetRegisteredEvents GetKeystrokeListeners NotifyListeners Socket.Unembed \
		EventListenerRegistered EventListenerDeregistered GetDeviceEventListeners Socket.Embed; do
		EXP_DROP=$drop $H proxy python3 /a11y/apps.py $tk 6 >/dev/null 2>&1 &
		app=$!
		sleep 3
		echo "$tk drop=[$drop] nodes: $(python3 at.py tree apps 2>&1 | grep -c -E 'button|frame')"
		wait $app
	done
done

echo "== 5. no screen reader (IsEnabled false): does the app still use the bus?"
status false
timeout 10 dbus-monitor --address unix:path=/run/user/1000/at-spi/bus >mon.log 2>&1 &
sleep 1
$H proxy python3 /a11y/apps.py gtk 4 >/dev/null 2>&1
sleep 1; echo "Socket.Embed calls with IsEnabled=false: $(grep -c 'member=Embed' mon.log)"
status true
