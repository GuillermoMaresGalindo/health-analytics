import argparse
from pathlib import Path

import yaml

from src import dgis, discharges, insights, model, stays

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
SAMPLE = ROOT / "data" / "sample"
OUTPUT = ROOT / "output"


def main():
    parser = argparse.ArgumentParser(description="Egresos hospitalarios de México")
    parser.add_argument("module", choices=["data", "stays", "model", "all"],
                        help="solo `all` escribe el JSON, porque combina los dos análisis")
    parser.add_argument("--sample", action="store_true", help="usa data/sample/, sin red")
    args = parser.parse_args()

    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    if not args.sample:
        for year in config["years"]:
            dgis.download(year, RAW)
    con = discharges.load(config, SAMPLE if args.sample else RAW)
    discharges.print_quality(con)
    if args.module in ("stays", "all"):
        stays_result = stays.analyze(config, con)
        stays.print_summary(stays_result)
    if args.module in ("model", "all"):
        model_result = model.analyze(config, con)
        model.print_summary(model_result)
    if args.module == "all":
        # La muestra va a una carpeta aparte para no pisar los resultados reales.
        output = OUTPUT / "sample" if args.sample else OUTPUT
        source = "sample" if args.sample else "dgis"
        insights.write(
            insights.build_health(stays_result, model_result, config, source), output / "health.json"
        )


if __name__ == "__main__":
    main()
