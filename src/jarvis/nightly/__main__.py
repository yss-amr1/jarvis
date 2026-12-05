"""python -m jarvis.nightly [--dry-run] [--limit N] [--ignore-gate]"""
from __future__ import annotations

import argparse
import sys

from jarvis.config import load_config


def print_inventory(cfg) -> None:
    from jarvis.nightly.sources import inventory
    inv = inventory(cfg)
    print("Nightly indexer — dry run (nothing is read or sent anywhere)\n")
    for kind in ("image", "document", "audio", "transcript"):
        print(f"  {kind:10} {inv.counts.get(kind, 0):6} files  {inv.bytes.get(kind, 0) / 1e6:9.1f} MB")
    print(f"\n  estimated processing: {inv.est_seconds / 3600:.1f} h  ->  about {inv.est_nights} night(s) "
          f"(01:00-07:00 window)\n\n  busiest folders:")
    for d, n in inv.top_dirs:
        print(f"    {n:5}  {d}")


def main() -> int:
    from jarvis.util import utf8_stdout
    utf8_stdout()
    ap = argparse.ArgumentParser(prog="jarvis.nightly")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--ignore-gate", action="store_true")
    ap.add_argument("--source", type=__import__("pathlib").Path, help="index only this folder (testing)")
    a = ap.parse_args()
    cfg = load_config()
    if a.dry_run:
        print_inventory(cfg)
        return 0
    from jarvis.nightly.runner import main as run_main
    return run_main(cfg, limit=a.limit, ignore_gate=a.ignore_gate, source=a.source)


if __name__ == "__main__":
    sys.exit(main())
