"""Stage 16 - export the data snapshot read by the web API.

Reads : data/processed/returns_pln.csv, returns_local.csv, selection.csv (stages 02-03)
Writes: snapshot/ (pln.csv.gz, local.csv.gz, meta.csv, catalog.json, manifest.json). The folder is git-ignored and NEVER served:
        users of the site only receive results.
Run   : python pipeline/16_export_snapshot.py   (after stages 01-03; repeat when the data are refreshed)
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from prm.config import DEFAULT_SETTINGS_PATH, load_data_settings  # noqa: E402
from prm.service.snapshot import SnapshotError, export_snapshot  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--settings", default=str(DEFAULT_SETTINGS_PATH))
    ap.add_argument("--out", default="snapshot")
    a = ap.parse_args(argv)
    processed = Path(load_data_settings(a.settings).processed_dir)
    try:
        m = export_snapshot(processed, a.out)
    except SnapshotError as exc:
        print(exc)
        return 1
    print(f"Snapshot written to {a.out}/: {m['n_assets']} series, {m['n_days']} days, data up to {m['as_of']}.")
    print("Start the site on it with:  PRM_SNAPSHOT=snapshot python -m prm.service.serve")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
