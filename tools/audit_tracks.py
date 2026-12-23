"""Show what the title tracks do to the jobs already emailed.

    python tools/audit_tracks.py seen.json [--config config.yaml]

Reads the "company|title" keys under `emailed` and applies only title_exclude,
exclude_companies and tracks (no pay or location). Use it to tune the word lists.
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobscanner.config import load_config  # noqa: E402
from jobscanner.filters import priority_match, track_of  # noqa: E402


def audit(keys: list[str], cfg) -> tuple[list[str], dict[str, list[str]]]:
    """Split "company|title" keys into dropped ones and kept ones per track name."""
    spec, tracks = cfg.lists[0], cfg.criteria.tracks
    dropped, kept = [], defaultdict(list)
    for key in keys:
        company, _, title = key.partition("|")
        tier = track_of(title, tracks)
        if priority_match(company, cfg.criteria.exclude_companies) or any(
                w.lower() in title.lower() for w in spec.title_exclude) or tier is None:
            dropped.append(key)
        else:
            kept[tracks[tier].name].append(key)
    return dropped, kept


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("seen")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--samples", type=int, default=15)
    args = ap.parse_args()
    cfg = load_config(args.config)
    keys = [k for k in json.loads(Path(args.seen).read_text()).get("emailed", {}) if "|" in k and "://" not in k]
    dropped, kept = audit(keys, cfg)
    print(f"total {len(keys)}  dropped {len(dropped)}  kept {len(keys) - len(dropped)}\n")
    print(f"dropped, sample of {min(40, len(dropped))}:")
    step = max(1, len(dropped) // 40)
    for k in dropped[::step][:40]:
        print("  ", k)
    for tr in cfg.criteria.tracks:
        rows = kept.get(tr.name, [])
        print(f"\n{tr.name}{' (urgent)' if tr.urgent else ''}: {len(rows)}")
        for k in rows[:: max(1, len(rows) // args.samples)][: args.samples]:
            print("  ", k)


if __name__ == "__main__":
    main()
