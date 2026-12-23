"""Check that candidate company career-site entries really fetch.

Usage: python tools/probe_sites.py candidates.yaml [--workers 6]

The file is a YAML list of entries shaped like config.yaml's company_sites.sites
({company: X, greenhouse: board}, {company: Y, workday: URL}, ...). Each is run through
the real fetcher in jobscanner/sites.py with title_require [intern, co-op].

The fetchers normally drop jobs older than RECENT, which would make a healthy board look
empty. The probe widens RECENT and keeps undated Workday jobs, so the count is "intern/co-op
titles on the board right now", not "posted this week". Oracle sites only read their newest
~500 requisitions, so their count is a floor.

Per entry: OK <n> (3 sample titles) | EMPTY (valid board, 0 interns among N jobs) | FAIL <error>.
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobscanner import sites  # noqa: E402
from jobscanner.config import ListSpec  # noqa: E402
from jobscanner.source import new_session  # noqa: E402

REQUIRE = ["intern", "co-op"]
SAMPLES = 3
KEYS = ("workday", "greenhouse", "lever", "ashby", "oracle", "careers")

# Make age irrelevant: wide window, and Workday's "30+ Days Ago" counts as now.
sites.RECENT = timedelta(days=36500)
_real_posted = sites.workday_posted
sites.workday_posted = lambda text, now: _real_posted(text, now) or now


def probe(entry: dict) -> tuple[str, str]:
    """Return (company, one-line result)."""
    company = str(entry.get("company") or "?")
    kinds = [k for k in KEYS if entry.get(k)]
    if not company or len(kinds) != 1:
        return company, "FAIL entry needs a company and exactly one of " + "/".join(KEYS)
    spec = ListSpec(key="probe", title_require=REQUIRE, **{k: entry[k] for k in ["company", *kinds]})
    seen: list[str] = []
    total = [0]

    def wants(title: str) -> bool:
        total[0] += 1
        if ListSpec.wants(spec, title):
            seen.append(title)
        return len(seen) <= SAMPLES  # keep detail fetches to a handful per board

    spec.wants = wants
    for attempt in range(4):
        try:
            sites.fetch_site(new_session(), spec, now=datetime.now(timezone.utc))
            break
        except Exception as e:  # noqa: BLE001 - any failure is the answer here
            if "429" in str(e) and attempt < 3:  # rate limited: back off, then retry
                seen.clear()
                total[0] = 0
                time.sleep(15 * (attempt + 1))
                continue
            return company, f"FAIL {type(e).__name__}: {str(e)[:150]}"
    if not seen:
        return company, f"EMPTY (valid board, 0 interns among {total[0]} jobs seen)"
    return company, f"OK {len(seen)} | " + " | ".join(seen[:SAMPLES])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("candidates", type=Path)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    entries = yaml.safe_load(args.candidates.read_text()) or []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for fut in as_completed([pool.submit(probe, e) for e in entries]):
            company, line = fut.result()
            print(f"{company}: {line}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
