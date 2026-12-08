"""The driver rank value Windows computes for a candidate match.

The rank is a 32 bit integer, and lower wins. Its layout, recovered from and
verified against the ranks the kernel records on real devices, is

    bits 16-23  FeatureScore of the install section (default 0xFF)
    bits 12-15  match class, see RANK_CLASS_NAMES below
    bits 8-11   position of the matched id inside the INF models line,
                counted from the first compatible id
    bits 0-7    position of the matched id inside the device id list

so a more specific match, a more trusted FeatureScore, and an earlier position
in either list all lower the rank.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_FEATURE_SCORE = 0xFF

CLASS_INF_HW_DEV_HW = 0
CLASS_INF_COMPAT_DEV_HW = 1
CLASS_INF_HW_DEV_COMPAT = 2
CLASS_INF_COMPAT_DEV_COMPAT = 3

RANK_CLASS_NAMES = {
    CLASS_INF_HW_DEV_HW: "inf hardware id vs device hardware id",
    CLASS_INF_COMPAT_DEV_HW: "inf compatible id vs device hardware id",
    CLASS_INF_HW_DEV_COMPAT: "inf hardware id vs device compatible id",
    CLASS_INF_COMPAT_DEV_COMPAT: "inf compatible id vs device compatible id",
}


def match_class(inf_pos: int, dev_is_compat: bool) -> int:
    """The two bit class describing which id list each side matched from."""
    return (2 if dev_is_compat else 0) | (1 if inf_pos > 0 else 0)


def compute_rank(feature_score: int, inf_pos: int, dev_pos: int, dev_is_compat: bool) -> int:
    """Pack a candidate match into the kernel's 32 bit rank."""
    cls = match_class(inf_pos, dev_is_compat)
    compat_pos = max(inf_pos - 1, 0) & 0xF
    return (
        ((feature_score & 0xFF) << 16)
        | (cls << 12)
        | (compat_pos << 8)
        | (dev_pos & 0xFF)
    )


def decode_rank(rank: int) -> Dict[str, int]:
    """Unpack a rank back into its fields, for reporting and for tests."""
    return {
        "feature_score": (rank >> 16) & 0xFF,
        "match_class": (rank >> 12) & 0xF,
        "inf_compat_pos": (rank >> 8) & 0xF,
        "device_pos": rank & 0xFF,
    }


def describe_rank(rank: int) -> str:
    parts = decode_rank(rank)
    name = RANK_CLASS_NAMES.get(parts["match_class"], "unknown class")
    return (
        "0x%08x feature_score=0x%02x %s inf_compat_pos=%d device_pos=%d"
        % (rank, parts["feature_score"], name, parts["inf_compat_pos"], parts["device_pos"])
    )


@dataclass(frozen=True)
class Match:
    """One INF device id that matched one device id, with its rank."""

    inf: str
    install_section: str
    decoration: str
    device_id: str
    inf_pos: int
    device_pos: int
    device_is_compat: bool
    feature_score: int
    driver_date: Tuple[int, int, int]
    driver_version: Tuple[int, ...]
    provider: str

    @property
    def rank(self) -> int:
        return compute_rank(
            self.feature_score, self.inf_pos, self.device_pos, self.device_is_compat
        )

    @property
    def match_class(self) -> int:
        return match_class(self.inf_pos, self.device_is_compat)

    def order_key(self) -> tuple:
        """Windows breaks a rank tie with the newer DriverVer, then version."""
        return (
            self.rank,
            tuple(-v for v in self.driver_date),
            tuple(-v for v in self.driver_version),
            self.inf,
        )


def best_match(matches: Iterable[Match]) -> Optional[Match]:
    """The match Windows would bind, or None when nothing matched."""
    ordered = sorted(matches, key=Match.order_key)
    return ordered[0] if ordered else None


def best_per_inf(matches: Sequence[Match]) -> List[Match]:
    """Lowest ranked match per INF, which is how a package is scored."""
    chosen: Dict[str, Match] = {}
    for match in matches:
        current = chosen.get(match.inf)
        if current is None or match.order_key() < current.order_key():
            chosen[match.inf] = match
    return sorted(chosen.values(), key=Match.order_key)
