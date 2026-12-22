import argparse
from pathlib import Path

import yaml

from src import dgis, discharges, model, stays

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
SAMPLE = ROOT / "data" / "sample"


def main():
    parser = argparse.ArgumentParser(description="Egresos hospitalarios de México")
    parser.add_argument("module", choices=["data", "stays", "model", "all"])
    parser.add_argument("--sample", action="store_true", help="usa data/sample/, sin red")
    args = parser.parse_args()

    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    if not args.sample:
        for year in config["years"]:
            dgis.download(year, RAW)
    con = discharges.load(config, SAMPLE if args.sample else RAW)
    discharges.print_quality(con)
    if args.module in ("stays", "all"):
        stays.print_summary(stays.analyze(config, con))
    if args.module in ("model", "all"):
        model.print_summary(model.analyze(config, con))


if __name__ == "__main__":
    main()
