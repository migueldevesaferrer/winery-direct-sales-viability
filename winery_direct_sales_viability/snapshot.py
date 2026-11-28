"""Versiona el Gold local sin modificar el archivo original.

Cada copia se identifica por el SHA-256 de su contenido y se anota en un catálogo.
Los demás scripts comprueban ese identificador antes de utilizar el snapshot.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from winery_direct_sales_viability.config import DATA_DIR

CATALOGO = DATA_DIR / "catalog.json"
SNAPSHOTS = DATA_DIR / "snapshots"


def sha256(ruta: Path) -> str:
    """Calcula el identificador SHA-256 leyendo el archivo por bloques."""
    digest = hashlib.sha256()
    with ruta.open("rb") as archivo:
        for bloque in iter(lambda: archivo.read(65536), b""):
            digest.update(bloque)
    return digest.hexdigest()


def leer_catalogo(catalogo: Path = CATALOGO) -> list[dict]:
    """Lee la lista de snapshots; si aún no existe el catálogo, devuelve una lista vacía."""
    if not catalogo.exists():
        return []
    with catalogo.open(encoding="utf-8") as archivo:
        entradas = json.load(archivo)
    if not isinstance(entradas, list):
        raise TypeError(f"El catálogo {catalogo} no contiene una lista de snapshots.")
    return entradas


def crear_snapshot(
    origen: Path, catalogo: Path = CATALOGO, snapshots: Path = SNAPSHOTS
) -> str:
    """Copia el Gold, actualiza el catálogo y devuelve el SHA-256 de la copia.

    Si ya existe una copia con el mismo contenido se reutiliza, previa comprobación.
    No se sobrescribe el Gold; la copia y el catálogo se guardan por separado.
    """
    if not origen.is_file():
        raise FileNotFoundError(f"No existe el dataset: {origen}")
    identificador = sha256(origen)
    snapshots.mkdir(parents=True, exist_ok=True)
    destino = snapshots / f"{identificador}.csv"
    if destino.exists():
        if sha256(destino) != identificador:
            raise ValueError("La copia existente no coincide con su identificador.")
    else:
        with tempfile.NamedTemporaryFile(dir=snapshots, delete=False) as archivo:
            temporal = Path(archivo.name)
        try:
            shutil.copyfile(origen, temporal)
            if sha256(temporal) != identificador:
                raise ValueError("El dataset cambió mientras se creaba el snapshot.")
            os.replace(temporal, destino)
        finally:
            temporal.unlink(missing_ok=True)

    entradas = leer_catalogo(catalogo)
    coincidencias = [entrada for entrada in entradas if entrada.get("id") == identificador]
    if len(coincidencias) > 1:
        raise ValueError("El catálogo contiene entradas duplicadas para el snapshot.")
    if not coincidencias:
        entradas.append(
            {
                "id": identificador,
                "archivo": destino.name,
                "origen": origen.name,
                "tamano_bytes": destino.stat().st_size,
                "creado_utc": datetime.now(UTC).isoformat(),
            }
        )
        catalogo.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=catalogo.parent, delete=False
        ) as archivo:
            temporal = Path(archivo.name)
            json.dump(entradas, archivo, ensure_ascii=False, indent=2)
            archivo.write("\n")
        try:
            os.replace(temporal, catalogo)
        finally:
            temporal.unlink(missing_ok=True)
    return identificador


def resolver_snapshot(
    identificador: str, catalogo: Path = CATALOGO, snapshots: Path = SNAPSHOTS
) -> Path:
    """Devuelve la ruta de un snapshot catalogado tras comprobar su integridad.

    Rechaza identificadores inválidos, entradas duplicadas o copias cuyo contenido
    no coincida con el hash. Así un run no utiliza inadvertidamente otros datos.
    """
    if len(identificador) != 64 or any(c not in "0123456789abcdef" for c in identificador):
        raise ValueError("El identificador del snapshot no es un SHA-256 válido.")
    entradas = [entrada for entrada in leer_catalogo(catalogo) if entrada.get("id") == identificador]
    if len(entradas) != 1 or entradas[0].get("archivo") != f"{identificador}.csv":
        raise ValueError("El snapshot no aparece una única vez en el catálogo.")
    ruta = snapshots / f"{identificador}.csv"
    if not ruta.is_file() or sha256(ruta) != identificador:
        raise ValueError("El snapshot falta o su contenido no coincide con el hash.")
    return ruta


def main() -> None:
    """Crea desde la línea de comandos el snapshot del archivo indicado."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origen", type=Path, help="Archivo Gold privado que se desea versionar.")
    args = parser.parse_args()
    print(f"Snapshot: {crear_snapshot(args.origen)}")


if __name__ == "__main__":
    main()
