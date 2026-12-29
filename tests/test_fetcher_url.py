# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The URL modes of fetcher.py against a real local HTTP server (the https-only start rule is main()'s, tested apart)."""

import contextlib
import hashlib
import http.server
import io
import random
import threading
import urllib.error
import urllib.request

import pytest

from appjail import fetcher

from .helpers import stub

PAYLOAD = stub(b"hsqs" + random.Random(1).randbytes(300_000))
ETAG = '"v1"'
MODIFIED = "Tue, 20 Oct 2026 08:00:00 GMT"


class Handler(http.server.BaseHTTPRequestHandler):
    body = PAYLOAD
    ranges = True
    lie_length = None
    swap = None  # (body, etag) served from the second request on
    wrong_total = False  # from the second request on, a Content-Range with another total size
    served = 0
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/file")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/loop"):
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/creds"):
            self.send_response(302)
            self.send_header("Location", f"http://user:pw@127.0.0.1:{self.server.server_port}/file")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.headers.get("If-None-Match") == ETAG:
            self.send_response(304)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        later = Handler.served > 0  # after the first request: where a swap or a wrong range happens
        Handler.served += 1
        body, etag = Handler.swap if later and Handler.swap else (self.body, ETAG)
        status = 200
        rng = self.headers.get("Range")
        if_range = self.headers.get("If-Range")
        extra = {}
        if rng and self.ranges and (if_range is None or if_range == etag or if_range == MODIFIED and etag == ETAG):
            start, _, end = rng.removeprefix("bytes=").partition("-")
            start, end = int(start), min(int(end), len(body) - 1)
            total = len(body) + (1 if later and Handler.wrong_total else 0)
            extra["Content-Range"] = f"bytes {start}-{end}/{total}"
            body, status = body[start:end + 1], 206
        self.send_response(status)
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", MODIFIED)
        if self.lie_length is not False:  # False: no such header
            self.send_header("Content-Length", str(self.lie_length if self.lie_length is not None else len(body)))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True


@pytest.fixture
def server():
    for attr in ("body", "ranges", "lie_length", "swap", "wrong_total", "served"):
        setattr(Handler, attr, {"body": PAYLOAD, "ranges": True, "lie_length": None, "swap": None, "wrong_total": False,
                                "served": 0}[attr])
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def opener():
    return urllib.request.build_opener(fetcher._Guard(fetcher.allowed_any))


# -- download --any -----------------------------------------------------------------------


def test_download_any_follows_an_http_redirect_and_reports_it(server, tmp_path):
    out = tmp_path / "f"
    guard = fetcher._Guard(fetcher.allowed_any)
    info = fetcher.download_any(server + "/redirect", str(out), 10 ** 7, urllib.request.build_opener(guard))
    assert out.read_bytes() == PAYLOAD
    assert info["size"] == len(PAYLOAD) and info["etag"] == ETAG and info["last_modified"] == MODIFIED
    assert info["final_url"].endswith("/file")


def test_download_any_flags_an_http_hop(server, tmp_path):
    # the Guard in download_any is its own; the redirect lands on http, so the flag must be set
    info = fetcher.download_any(server + "/redirect", str(tmp_path / "f"), 10 ** 7)
    assert info["http_hop"] is True
    info = fetcher.download_any(server + "/file", str(tmp_path / "g"), 10 ** 7)
    assert info["http_hop"] is False


def test_download_any_cap_is_enforced(server, tmp_path):
    with pytest.raises(ValueError, match="limit"):
        fetcher.download_any(server + "/file", str(tmp_path / "f"), 1000)


def test_download_any_cap_without_content_length(server, tmp_path):
    Handler.protocol_version = "HTTP/1.0"
    Handler.lie_length = False
    try:
        with pytest.raises(ValueError, match="exceeds the limit"):
            fetcher.download_any(server + "/file", str(tmp_path / "f"), 1000)
    finally:
        Handler.protocol_version = "HTTP/1.1"


def test_download_any_refuses_an_announced_size_over_the_cap_before_reading(server, tmp_path):
    Handler.lie_length = 10 ** 9  # announced, never sent: refused on the header alone
    with pytest.raises(ValueError, match="announces"):
        fetcher.download_any(server + "/file", str(tmp_path / "f"), 10 ** 7)
    assert (tmp_path / "f").stat().st_size == 0


