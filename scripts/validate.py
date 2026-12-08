"""Score the rank model against the ranks Windows recorded.

Two separate questions are answered. First, does the model reproduce the exact
32 bit rank for the binding the kernel already made. Second, given every
published INF as a candidate, does the model pick the INF the kernel picked,
and do the string matching baselines pick it too.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bindrank import corpus as corpus_mod
from bindrank.bind import (STRATEGIES, bind, matching_infs, packages_needed,
                           rank_agreement, rank_of_recorded_binding, score)
from bindrank.rank import RANK_CLASS_NAMES, describe_rank

DEFAULT_CORPUS = os.path.join("data", "corpus.json.gz")


def load_corpus(path: str, live: bool):
    if live:
        from bindrank.devices import enumerate_devices, with_ground_truth
        from bindrank.index import DriverIndex
        from bindrank.osver import OsContext
        from bindrank.store import DriverStore
        os_ctx = OsContext.current()
        devices = with_ground_truth(enumerate_devices(True))
        index = DriverIndex.from_dir(os_ctx=os_ctx)
        return corpus_mod.Corpus(devices, index, DriverStore.live(), {"source": "live"})
    return corpus_mod.load(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default=DEFAULT_CORPUS)
    parser.add_argument("--live", action="store_true", help="read this machine instead")
    parser.add_argument("--json-out", default="")
    parser.add_argument("--show", type=int, default=6, help="example disagreements to print")
    args = parser.parse_args()

    corpus = load_corpus(args.corpus, args.live)
    devices = corpus.devices
    index = corpus.index
    print("corpus: %d devices, %d index entries, os build %d.%d.%d %s" % (
        len(devices), index.entry_count, corpus.os_ctx.major, corpus.os_ctx.minor,
        corpus.os_ctx.build, corpus.os_ctx.arch))

    agree = rank_agreement(index, devices)
    print("\nrank reproduction (same inf, same matched id)")
    print("  exact 32 bit match : %d of %d" % (agree["exact"], agree["total"]))
    print("  pair not in index  : %d" % agree["not_in_index"])
    print("  value mismatch     : %d" % agree["mismatch"])

    cards = {}
    print("\nwinner selection over all %d published infs" % len(index.inf_names))
    for strategy in STRATEGIES:
        card = score(index, devices, strategy)
        cards[strategy] = card
        print("  %-9s inf correct %3d/%d (%5.1f%%)  id correct %3d/%d  no candidate %d" % (
            strategy, card.inf_correct, card.total, card.inf_accuracy,
            card.id_correct, card.total, card.no_candidate))

    classes = {}
    for device in devices:
        cls = (device.recorded_rank >> 12) & 0xF
        classes[cls] = classes.get(cls, 0) + 1
    print("\nrecorded match classes")
    for cls in sorted(classes):
        print("  %d  %-44s %d" % (cls, RANK_CLASS_NAMES.get(cls, "?"), classes[cls]))

    scores = {}
    for device in devices:
        fs = (device.recorded_rank >> 16) & 0xFF
        scores[fs] = scores.get(fs, 0) + 1
    print("\nfeature scores in play: " + ", ".join(
        "0x%02x x%d" % (k, v) for k, v in sorted(scores.items())))

    shown = 0
    print("\ndisagreements under the rank strategy")
    for device in devices:
        result = bind(index, device, "rank")
        if result.match and result.match.inf == (device.bound_inf or "").lower():
            continue
        shown += 1
        if shown > args.show:
            continue
        print("  %s [%s]" % (device.description[:52], device.class_name))
        print("    kernel : %-16s %s" % (device.bound_inf, describe_rank(device.recorded_rank)))
        if result.match:
            print("    model  : %-16s %s" % (result.match.inf, describe_rank(result.match.rank)))
            print("    reason : lower ranked package present in the store today")
        else:
            print("    model  : no candidate in the index")
    print("  total disagreements: %d" % shown)

    keep = packages_needed(index, devices)
    any_match = matching_infs(index, devices)
    store = corpus.store
    print("\ndriver payload")
    print("  whole store            : %6.1f MB across %d packages" % (
        store.total_size() / 1e6, len(store.sizes)))
    print("  matches any device     : %6.1f MB across %d infs" % (
        store.total_size(any_match) / 1e6, len(any_match)))
    print("  binding preserving set : %6.1f MB across %d infs" % (
        store.total_size(keep) / 1e6, len(keep)))

    if args.json_out:
        payload = {
            "devices": len(devices),
            "rank_agreement": agree,
            "strategies": {k: {"inf_correct": v.inf_correct, "total": v.total,
                               "inf_accuracy": v.inf_accuracy,
                               "id_correct": v.id_correct,
                               "no_candidate": v.no_candidate} for k, v in cards.items()},
            "classes": classes,
            "feature_scores": scores,
            "payload_bytes": {
                "store": store.total_size(),
                "matching": store.total_size(any_match),
                "minimal": store.total_size(keep),
            },
            "packages": {"store": len(store.sizes), "matching": len(any_match),
                         "minimal": len(keep)},
            "infs_scanned": len(index.inf_names),
            "index_entries": index.entry_count,
            "meta": corpus.meta,
        }
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=1)
        print("\nwrote %s" % args.json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
