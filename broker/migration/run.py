"""Command line for the standard import.

  python -m broker.migration.run template broker_import.xlsx
  python -m broker.migration.run load broker_import.xlsx --dry-run        # check only
  python -m broker.migration.run load broker_import.xlsx                  # load (add --partial to skip bad rows)

Run it from the Velora workspace folder, with --site NAME or --company ID as for other Velora commands.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from broker.migration import standard as S


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="broker.migration.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("template", help="write a blank workbook with the right sheets and headings"); t.add_argument("file")
    ld = sub.add_parser("load", help="check, and load, a filled workbook or CSV")
    ld.add_argument("file"); ld.add_argument("--dry-run", action="store_true", help="check and report; write nothing")
    ld.add_argument("--partial", action="store_true", help="load the good rows even if some rows have problems")
    ld.add_argument("--sheet", choices=list(S.SHEETS), help="what a CSV file contains")
    ld.add_argument("--opening-date", help="date of the opening balances, YYYY-MM-DD (default today)")
    ld.add_argument("--reference", default="BROKER-IMPORT-OPENING")
    for a in ("--workspace", "--site", "--company"):
        ld.add_argument(a)
    a = ap.parse_args(argv)
    if a.cmd == "template":
        S.write_template(Path(a.file)); print(f"Wrote {a.file}"); return 0
    from velora.cli import _data_context
    from broker.migration.loader import run
    site, c1, c2 = _data_context(a)
    with c1, c2:
        site.load()
        rep = run(Path(a.file), a.sheet, dry_run=a.dry_run, partial=a.partial, opening_date=date.fromisoformat(a.opening_date) if a.opening_date else None, reference=a.reference)
    print(("DRY RUN, nothing was saved. " if a.dry_run else "") + f"{'Would create' if a.dry_run else 'Created'}: {rep['created'] or 'nothing'}. Already there (skipped): {rep['skipped'] or 'nothing'}.")
    for n in rep["notes"]:
        print("  note:", n)
    for e in rep["errors"][:50]:
        print(f"  {e['sheet']} row {e['row']}: {e['message']}")
    if len(rep["errors"]) > 50:
        print(f"  ... and {len(rep['errors']) - 50} more")
    return 1 if rep["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
