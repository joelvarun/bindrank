"""bindrank: reproduce Windows driver binding decisions offline."""

from .bind import Binding, Scorecard, bind, packages_needed, rank_agreement, score, select
from .corpus import Corpus, freeze, load, save
from .devices import Device, anonymise, enumerate_devices, with_ground_truth
from .index import DriverIndex, IndexEntry
from .osver import Decoration, OsContext
from .rank import Match, compute_rank, decode_rank, describe_rank
from .store import DriverStore

__version__ = "1.0.0"

__all__ = [
    "Binding",
    "Corpus",
    "Decoration",
    "Device",
    "DriverIndex",
    "DriverStore",
    "IndexEntry",
    "Match",
    "OsContext",
    "Scorecard",
    "anonymise",
    "bind",
    "compute_rank",
    "decode_rank",
    "describe_rank",
    "enumerate_devices",
    "freeze",
    "load",
    "packages_needed",
    "rank_agreement",
    "save",
    "score",
    "select",
    "with_ground_truth",
]
