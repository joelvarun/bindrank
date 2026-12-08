"""Models-section decorations and which of them apply to a given Windows.

A decoration looks like NTamd64.10.0...17134, which positionally means
architecture, major, minor, product type, suite mask, build. Empty fields are
wildcards, so NTamd64...1 constrains the architecture and the product type
only. Windows uses the most specific decoration that still applies.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Optional, Tuple

ARCH_PREFIX = "nt"
_FIELD_COUNT = 6


@dataclass(frozen=True)
class OsContext:
    """The parts of a Windows identity that decoration matching reads."""

    arch: str = "amd64"
    major: int = 10
    minor: int = 0
    build: int = 0
    product_type: int = 1
    suite_mask: int = 0

    @classmethod
    def current(cls) -> "OsContext":
        arch = os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64").lower()
        arch = {"amd64": "amd64", "x86": "x86", "arm64": "arm64", "arm": "arm"}.get(arch, arch)
        info = getattr(sys, "getwindowsversion", None)
        if info is None:
            return cls(arch=arch)
        v = info()
        return cls(
            arch=arch,
            major=v.major,
            minor=v.minor,
            build=v.build,
            product_type=getattr(v, "product_type", 1),
            suite_mask=getattr(v, "suite_mask", 0),
        )

    def to_dict(self) -> dict:
        return {
            "arch": self.arch,
            "major": self.major,
            "minor": self.minor,
            "build": self.build,
            "product_type": self.product_type,
            "suite_mask": self.suite_mask,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OsContext":
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})


def _as_int(token: str) -> Optional[int]:
    token = token.strip()
    if not token:
        return None
    try:
        return int(token, 16) if token.lower().startswith("0x") else int(token)
    except ValueError:
        return None


@dataclass(frozen=True)
class Decoration:
    """A parsed models-section decoration."""

    raw: str
    arch: Optional[str]
    major: Optional[int]
    minor: Optional[int]
    product_type: Optional[int]
    suite_mask: Optional[int]
    build: Optional[int]

    @classmethod
    def parse(cls, raw: str) -> "Decoration":
        raw = (raw or "").strip().lower()
        if not raw:
            return cls(raw, None, None, None, None, None, None)
        fields = raw.split(".")
        fields += [""] * (_FIELD_COUNT - len(fields))
        head = fields[0]
        arch: Optional[str] = None
        if head.startswith(ARCH_PREFIX):
            tail = head[len(ARCH_PREFIX):]
            arch = tail or None
        return cls(
            raw=raw,
            arch=arch,
            major=_as_int(fields[1]),
            minor=_as_int(fields[2]),
            product_type=_as_int(fields[3]),
            suite_mask=_as_int(fields[4]),
            build=_as_int(fields[5]),
        )

    def applies_to(self, os_ctx: OsContext) -> bool:
        if self.arch is not None and self.arch != os_ctx.arch:
            return False
        if self.major is not None:
            want = (self.major, self.minor or 0, self.build or 0)
            have = (os_ctx.major, os_ctx.minor, os_ctx.build)
            if want > have:
                return False
        elif self.build is not None and self.build > os_ctx.build:
            return False
        if self.product_type is not None and self.product_type != os_ctx.product_type:
            return False
        if self.suite_mask:
            if self.suite_mask & os_ctx.suite_mask != self.suite_mask:
                return False
        return True

    def specificity(self) -> Tuple[int, int, int, int, int, int]:
        """Higher sorts as more specific, matching how Windows chooses."""
        return (
            1 if self.arch else 0,
            self.major if self.major is not None else -1,
            self.minor if self.minor is not None else -1,
            self.build if self.build is not None else -1,
            1 if self.product_type is not None else 0,
            bin(self.suite_mask).count("1") if self.suite_mask else 0,
        )
