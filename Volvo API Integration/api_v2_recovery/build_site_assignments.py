"""Rebuild site_assignments.json from a Volvo Connect asset export.

Usage:
    python build_site_assignments.py "C:/Users/<you>/Downloads/Caliber Mercantile - assets - 2026-12-02.xlsx"
    python build_site_assignments.py EXPORT.xlsx --all-statuses   # keep non-Active vehicles too

Only vehicles whose public group is a configured report site are assigned.
By default only 'Active' vehicles are kept (same rule as the Nov 18 manifest).
The previous manifest is printed as a per-site diff before it is replaced.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

from asset_group_sync import UNKNOWN_SITE, _clean, _digest, _group_names, read_asset_export

BASE = Path(__file__).resolve().parent
MANIFEST = BASE / "site_assignments.json"
SHIFTS = BASE / "shifts.json"


def build(export: Path, active_only: bool = True) -> dict:
    sites = [s for s in json.loads(SHIFTS.read_text(encoding="utf-8"))["sites"] if s != UNKNOWN_SITE]
    rows = read_asset_export(export)
    if len(rows) < 100:
        raise ValueError(f"Export has only {len(rows)} rows; refusing an incomplete fleet export")
    out = {site: [] for site in sites}
    seen: set[str] = set()
    for row in rows:
        vin = _clean(row.get("vin")).upper()
        groups = [g for g in _group_names(row.get("groups")) if g in out]
        if len(vin) != 17 or not groups:
            continue
        if len(groups) > 1:
            raise ValueError(f"VIN {vin} is in several report groups: {groups}")
        status = _clean(row.get("status")) or "-"
        if active_only and status != "Active":
            continue
        if vin in seen:
            raise ValueError(f"Duplicate VIN in export: {vin}")
        seen.add(vin)
        out[groups[0]].append({"vin": vin, "name": _clean(row.get("name")) or vin,
                               "service_status": status,
                               "service_subscriptions": _clean(row.get("subscriptions")) or "-"})
    empty = [s for s, v in out.items() if not v]
    if empty:
        raise ValueError(f"No vehicles for sites {empty}; check the export's Groups column")
    match = re.search(r"(\d{4}-\d{2}-\d{2})", export.name)
    return {
        "schema_version": 1,
        "effective_date": match.group(1) if match else date.today().isoformat(),
        "source_file": export.name,
        "source_sha256": _digest(export),
        "active_only": active_only,
        "sites": {s: {"count": len(v), "vehicles": sorted(v, key=lambda x: (x["name"].casefold(), x["vin"]))}
                  for s, v in out.items()},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", type=Path)
    ap.add_argument("--all-statuses", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    new = build(args.export, active_only=not args.all_statuses)
    old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"sites": {}}
    old_vins = {s: {v["vin"]: v["name"] for v in n["vehicles"]} for s, n in old["sites"].items()}
    for site, node in new["sites"].items():
        cur = {v["vin"]: v["name"] for v in node["vehicles"]}
        prev = old_vins.get(site, {})
        added = sorted(cur[v] for v in cur.keys() - prev.keys())
        removed = sorted(prev[v] for v in prev.keys() - cur.keys())
        print(f"{site}: {len(prev)} -> {len(cur)}  +{added}  -{removed}")
    print("total", sum(n["count"] for n in new["sites"].values()))
    if not args.dry_run:
        MANIFEST.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {MANIFEST}")


if __name__ == "__main__":
    main()