def test_download_any_content_length_must_match(server, tmp_path):
    Handler.lie_length = len(PAYLOAD) + 5
    with pytest.raises((ValueError, OSError, urllib.error.URLError)):
        fetcher.download_any(server + "/file", str(tmp_path / "f"), 10 ** 7)


def test_download_any_refuses_redirect_loops_and_credentials(server, tmp_path):
    with pytest.raises(urllib.error.HTTPError):
        fetcher.download_any(server + "/loop", str(tmp_path / "f"), 10 ** 7)
    with pytest.raises(urllib.error.URLError, match="disallowed"):
        fetcher.download_any(server + "/creds", str(tmp_path / "g"), 10 ** 7)


@pytest.mark.parametrize("url,first,ok", [
    ("https://example.org/a", True, True), ("http://example.org/a", True, False),
    ("http://example.org/a", False, True), ("https://u:p@example.org/a", False, False),
    ("ftp://example.org/a", False, False), ("file:///etc/passwd", False, False), ("https:///a", True, False),
])
def test_allowed_any(url, first, ok):
    assert fetcher.allowed_any(url, first) is ok


def test_main_any_refuses_plain_http_start():
    with contextlib.redirect_stderr(io.StringIO()):
        assert fetcher.main(["f", "--any", "http://example.org/a", "/nonexistent", "5"]) == 2
        assert fetcher.main(["f", "--check", "http://example.org/a"]) == 2
        assert fetcher.main(["f", "--bogus"]) == 2


def test_main_reports_a_connection_failure_with_status_3(tmp_path):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert fetcher.main(["f", "--any", "https://127.0.0.1:1/a", str(tmp_path / "out"), "5"]) == 3
        assert fetcher.main(["f", "--check", "https://127.0.0.1:1/a"]) == 3
        assert fetcher.main(["f", "--any", "https://127.0.0.1:1/a", str(tmp_path / "out"), "five"]) == 3
    assert err.getvalue().count("\n") == 3


# -- the fingerprint ----------------------------------------------------------------------


def test_remote_fingerprint_equals_the_local_one(server, tmp_path):
    path = tmp_path / "f"
    path.write_bytes(PAYLOAD)
    size, chunks = fetcher.fingerprint_file(path)
    got = fetcher.check(server + "/file", opener=opener())
    assert got == {"status": "fingerprint", "size": size, "chunks": chunks, "etag": ETAG, "last_modified": MODIFIED}
    assert size == len(PAYLOAD)


