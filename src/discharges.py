"""Carga y limpia los egresos en DuckDB."""

import shutil
import tempfile
import zipfile
from pathlib import Path

import duckdb

SQL = Path(__file__).resolve().parents[1] / "sql"


def load(config, zip_dir):
    """Devuelve una conexión con la tabla `discharges`, ya limpia, y la vista `quality`."""
    con = duckdb.connect()
    with tempfile.TemporaryDirectory() as folder:
        for year in config["years"]:
            with zipfile.ZipFile(zip_dir / f"ssa_egresos_{year}.zip") as archive:
                for name in ("Egresos", "Procedimientos"):
                    path = Path(folder) / name / f"{year}.txt"
                    path.parent.mkdir(exist_ok=True)
                    with archive.open(f"Registros/{name}.txt") as source, path.open("wb") as target:
                        shutil.copyfileobj(source, target)
        base = Path(folder).as_posix()
        con.execute("SET VARIABLE discharges_glob = ?", [f"{base}/Egresos/*.txt"])
        con.execute("SET VARIABLE procedures_glob = ?", [f"{base}/Procedimientos/*.txt"])
        con.execute("SET VARIABLE max_stay_days = ?", [config["max_stay_days"]])
        con.execute("SET VARIABLE long_stay_days = ?", [config["long_stay_days"]])
        con.execute((SQL / "clean.sql").read_text(encoding="utf-8"))
    return con


def print_quality(con):
    print(con.sql("SELECT * FROM quality ORDER BY year").df().round(2).to_string(index=False))
