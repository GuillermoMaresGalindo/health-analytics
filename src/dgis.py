"""Descarga los egresos hospitalarios abiertos de la Secretaría de Salud (DGIS)."""

import zipfile

import requests

URL = "http://www.dgis.salud.gob.mx/descargas/datosabiertos/egresos/ssa_egresos_{year}.zip"


def download(year, raw_dir):
    path = raw_dir / f"ssa_egresos_{year}.zip"
    if path.exists():
        print(f"{year}: ya descargado")
        return

    print(f"{year}: descargando...", flush=True)
    # Escribir y renombrar evita dejar un zip a medias si se interrumpe la descarga.
    partial = path.with_suffix(".part")
    with requests.get(URL.format(year=year), stream=True, timeout=60) as response:
        response.raise_for_status()
        with partial.open("wb") as file:
            for chunk in response.iter_content(1 << 20):
                file.write(chunk)
    if not zipfile.is_zipfile(partial):
        raise RuntimeError(f"La descarga de {year} no es un zip válido: {partial}")
    partial.replace(path)
