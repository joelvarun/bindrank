"""Index every device id declared by a set of INF files.

Building the index is where decorations are resolved: for each manufacturer
entry Windows uses the most specific models section that applies to the
running OS, so the index holds exactly the device ids that are live on this
machine and nothing else.
"""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .inf import InfFile
from .osver import Decoration, OsContext
from .rank import Match

DEFAULT_INF_DIR = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "INF")


@dataclass(frozen=True)
class IndexEntry:
    """One device id from one INF models line."""

    inf: str
    install_section: str
    decoration: str
    device_id: str
    inf_pos: int
    feature_score: int
    driver_date: Tuple[int, int, int]
    driver_version: Tuple[int, ...]
    provider: str

    def to_match(self, device_pos: int, device_is_compat: bool) -> Match:
        return Match(
            inf=self.inf,
            install_section=self.install_section,
            decoration=self.decoration,
            device_id=self.device_id,
            inf_pos=self.inf_pos,
            device_pos=device_pos,
            device_is_compat=device_is_compat,
            feature_score=self.feature_score,
            driver_date=self.driver_date,
            driver_version=self.driver_version,
            provider=self.provider,
        )


def _models_base(section: str, decoration: str) -> str:
    if decoration and section.endswith("." + decoration):
        return section[: -(len(decoration) + 1)]
    return section


def entries_for_inf(inf: InfFile, os_ctx: OsContext) -> List[IndexEntry]:
    """Device ids an INF offers on this OS, after decoration resolution."""
    date, version = inf.driver_ver
    provider = inf.provider
    by_base: Dict[str, List[Tuple[Decoration, str]]] = {}
    for section, decoration in inf.manufacturer_entries():
        base = _models_base(section, decoration)
        by_base.setdefault(base, []).append((Decoration.parse(decoration), section))

    out: List[IndexEntry] = []
    for variants in by_base.values():
        usable = [(d, s) for d, s in variants if d.applies_to(os_ctx)]
        if not usable:
            continue
        chosen_deco, chosen_section = max(usable, key=lambda item: item[0].specificity())
        for install_section, device_ids in inf.models_lines(chosen_section):
            score = inf.feature_score(install_section, chosen_deco.raw)
            for inf_pos, device_id in enumerate(device_ids):
                if not device_id:
                    continue
                out.append(
                    IndexEntry(
                        inf=inf.name,
                        install_section=install_section,
                        decoration=chosen_deco.raw,
                        device_id=device_id,
                        inf_pos=inf_pos,
                        feature_score=score,
                        driver_date=date,
                        driver_version=version,
                        provider=provider,
                    )
                )
    return out


class DriverIndex:
    """Device id to candidate INF entries, for one OS context."""

    def __init__(self, os_ctx: OsContext) -> None:
        self.os_ctx = os_ctx
        self.by_id: Dict[str, List[IndexEntry]] = {}
        self.inf_names: List[str] = []
        self.failed: List[Tuple[str, str]] = []

    def add_entries(self, entries: Iterable[IndexEntry]) -> None:
        for entry in entries:
            self.by_id.setdefault(entry.device_id, []).append(entry)

    @property
    def entry_count(self) -> int:
        return sum(len(v) for v in self.by_id.values())

    @classmethod
    def from_dir(cls, path: str = DEFAULT_INF_DIR, os_ctx: Optional[OsContext] = None) -> "DriverIndex":
        index = cls(os_ctx or OsContext.current())
        for inf_path in sorted(glob.glob(os.path.join(path, "*.inf"))):
            try:
                inf = InfFile.load(inf_path)
                entries = entries_for_inf(inf, index.os_ctx)
            except Exception as exc:  # a malformed INF must not stop the scan
                index.failed.append((os.path.basename(inf_path), str(exc)))
                continue
            index.inf_names.append(inf.name)
            index.add_entries(entries)
        return index

    @classmethod
    def from_entries(cls, entries: Iterable[IndexEntry], os_ctx: OsContext) -> "DriverIndex":
        index = cls(os_ctx)
        entries = list(entries)
        index.add_entries(entries)
        index.inf_names = sorted({e.inf for e in entries})
        return index

    def matches(self, hardware_ids: Sequence[str], compatible_ids: Sequence[str]) -> List[Match]:
        """Every candidate match for one device, unranked."""
        found: List[Match] = []
        for is_compat, ids in ((False, hardware_ids), (True, compatible_ids)):
            for device_pos, device_id in enumerate(ids):
                for entry in self.by_id.get(device_id.lower(), ()):
                    found.append(entry.to_match(device_pos, is_compat))
        return found
