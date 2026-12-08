"""Harvest this machine into data/corpus.json.gz.

Reads the present device tree, the published INF directory, and the driver
store, then writes a redacted corpus so the same numbers can be reproduced
off the machine. Windows only; everything else in the project runs anywhere.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bindrank import corpus as corpus_mod
from bindrank.devices import anonymise, enumerate_devices, with_ground_truth
from bindrank.index import DEFAULT_INF_DIR, DriverIndex
from bindrank.osver import OsContext
from bindrank.store import DriverStore

DEFAULT_OUT = os.path.join("data", "corpus.json.gz")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--inf-dir", default=DEFAULT_INF_DIR)
    parser.add_argument("--keep-instance-ids", action="store_true",
                        help="do not redact instance ids (they can carry serials)")
    args = parser.parse_args()

    if not sys.platform.startswith("win"):
        print("collect_corpus needs Windows", file=sys.stderr)
        return 2

    os_ctx = OsContext.current()
    print("os: %s build %d.%d.%d product_type=%d" % (
        os_ctx.arch, os_ctx.major, os_ctx.minor, os_ctx.build, os_ctx.product_type))

    start = time.time()
    devices = enumerate_devices(present_only=True)
    ground_truth = with_ground_truth(devices)
    print("devices present: %d, with a recorded rank: %d (%.1fs)" % (
        len(devices), len(ground_truth), time.time() - start))

    start = time.time()
    index = DriverIndex.from_dir(args.inf_dir, os_ctx)
    print("infs scanned: %d, index entries: %d (%.1fs)" % (
        len(index.inf_names), index.entry_count, time.time() - start))
    for name, error in index.failed[:5]:
        print("  parse failed: %s (%s)" % (name, error))

    start = time.time()
    store = DriverStore.live()
    print("driver store: %d packages, %.1f MB, %d published names mapped (%.1fs)" % (
        len(store.sizes), store.total_size() / 1e6, len(store.packages), time.time() - start))

    records = ground_truth if args.keep_instance_ids else anonymise(ground_truth)
    payload = corpus_mod.freeze(records, index, store, meta={
        "inf_dir": args.inf_dir,
        "devices_present": len(devices),
        "collected_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "instance_ids": "kept" if args.keep_instance_ids else "redacted",
    })
    corpus_mod.save(payload, args.out)
    print("wrote %s (%.2f MB)" % (args.out, os.path.getsize(args.out) / 1e6))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
