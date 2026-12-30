# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""Manifest schema, strict parser and writer (TOML).

A manifest is declarative data only: where an app comes from, what was pinned and
what the jail may do. Unknown keys and malformed values are errors, never ignored.
"""

import re
import tomllib
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import store
from .grants import (
    MAX_SCHEMES,
    check_dbus_name,
    check_dbus_own,
    check_dir,
    check_env_name,
    check_env_table,
    check_portal_interface,
    check_scheme,
)
from .valid import (
    ManifestError,
    boolean,
    cpu_quota,
    display_size,
    match,
    memory_max,
    str_list,
    string,
    tasks_max,
)

SCHEMA_VERSION = 1

NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
# GitHub owners are alphanumeric/hyphen; repos may also hold "_" and "." but are never "." or "..".
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}")
SOURCE_KINDS = ("github", "url", "file")
MAX_URL = 2048
FILE_NAME_RE = re.compile(r"[^/\x00-\x1f\x7f]{1,255}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
TIME_FMT = "%Y-%m-%dT%H:%M:%SZ"  # UTC timestamps everywhere: manifests, pending state, index state
PUBLISHED_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")

TIERS = (1, 2, 3, 4, 5)
ROOTFUL = "xwayland-rootful"
NO_DISPLAY = "none"  # a headless app: no Wayland socket, no X server
DISPLAYS = tuple(sorted(("wayland", "xwayland", ROOTFUL, NO_DISPLAY)))
DEFAULT_DISPLAY_SIZE = "1280x800"

TOP_KEYS = {
    "schema", "name", "source", "asset_pattern", "version", "sha256",
    "evidence_tier", "published_at", "owner_id", "channel", "fingerprint", "permissions", "env",
}
FINGERPRINT_KEYS = {"size", "etag", "last_modified", "chunks"}
CHANNELS = ("stable", "prerelease", "pinned")
AUDIO_MODES = ("pipewire", "pulse")
DEFAULT_AUDIO_MODE = "pipewire"
BOOL_PERMS = ("network", "network_host", "audio", "mic", "gpu", "camera", "portals", "userns", "linger", "full_wayland", "raw_terminal", "devel", "accessibility")
LIMIT_KEYS = ("memory_max", "cpu_quota", "tasks_max")  # strings in systemd syntax; empty when not set
LIST_PERMS = ("dbus_filter", "dbus_own", "portal_interfaces", "dirs", "schemes")
PERM_KEYS = {*BOOL_PERMS, *LIMIT_KEYS, *LIST_PERMS, "audio_mode", "display", "display_size"}


@dataclass(frozen=True)
class Permissions:
    """Everything is denied unless granted."""
    network: bool = False  # outbound only, in a private pasta namespace (no host loopback)
    network_host: bool = False  # with network: the host's own network namespace, loopback services included
    audio: bool = False  # playback; with audio_mode "pipewire" the microphone is the separate mic permission
    mic: bool = False  # needs audio
    audio_mode: str = DEFAULT_AUDIO_MODE  # "pipewire": a private PipeWire graph; "pulse": the host Pulse socket (capture included)
    gpu: bool = False
    camera: bool = False  # the V4L2 capture nodes (/dev/video*); not the portal, see portals
    display: str = "wayland"
    display_size: str = DEFAULT_DISPLAY_SIZE  # xwayland-rootful only: the size of its window, WxH
    dbus_filter: tuple = ()  # session-bus names the app may talk to
    dbus_own: tuple = ()  # session-bus names the app may own (and talk to): MPRIS players, single-instance names
    portals: bool = False
    portal_interfaces: tuple = ()  # opt-in portal interfaces beyond the safe set (see PORTAL_OPT_IN)
    userns: bool = False  # nested user namespaces and mounts (Electron/Chromium sandboxes, nested bwrap)
    linger: bool = False  # keep the jail until every process in it has exited (launchers that detach the real app)
    full_wayland: bool = False  # the proxy shows the privileged and unknown globals too (wayland.privileged, wlproxy.py)
    raw_terminal: bool = False  # the app's output reaches your terminal as it is (otherwise cleaned of control sequences when it is a terminal)
    accessibility: bool = False  # the accessibility bus (AT-SPI) behind its own proxy: screen readers, magnifiers, on-screen keyboards (dbusproxy.A11Y_RULES)
    devel: bool = False  # debuggers and tracers: ptrace and one personality value are allowed (seccomp.DEVEL)
    memory_max: str = ""  # MemoryMax= of the app's systemd scope ("2G", "50%"); empty: no limit (docs/decisions/isolation/resource-limits.md)
    cpu_quota: str = ""  # CPUQuota= ("200%" is two CPUs)
    tasks_max: str = ""  # TasksMax=: processes and threads
    dirs: tuple = ()  # "path" (read-only) or "path:rw"; absolute or starting with "~/"
    schemes: tuple = ()  # URL schemes the app is offered as a handler of (lower case); runs the link relay (grants.check_scheme)

    @property
    def pasta(self):
        """Outbound network through a private pasta namespace (the host's own namespace is network_host)."""
        return self.network and not self.network_host

    @property
    def windowed(self):
        return self.display != NO_DISPLAY

    @property
    def xwayland(self):
        return self.display in ("xwayland", ROOTFUL)

    @property
    def rootful(self):
        return self.display == ROOTFUL


@dataclass(frozen=True)
class Manifest:
    name: str
    source: str  # kind-prefixed: "github:owner/repo", "url:https://...", "file:BASENAME"
    version: str
    sha256: str
    evidence_tier: int
    published_at: str  # UTC, YYYY-MM-DDTHH:MM:SSZ
    asset_pattern: str = None  # github only: fnmatch pattern for the release asset name
    fingerprint: "Fingerprint" = None  # url only: cheap "has it changed" evidence (docs/understand/updates/url-and-file.md)
    owner_id: int = None  # GitHub account id of the owner (github only); pins the account, not just the name
    channel: str = "stable"  # which releases `update` follows: stable, prerelease, or pinned (never)
    permissions: Permissions = field(default_factory=Permissions)
    env: tuple = ()  # (name, value) pairs of [env], the app's own variables; checked by grants.check_env_table

    @property
    def kind(self):
        return self.source.partition(":")[0]

    @property
    def target(self):
        """What follows the kind prefix: owner/repo, the URL or the file's base name."""
        return self.source.partition(":")[2]


@dataclass(frozen=True)
class Fingerprint:
    """What the server said about the file at install time, and a hash of a few fixed windows of it."""
    size: int
    chunks: str  # sha256 hex of the sampled windows
    etag: str = None
    last_modified: str = None


def github_source(full_name):
    return f"github:{full_name}"


def _unknown(table, allowed, where):
    extra = sorted(set(table) - allowed)
    if extra:
        raise ManifestError(f"unknown key(s) in {where}: {', '.join(map(str, extra))}")


def _portal_consistency(p):
    if p.portal_interfaces and not p.portals:
        raise ManifestError("permissions.portal_interfaces needs portals = true")


def _audio_consistency(p):
    if p.mic and not p.audio:
        raise ManifestError("permissions.mic needs audio = true")
    if p.audio_mode not in AUDIO_MODES:
        raise ManifestError(f"permissions.audio_mode must be one of {', '.join(AUDIO_MODES)}")


def _network_consistency(p):
    if p.network_host and not p.network:
        raise ManifestError("permissions.network_host needs network = true")


def _permissions(table):
    if not isinstance(table, dict):
        raise ManifestError("permissions must be a table")
    _unknown(table, PERM_KEYS, "[permissions]")
    # Only the shape is settled here (lists of strings); validate() checks every value.
    perms = {key: table[key] for key in (*BOOL_PERMS, "audio_mode", "display", "display_size", *LIMIT_KEYS) if key in table}
    for key in LIST_PERMS:
        if key in table:
            perms[key] = tuple(str_list(table[key], f"permissions.{key}"))
    return Permissions(**perms)


def _published_at(value):
    match(value, PUBLISHED_RE, "published_at")
    try:
        datetime.strptime(value, TIME_FMT)
    except ValueError as e:
        raise ManifestError(f"published_at is not a valid date: {value!r}") from e
    return value


def check_url(url):
    """An https URL without credentials or fragment, as `add --url` and a `url:` source accept."""
    string(url, "url", MAX_URL)
    if any(c.isspace() for c in url):
        raise ManifestError("the url contains whitespace")
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises on a bad port
    except ValueError as e:
        raise ManifestError(f"invalid url: {url!r}") from e
    if parts.scheme != "https" or not parts.hostname:
        raise ManifestError(f"the url must be https with a host: {url!r}")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ManifestError("the url must not contain credentials")
    if parts.fragment:
        raise ManifestError("the url must not have a fragment")
    return url


def _source(m):
    string(m.source, "source", MAX_URL + 8)
    kind, sep, target = m.source.partition(":")
    if not sep or kind not in SOURCE_KINDS:
        raise ManifestError(f"source must start with one of {', '.join(k + ':' for k in SOURCE_KINDS)}: {m.source!r}")
    if kind == "github":
        match(target, REPO_RE, "source")
        string(m.asset_pattern, "asset_pattern")
        if "/" in m.asset_pattern:
            raise ManifestError("asset_pattern must not contain '/'")
    else:
        if m.asset_pattern is not None:
            raise ManifestError("asset_pattern applies to a github source only")
        if kind == "url":
            check_url(target)
        elif not FILE_NAME_RE.fullmatch(target) or target in (".", ".."):
            raise ManifestError(f"a file source is a base name, never a path: {target!r}")
    if kind == "url" and m.fingerprint is None:
        raise ManifestError("a url source needs a fingerprint")
    if m.fingerprint is not None:
        if kind != "url":
            raise ManifestError("fingerprint applies to a url source only")
        f = m.fingerprint
        if type(f.size) is not int or f.size < 1:
            raise ManifestError("fingerprint.size must be a positive integer")
        match(f.chunks, SHA256_RE, "fingerprint.chunks")
        for key in ("etag", "last_modified"):
            if getattr(f, key) is not None:
                string(getattr(f, key), f"fingerprint.{key}")


def _fingerprint(table):
    if not isinstance(table, dict):
        raise ManifestError("fingerprint must be a table")
    _unknown(table, FINGERPRINT_KEYS, "fingerprint")
    missing = sorted({"size", "chunks"} - set(table))
    if missing:
        raise ManifestError(f"fingerprint is missing: {', '.join(missing)}")
    return Fingerprint(**table)


def _env(table):
    if not isinstance(table, dict):
        raise ManifestError("env must be a table")
    return tuple(sorted(table.items()))


# The grants that are lists of names, each with its check.
GRANT_LISTS = (("dbus_filter", check_dbus_name), ("dbus_own", check_dbus_own),
               ("portal_interfaces", check_portal_interface), ("dirs", check_dir), ("schemes", check_scheme))


def refused_entries(lists, names):
    """(key, entry, reason) for each entry the policy refuses, in `lists` (the grant lists by key) and among the
    variables `names` (key `env`)."""
    out = []
    for key, check in (*GRANT_LISTS, ("env", check_env_name)):
        for entry in names if key == "env" else lists.get(key, ()):
            try:
                check(entry)
            except ManifestError as e:
                out.append((key, entry, str(e)))
    return out


def refused(m):
    """The listed grants and the variables of `m` that the policy refuses. An earlier appjail may have saved one that a
    later one refuses; the manifest still loads leniently, so that `perms` can show and remove it, while a launch, an
    update and a save refuse it."""
    return refused_entries({key: getattr(m.permissions, key) for key, _ in GRANT_LISTS}, [name for name, _ in m.env])


def without_refused(m):
    """`m` without the entries that `refused` lists."""
    drop = {(key, entry) for key, entry, _ in refused(m)}
    lists = {key: tuple(e for e in getattr(m.permissions, key) if (key, e) not in drop) for key, _ in GRANT_LISTS}
    return replace(m, permissions=replace(m.permissions, **lists), env=tuple(v for v in m.env if ("env", v[0]) not in drop))


def validate(m, lenient=False):
    """Return m after checking every field; raise ManifestError otherwise. `lenient` accepts grants and variables that the
    policy refuses (see `refused`), for the commands that show or remove them; their shape is still checked."""
    match(m.name, NAME_RE, "name")
    _source(m)
    string(m.version, "version", 128)
    match(m.sha256, SHA256_RE, "sha256")
    if type(m.evidence_tier) is not int or m.evidence_tier not in TIERS:
        raise ManifestError(f"evidence_tier must be one of {TIERS}")
    if m.kind != "github" and m.evidence_tier not in (4, 5):
        raise ManifestError("an app from a url or a file is tier 4 (sha256 confirmed) or tier 5 (trust on first use)")
    _published_at(m.published_at)
    if m.kind == "github" and (type(m.owner_id) is not int or m.owner_id < 1):
        raise ManifestError("owner_id must be a positive integer")
    if m.kind != "github" and m.owner_id is not None:
        raise ManifestError("owner_id applies to a github source only")
    if m.channel not in CHANNELS:
        raise ManifestError(f"channel must be one of {', '.join(CHANNELS)}")
    if m.channel != "stable" and m.kind != "github":
        raise ManifestError("channel applies to a github source only")
    p = m.permissions
    for key in BOOL_PERMS:
        boolean(getattr(p, key), f"permissions.{key}")
    if p.display not in DISPLAYS:
        raise ManifestError(f"permissions.display must be one of {', '.join(DISPLAYS)}")
    display_size(p.display_size)
    for key, check in zip(LIMIT_KEYS, (memory_max, cpu_quota, tasks_max)):
        if getattr(p, key) != "":
            check(getattr(p, key))
    _portal_consistency(p)
    _network_consistency(p)
    _audio_consistency(p)
    for d in p.dirs:
        string(d, "permissions.dirs entry")
    if len(p.schemes) > MAX_SCHEMES or len(set(p.schemes)) != len(p.schemes):
        raise ManifestError(f"permissions.schemes holds at most {MAX_SCHEMES} different entries")
    if not isinstance(m.env, tuple) or not all(isinstance(e, tuple) and len(e) == 2 for e in m.env):
        raise ManifestError("env must be a table")
    check_env_table(m.env, lenient=True)  # the names the policy refuses: below, with the other grants
    if not lenient and (bad := refused(m)):
        raise ManifestError(f"{bad[0][2]} (`appjail perms {m.name} --rm-refused` removes it)")
    return m


def check_name(name):
    """The app name if it matches NAME_RE, else ManifestError. Names become path components (`apps/<name>`,
    `<name>.toml`), so every command checks the one the user typed before using it."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ManifestError("invalid app name")
    return name


def loads(text, lenient=False):
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ManifestError(f"invalid TOML: {e}") from e
    _unknown(data, TOP_KEYS, "manifest")
    if data.get("schema") != SCHEMA_VERSION:
        raise ManifestError(f"schema must be {SCHEMA_VERSION}")
    missing = sorted(TOP_KEYS - {"permissions", "env", "owner_id", "channel", "schema", "asset_pattern", "fingerprint"} - set(data))
    if missing:
        raise ManifestError(f"missing key(s): {', '.join(missing)}")
    missing = sorted({"asset_pattern", "owner_id"} - set(data)) if str(data["source"]).startswith("github:") else []
    if missing:
        raise ManifestError(f"missing key(s): {', '.join(missing)}")
    return validate(Manifest(
        name=data["name"], source=data["source"], asset_pattern=data.get("asset_pattern"),
        version=data["version"], sha256=data["sha256"], evidence_tier=data["evidence_tier"],
        published_at=data["published_at"], owner_id=data.get("owner_id"), channel=data.get("channel", "stable"),
        fingerprint=_fingerprint(data["fingerprint"]) if "fingerprint" in data else None,
        permissions=_permissions(data.get("permissions", {})), env=_env(data.get("env", {})),
    ), lenient)


def load(path, lenient=False):
    """The manifest at `path`, which must be named after its app: the commands find an app's files by that name.
    `lenient`: see `validate`."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:  # a manifest like any other broken one: the callers handle ManifestError
        raise ManifestError(f"{path.name} is not valid UTF-8 (byte {e.start})") from None
    m = loads(text, lenient)
    if m.name != path.stem:
        raise ManifestError(f"the manifest of '{m.name}' is in a file named {path.name}")
    return m


def _quote(s):
    out = ['"']
    for ch in s:
        if ch == '"' or ch == "\\":
            out.append("\\" + ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _array(items):
    return "[" + ", ".join(_quote(i) for i in items) + "]"


def _fingerprint_line(f):
    parts = [f"size = {f.size}", f"chunks = {_quote(f.chunks)}"]
    if f.etag is not None:
        parts.append(f"etag = {_quote(f.etag)}")
    if f.last_modified is not None:
        parts.append(f"last_modified = {_quote(f.last_modified)}")
    return "fingerprint = { " + ", ".join(parts) + " }"


def dumps(m):
    """Deterministic TOML for a validated manifest."""
    validate(m)
    p = m.permissions
    lines = [
        f"schema = {SCHEMA_VERSION}",
        f"name = {_quote(m.name)}",
        f"source = {_quote(m.source)}",
        *([f"asset_pattern = {_quote(m.asset_pattern)}"] if m.asset_pattern is not None else []),
        f"version = {_quote(m.version)}",
        f"sha256 = {_quote(m.sha256)}",
        f"evidence_tier = {m.evidence_tier}",
        f"published_at = {_quote(m.published_at)}",
        *([f"owner_id = {m.owner_id}"] if m.owner_id is not None else []),
        *([f"channel = {_quote(m.channel)}"] if m.channel != "stable" else []),
        *([_fingerprint_line(m.fingerprint)] if m.fingerprint is not None else []),
        "",
        "[permissions]",
        f"network = {str(p.network).lower()}",
        *(["network_host = true"] if p.network_host else []),
        f"audio = {str(p.audio).lower()}",
        *(["mic = true"] if p.mic else []),
        *([f"audio_mode = {_quote(p.audio_mode)}"] if p.audio_mode != DEFAULT_AUDIO_MODE else []),
        f"gpu = {str(p.gpu).lower()}",
        *(["camera = true"] if p.camera else []),
        f"display = {_quote(p.display)}",
        *([f"display_size = {_quote(p.display_size)}"] if p.display_size != DEFAULT_DISPLAY_SIZE else []),
        f"dbus_filter = {_array(p.dbus_filter)}",
        f"dbus_own = {_array(p.dbus_own)}",
        f"portals = {str(p.portals).lower()}",
        f"portal_interfaces = {_array(p.portal_interfaces)}",
        f"userns = {str(p.userns).lower()}",
        *(["linger = true"] if p.linger else []),
        *(["full_wayland = true"] if p.full_wayland else []),
        *(["raw_terminal = true"] if p.raw_terminal else []),
        *(["devel = true"] if p.devel else []),
        *(["accessibility = true"] if p.accessibility else []),
        *(f"{key} = {_quote(getattr(p, key))}" for key in LIMIT_KEYS if getattr(p, key)),
        f"dirs = {_array(p.dirs)}",
        *([f"schemes = {_array(p.schemes)}"] if p.schemes else []),
        "",
        *(["[env]", *(f"{k} = {_quote(v)}" for k, v in sorted(m.env)), ""] if m.env else []),
    ]
    return "\n".join(lines)


def dump(path, m):
    """Write atomically (temp file in the same directory, then rename)."""
    path = Path(path)
    store.make_private(path.parent)  # [env] may hold values the user would rather keep to themselves
    store.atomic_write(path, dumps(m))
