"""Freeze a machine into a corpus file, and load one back.

A frozen corpus holds the device records, the index entries for every id those
devices declare, and the driver store sizes. That is enough to replay the
whole selection and pruning pipeline on any machine, Windows or not.
"""

from __future__ import annotations

import gzip
import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .devices import Device
from .index import DriverIndex, IndexEntry
from .osver import OsContext
from .store import DriverStore

CORPUS_VERSION = 1


def _entry_to_row(entry: IndexEntry) -> list:
    return [
        entry.inf,
        entry.install_section,
        entry.decoration,
        entry.device_id,
        entry.inf_pos,
        entry.feature_score,
        list(entry.driver_date),
        list(entry.driver_version),
        entry.provider,
    ]


def _row_to_entry(row: Sequence) -> IndexEntry:
    return IndexEntry(
        inf=row[0],
        install_section=row[1],
        decoration=row[2],
        device_id=row[3],
        inf_pos=int(row[4]),
        feature_score=int(row[5]),
        driver_date=tuple(row[6]),
        driver_version=tuple(row[7]),
        provider=row[8],
    )


@dataclass
class Corpus:
    """Devices, their candidate index, store sizes, and provenance."""

    devices: List[Device]
    index: DriverIndex
    store: DriverStore
    meta: Dict[str, object]

    @property
    def os_ctx(self) -> OsContext:
        return self.index.os_ctx


def device_ids(devices: Sequence[Device]) -> List[str]:
    seen = set()
    for device in devices:
        for value in list(device.hardware_ids) + list(device.compatible_ids):
            seen.add(value.lower())
    return sorted(seen)


def freeze(
    devices: Sequence[Device],
    index: DriverIndex,
    store: DriverStore,
    meta: Optional[Dict[str, object]] = None,
) -> dict:
    """Serialise the slice of a machine that the pipeline reads."""
    wanted = device_ids(devices)
    rows = []
    for device_id in wanted:
        for entry in index.by_id.get(device_id, ()):
            rows.append(_entry_to_row(entry))
    payload = {
        "version": CORPUS_VERSION,
        "os": index.os_ctx.to_dict(),
        "meta": dict(meta or {}),
        "devices": [d.to_dict() for d in devices],
        "entries": rows,
        "store": store.to_dict(),
    }
    payload["meta"].setdefault("inf_files_scanned", len(index.inf_names))
    payload["meta"].setdefault("index_entries_total", index.entry_count)
    payload["meta"].setdefault("index_entries_frozen", len(rows))
    return payload


def save(payload: dict, path: str) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    text = json.dumps(payload, separators=(",", ":"), sort_keys=False)
    if path.endswith(".gz"):
        with gzip.open(path, "wt", encoding="utf-8") as fh:
            fh.write(text)
    else:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)


def load(path: str) -> Corpus:
    if path.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            payload = json.load(fh)
    else:
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
    os_ctx = OsContext.from_dict(payload["os"])
    entries = [_row_to_entry(row) for row in payload["entries"]]
    index = DriverIndex.from_entries(entries, os_ctx)
    devices = [Device.from_dict(d) for d in payload["devices"]]
    store = DriverStore.from_dict(payload.get("store", {}))
    meta = dict(payload.get("meta", {}))
    meta.setdefault("version", payload.get("version"))
    return Corpus(devices=devices, index=index, store=store, meta=meta)
