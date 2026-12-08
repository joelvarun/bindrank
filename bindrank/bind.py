"""Pick the driver Windows would bind, and score that against the kernel.

Three strategies are offered on purpose. "rank" is the real selection rule.
"newest" and "specific" are what string matching can do without a rank model,
and they are the baselines the project is measured against.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from .devices import Device
from .index import DriverIndex
from .rank import Match, best_match, best_per_inf

STRATEGIES = ("rank", "newest", "specific")


def _newest_key(match: Match) -> tuple:
    return (
        tuple(-v for v in match.driver_date),
        tuple(-v for v in match.driver_version),
        match.inf,
    )


def _specific_key(match: Match) -> tuple:
    return (-len(match.device_id),) + _newest_key(match)


def select(matches: Sequence[Match], strategy: str = "rank") -> Optional[Match]:
    """Winner under one strategy, or None when no INF matched the device."""
    if not matches:
        return None
    if strategy == "rank":
        return best_match(matches)
    if strategy == "newest":
        return min(matches, key=_newest_key)
    if strategy == "specific":
        return min(matches, key=_specific_key)
    raise ValueError("unknown strategy: %s" % strategy)


@dataclass
class Binding:
    """What a strategy chose for one device."""

    device: Device
    match: Optional[Match]
    candidate_infs: int
    candidate_matches: int

    @property
    def inf(self) -> str:
        return self.match.inf if self.match else ""

    @property
    def rank(self) -> Optional[int]:
        return self.match.rank if self.match else None


def bind(index: DriverIndex, device: Device, strategy: str = "rank") -> Binding:
    matches = index.matches(device.hardware_ids, device.compatible_ids)
    return Binding(
        device=device,
        match=select(matches, strategy),
        candidate_infs=len({m.inf for m in matches}),
        candidate_matches=len(matches),
    )


def rank_of_recorded_binding(index: DriverIndex, device: Device) -> Optional[int]:
    """Rank our model gives the exact binding the kernel recorded.

    This is the strict test of the rank formula: same INF, same matched id,
    so the only thing being checked is the 32 bit value itself.
    """
    wanted_inf = (device.bound_inf or "").lower()
    wanted_id = (device.matching_device_id or "").lower()
    best: Optional[int] = None
    for match in index.matches(device.hardware_ids, device.compatible_ids):
        if match.inf == wanted_inf and match.device_id == wanted_id:
            if best is None or match.rank < best:
                best = match.rank
    return best


@dataclass
class Scorecard:
    """Aggregate agreement between a strategy and the kernel."""

    strategy: str
    total: int = 0
    inf_correct: int = 0
    id_correct: int = 0
    no_candidate: int = 0

    @property
    def inf_accuracy(self) -> float:
        return 100.0 * self.inf_correct / self.total if self.total else 0.0

    @property
    def id_accuracy(self) -> float:
        return 100.0 * self.id_correct / self.total if self.total else 0.0


def score(index: DriverIndex, devices: Sequence[Device], strategy: str = "rank") -> Scorecard:
    card = Scorecard(strategy=strategy)
    for device in devices:
        card.total += 1
        result = bind(index, device, strategy)
        if result.match is None:
            card.no_candidate += 1
            continue
        if result.match.inf == (device.bound_inf or "").lower():
            card.inf_correct += 1
            if result.match.device_id == (device.matching_device_id or "").lower():
                card.id_correct += 1
    return card


def rank_agreement(index: DriverIndex, devices: Sequence[Device]) -> Dict[str, int]:
    """How often our rank value equals the rank the kernel stored."""
    out = {"total": 0, "exact": 0, "not_in_index": 0, "mismatch": 0}
    for device in devices:
        out["total"] += 1
        ours = rank_of_recorded_binding(index, device)
        if ours is None:
            out["not_in_index"] += 1
        elif ours == device.recorded_rank:
            out["exact"] += 1
        else:
            out["mismatch"] += 1
    return out


def packages_needed(index: DriverIndex, devices: Sequence[Device]) -> List[str]:
    """INFs that must stay for every binding decision to be unchanged.

    Removing an INF can only change a decision if that INF was the winner, so
    the set of winners is both necessary and sufficient, which makes it the
    minimum binding preserving subset.
    """
    keep: List[str] = []
    for device in devices:
        result = bind(index, device, "rank")
        if result.match and result.match.inf not in keep:
            keep.append(result.match.inf)
    return sorted(keep)


def matching_infs(index: DriverIndex, devices: Sequence[Device]) -> List[str]:
    """Every INF that matches any present device, the string matching answer."""
    hits = set()
    for device in devices:
        for match in best_per_inf(index.matches(device.hardware_ids, device.compatible_ids)):
            hits.add(match.inf)
    return sorted(hits)
