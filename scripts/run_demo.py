"""Walk through what bindrank does, end to end, on the shipped corpus.

Four parts: explain one binding decision candidate by candidate, check the
rank model against every rank the kernel recorded, compare the two string
matching baselines, and compute the minimum binding preserving package set.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bindrank import corpus as corpus_mod
from bindrank.bind import (STRATEGIES, bind, matching_infs, packages_needed,
                           rank_agreement, score)
from bindrank.rank import best_per_inf, describe_rank

DEFAULT_CORPUS = os.path.join("data", "corpus.json.gz")
RULE = "-" * 78


def banner(text: str) -> None:
    print("\n" + RULE)
    print(text)
    print(RULE)


def explain(corpus, device) -> None:
    """Print every candidate for one device, in the order Windows ranks them."""
    print("device      : %s" % device.description)
    print("class       : %s" % device.class_name)
    print("hardware ids:")
    for position, value in enumerate(device.hardware_ids):
        print("  [%d] %s" % (position, value))
    print("compatible ids:")
    for position, value in enumerate(device.compatible_ids):
        print("  [%d] %s" % (position, value))
    matches = corpus.index.matches(device.hardware_ids, device.compatible_ids)
    print("\ncandidates, best first:")
    for match in best_per_inf(matches):
        print("  %-16s %s" % (match.inf, describe_rank(match.rank)))
        print("      matched %s via %s, section %s, provider %s"
              % (match.device_id,
                 "compatible id" if match.device_is_compat else "hardware id",
                 match.install_section, match.provider or "unknown"))
    chosen = bind(corpus.index, device, "rank")
    print("\nbindrank picks : %s  rank 0x%08x" % (chosen.inf, chosen.rank))
    print("windows bound  : %s  rank 0x%08x" % (device.bound_inf, device.recorded_rank))
    print("agreement      : %s" % ("yes" if chosen.inf == device.bound_inf.lower() else "no"))


def pick_demo_device(corpus):
    """A contested device, where several packages match at different ranks."""
    best = None
    for device in corpus.devices:
        matches = corpus.index.matches(device.hardware_ids, device.compatible_ids)
        packages = {m.inf for m in matches}
        ranks = {m.rank for m in matches}
        if len(packages) < 2 or len(ranks) < 2:
            continue
        agrees = bind(corpus.index, device, "rank").inf == device.bound_inf.lower()
        key = (1 if agrees else 0, len(ranks), len(packages))
        if best is None or key > best[0]:
            best = (key, device)
    return best[1] if best else corpus.devices[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default=DEFAULT_CORPUS)
    args = parser.parse_args()

    corpus = corpus_mod.load(args.corpus)
    meta = corpus.meta
    banner("corpus")
    print("devices with a recorded rank : %d" % len(corpus.devices))
    print("published infs scanned       : %s" % meta.get("inf_files_scanned", "?"))
    print("index entries on this os     : %s" % meta.get("index_entries_total", "?"))
    print("driver store packages        : %d" % len(corpus.store.sizes))
    print("os                           : %d.%d.%d %s" % (
        corpus.os_ctx.major, corpus.os_ctx.minor, corpus.os_ctx.build, corpus.os_ctx.arch))
    print("collected                    : %s" % meta.get("collected_utc", "?"))

    banner("1. one binding decision, explained")
    explain(corpus, pick_demo_device(corpus))

    banner("2. does the model reproduce the rank the kernel stored")
    agree = rank_agreement(corpus.index, corpus.devices)
    print("exact 32 bit rank match : %d of %d" % (agree["exact"], agree["total"]))
    print("value mismatch          : %d" % agree["mismatch"])
    print("pair missing from index : %d" % agree["not_in_index"])

    banner("3. picking the winner without a rank model")
    labels = {
        "newest": "newest DriverVer among all matching infs",
        "specific": "longest matched id, then newest DriverVer",
        "rank": "the rank model",
    }
    for strategy in STRATEGIES:
        card = score(corpus.index, corpus.devices, strategy)
        print("%-9s %5.1f%%  (%d of %d)   %s" % (
            strategy, card.inf_accuracy, card.inf_correct, card.total, labels[strategy]))

    stale = []
    ties = 0
    for device in corpus.devices:
        result = bind(corpus.index, device, "rank")
        if result.match and result.match.inf != device.bound_inf.lower():
            if result.match.rank < device.recorded_rank:
                stale.append((device, result.match))
            elif result.match.rank == device.recorded_rank:
                ties += 1
    print("\ndevices whose store now holds a strictly lower ranked package: %d" % len(stale))
    for device, match in stale[:3]:
        print("  %-30s bound %-12s 0x%08x -> available %-12s 0x%08x" % (
            device.description[:30], device.bound_inf, device.recorded_rank,
            match.inf, match.rank))
    if len(stale) > 3:
        print("  ... and %d more" % (len(stale) - 3))
    print("devices where two packages tie on rank and the tie broke the other way: %d" % ties)

    banner("4. minimum binding preserving package set")
    keep = packages_needed(corpus.index, corpus.devices)
    any_match = matching_infs(corpus.index, corpus.devices)
    store = corpus.store
    whole = store.total_size()
    print("whole driver store      : %7.1f MB  %3d packages" % (whole / 1e6, len(store.sizes)))
    print("matches any device      : %7.1f MB  %3d packages" % (
        store.total_size(any_match) / 1e6, len(any_match)))
    print("needed to keep bindings : %7.1f MB  %3d packages" % (
        store.total_size(keep) / 1e6, len(keep)))
    saved = store.total_size(any_match) - store.total_size(keep)
    print("\nevery kept package is the sole winner of at least one device, so the set")
    print("is both necessary and sufficient: %.1f MB smaller than keeping every" % (saved / 1e6))
    print("package that merely matches something.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
