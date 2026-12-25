# SPDX-FileCopyrightText: 2026 Alberto P
# SPDX-License-Identifier: MPL-2.0

"""The things `add` and `update` do to the outside world, gathered in one place so tests can replace them."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from . import appimage, attest, jail


@dataclass(frozen=True)
class Services:
    download: Callable = jail.download  # a GitHub asset, in the network-only jail
    download_url: Callable = jail.download_url  # any https URL (`url:` apps)
    check_url: Callable = jail.check_url  # the cheap changed/unchanged test of a `url:` app
    extract: Callable = appimage.extract
    extract_ok: Callable = appimage.have_unsquashfs
    verify: Callable = attest.verify  # Sigstore attestation check


@dataclass(frozen=True)
class UpdateRun:
    """Everything one app's update step needs besides its own findings: who, what is installed, the options, where
    to talk and what to call."""
    name: str
    m: object  # the installed manifest
    args: object  # the parsed command line
    console: object
    svc: Services
    now: object  # datetime: when the step began
    began: float = field(default_factory=lambda: time.monotonic())

    def observed(self):
        """The time now, for what is first seen after a question or a download: their duration is not quarantine."""
        return self.now + timedelta(seconds=time.monotonic() - self.began)