def test_fingerprint_changes_with_the_content_at_a_sampled_offset(server, tmp_path):
    base = fetcher.fingerprint_file(_write(tmp_path / "a", PAYLOAD))
    for pos in (70, len(PAYLOAD) // 2, len(PAYLOAD) - 3):  # superblock, middle, end
        changed = bytearray(PAYLOAD)
        changed[pos] ^= 1
        assert fetcher.fingerprint_file(_write(tmp_path / f"c{pos}", bytes(changed))) != base


def test_fingerprint_misses_a_change_between_the_windows(tmp_path):
    base = fetcher.fingerprint_file(_write(tmp_path / "a", PAYLOAD))
    changed = bytearray(PAYLOAD)
    changed[1000] ^= 1  # not sampled: the documented limit
    assert fetcher.fingerprint_file(_write(tmp_path / "b", bytes(changed))) == base


def test_windows_of_a_small_file_stay_inside_it():
    assert fetcher.windows(100, None) == [(0, 100)]
    assert all(0 <= s and s + n <= 100 for s, n in fetcher.windows(100, 64))
    assert all(n > 0 for _, n in fetcher.windows(10, None))


def _write(path, data):
    path.write_bytes(data)
    return path


# -- check --------------------------------------------------------------------------------


def test_check_unchanged_on_a_304(server):
    assert fetcher.check(server + "/file", etag=ETAG, opener=opener()) == {"status": "unchanged"}


def test_check_a_different_etag_gives_the_fingerprint(server):
    got = fetcher.check(server + "/file", etag='"old"', opener=opener())
    assert got["status"] == "fingerprint"


def test_check_without_range_support(server):
    Handler.ranges = False
    got = fetcher.check(server + "/file", opener=opener())
    assert got == {"status": "no-range", "etag": ETAG, "last_modified": MODIFIED}


def test_windows_of_a_file_replaced_during_the_check_are_not_combined(server):
    # without If-Range the windows after the first would be of the new file, under the first one's validators
    Handler.swap = (PAYLOAD[:-1] + b"X", '"v2"')
    got = fetcher.check(server + "/file", opener=opener())
    assert got == {"status": "no-range", "etag": ETAG, "last_modified": MODIFIED}


def test_a_window_of_another_size_is_refused(server):
    Handler.wrong_total = True
    assert fetcher.check(server + "/file", opener=opener())["status"] == "no-range"


@pytest.mark.parametrize("etag, strong", [('"v1"', '"v1"'), ('W/"v1"', None), (None, None), ("", None)])
def test_strong_etag(etag, strong):
    assert fetcher.strong_etag(etag) == strong


def test_check_follows_an_http_redirect(server):
    assert fetcher.check(server + "/redirect", opener=opener())["status"] == "fingerprint"


def test_fingerprint_hash_is_over_the_window_hashes():
    assert fetcher.combine(64, ["a", "b"]) == hashlib.sha256(b"64\na\nb").hexdigest()



# -- redirects to private network addresses --------------------------------------------------------


@pytest.mark.parametrize("host, private", [
    ("192.168.1.10", True), ("10.0.0.1", True), ("172.16.5.4", True), ("127.0.0.1", True), ("169.254.1.1", True),
    ("100.64.0.1", True), ("::1", True), ("[fe80::1]", True), ("fd00::1", True), ("::ffff:192.168.0.1", True),
    ("0.0.0.0", True), ("93.184.215.14", False), ("2606:2800:21f:cb07:6820:80da:af6b:8b2c", False),
    ("", False), ("name.that.does.not.resolve.invalid", False),
])
def test_private_host(host, private):
    assert fetcher.private_host(host) is private


def test_a_redirect_to_a_private_address_is_refused_when_the_guard_says_so(server, tmp_path):
    guard = fetcher._Guard(fetcher.allowed_any, refuse_private=True)
    with pytest.raises(urllib.error.URLError, match=fetcher.PRIVATE_REFUSED + ".*--allow-private-redirects"):
        fetcher.download_any(server + "/redirect", str(tmp_path / "f"), 10 ** 7, urllib.request.build_opener(guard))
    info = fetcher.download_any(server + "/file", str(tmp_path / "g"), 10 ** 7, urllib.request.build_opener(guard))
    assert info["size"] == len(PAYLOAD)  # the URL the user gave is not judged, only where a redirect leads


def test_private_redirects_are_refused_only_from_a_public_start_and_without_the_switch(monkeypatch):
    monkeypatch.setattr(fetcher, "private_host", lambda host: host != "example.org")
    assert fetcher.any_guard("https://example.org/a").refuse_private is True
    assert fetcher.any_guard("https://example.org/a", private_ok=True).refuse_private is False
    assert fetcher.any_guard("https://intranet.lan/a").refuse_private is False  # the user started inside the LAN


def test_main_passes_the_switch(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(fetcher, "download_any", lambda url, out, cap, private_ok=False: seen.append((url, private_ok)) or {})
    monkeypatch.setattr(fetcher, "check", lambda url, *a, private_ok=False: seen.append((url, private_ok)) or {})
    assert fetcher.main(["f", "--any", "--allow-private-redirects", "https://e.test/x", "/o", "5"]) == 0
    assert fetcher.main(["f", "--any", "https://e.test/y", "/o", "5"]) == 0
    assert fetcher.main(["f", "--check", "--allow-private-redirects", "https://e.test/z", '"v1"']) == 0
    assert seen == [("https://e.test/x", True), ("https://e.test/y", False), ("https://e.test/z", True)]


# -- connect-time address check (DNS rebinding) --------------------------------------------------


class _FakeSocket:
    def settimeout(self, *_):
        pass

    def close(self):
        pass


def _resolving(monkeypatch, *addresses):
    import ipaddress
    monkeypatch.setattr(fetcher, "_addresses", lambda host: {ipaddress.ip_address(a) for a in addresses})
    connected = []
    monkeypatch.setattr(fetcher.socket, "create_connection",
                        lambda address, *a, **k: connected.append(address) or _FakeSocket())
    return connected


def test_a_name_that_resolves_to_a_private_address_is_refused_when_connecting(monkeypatch):
    """The earlier check resolved the name once and urllib again: a server could answer public, then private."""
    connected = _resolving(monkeypatch, "192.168.1.5")
    conn = fetcher.pinned_connection(fetcher.http.client.HTTPConnection, refuse_private=True)("rebind.example", 80)
    with pytest.raises(OSError, match=fetcher.PRIVATE_REFUSED):
        conn.connect()
    assert connected == []


def test_one_private_address_among_public_ones_refuses_the_name(monkeypatch):
    connected = _resolving(monkeypatch, "93.184.215.14", "10.0.0.7")
    conn = fetcher.pinned_connection(fetcher.http.client.HTTPConnection, refuse_private=True)("mixed.example", 80)
    with pytest.raises(OSError, match=fetcher.PRIVATE_REFUSED):
        conn.connect()
    assert connected == []


def test_a_public_name_is_connected_by_the_address_that_was_checked(monkeypatch):
    connected = _resolving(monkeypatch, "2606:2800:21f:cb07:6820:80da:af6b:8b2c", "93.184.215.14")
    conn = fetcher.pinned_connection(fetcher.http.client.HTTPConnection, refuse_private=True)("example.org", 80)
    conn.connect()
    assert connected == [("93.184.215.14", 80)]  # the address that passed the check, IPv4 first, not a second lookup


def test_an_intranet_start_may_connect_to_private_addresses(monkeypatch):
    connected = _resolving(monkeypatch, "192.168.1.5")
    conn = fetcher.pinned_connection(fetcher.http.client.HTTPConnection, refuse_private=False)("intranet.lan", 80)
    conn.connect()
    assert connected == [("192.168.1.5", 80)]


def test_a_link_local_literal_keeps_its_zone(monkeypatch):
    connected = _resolving(monkeypatch, "fe80::1")
    conn = fetcher.pinned_connection(fetcher.http.client.HTTPConnection, refuse_private=False)("fe80::1%eth0", 80)
    conn.connect()
    assert connected == [("fe80::1%eth0", 80)]


def test_a_name_that_does_not_resolve_cannot_connect(monkeypatch):
    _resolving(monkeypatch)
    conn = fetcher.pinned_connection(fetcher.http.client.HTTPConnection, refuse_private=True)("nowhere.invalid", 80)
    with pytest.raises(OSError, match="resolve"):
        conn.connect()


@pytest.mark.parametrize("use", [lambda url, tmp: fetcher.check(url), lambda url, tmp: fetcher.download_any(url, str(tmp / "f"), 10 ** 7)],
                         ids=["check", "download_any"])
@pytest.mark.parametrize("scheme", ["http", "https"])
def test_check_and_download_connect_only_through_the_pinned_handlers(monkeypatch, tmp_path, use, scheme):
    """Public when the URL is judged, private when the connection is made: only the pinned connection can see the second."""
    import ipaddress
    answers = []

    def rebinding(host):
        answers.append(host)
        return {ipaddress.ip_address("93.184.215.14" if len(answers) == 1 else "192.168.1.5")}
    monkeypatch.setattr(fetcher, "_addresses", rebinding)
    monkeypatch.setattr(fetcher.socket, "create_connection", lambda address, *a, **k: pytest.fail(f"connected to {address}"))
    with pytest.raises(OSError, match=fetcher.PRIVATE_REFUSED):
        use(f"{scheme}://rebind.example/app", tmp_path)


def test_the_openers_of_check_and_download_use_the_pinned_handlers():
    kinds = {type(h).__name__ for h in fetcher.pinned_handlers(True)}
    assert kinds == {"PinnedHTTPHandler", "PinnedHTTPSHandler"}
