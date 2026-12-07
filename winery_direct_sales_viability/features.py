"""Prepara el calendario y el índice a partir de un snapshot del Gold.

El índice utiliza como base 100 la venta media de los días abiertos de 2022.
Los importes originales no se incluyen en las variables resultantes.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from winery_direct_sales_viability.config import DATA_DIR
from winery_direct_sales_viability.snapshot import resolver_snapshot


def preparar_features(ruta: Path) -> pd.DataFrame:
    """Valida el Gold y devuelve un calendario diario indexado por fecha.

    Requiere ``fecha``, ``total`` y ``es_festivo``. El resultado contiene el
    índice y el indicador de festivo; los días con total cero se consideran
    cierres y su índice queda como NaN. El calendario conserva también esos días
    para que modelos temporales como SARIMAX mantengan su frecuencia diaria.

    La referencia de 2022 se mantiene aunque después se entrene con una ventana
    más corta. Se rechazan fechas duplicadas o ausentes, importes inválidos y
    festivos distintos de 0 y 1.
    """
    datos = pd.read_csv(ruta, encoding="utf-8-sig", dtype=str)
    faltantes = {"fecha", "total", "es_festivo"} - set(datos.columns)
    if faltantes:
        raise ValueError(f"Faltan columnas requeridas: {sorted(faltantes)}")
    fechas = pd.to_datetime(datos["fecha"], format="mixed", errors="coerce")
    texto = datos["total"].str.replace("€", "", regex=False).str.replace(" ", "", regex=False)
    espanol = texto.str.contains(",", na=False)
    texto.loc[espanol] = (
        texto.loc[espanol].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    )
    totales = pd.to_numeric(texto, errors="coerce")
    festivos = pd.to_numeric(datos["es_festivo"], errors="coerce")
    if fechas.isna().any() or fechas.duplicated().any():
        raise ValueError("Hay fechas inválidas o duplicadas en el Gold.")
    if not np.isfinite(totales).all() or totales.lt(0).any():
        raise ValueError("Hay totales no numéricos, infinitos o negativos en el Gold.")
    if not festivos.isin([0, 1]).all():
        raise ValueError("Los festivos deben ser 0 o 1.")
    orden = pd.DatetimeIndex(fechas).sort_values()
    if not orden.equals(pd.date_range(orden.min(), orden.max(), freq="D")):
        raise ValueError("El Gold debe contener una fila por fecha, sin huecos.")
    referencia = totales.loc[fechas.dt.year.eq(2022) & totales.gt(0)].mean()
    if not np.isfinite(referencia) or referencia <= 0:
        raise ValueError("No hay una referencia válida de días abiertos de 2022.")
    resultado = pd.DataFrame(
        {
            "fecha": fechas,
            "indice": (100 * totales / referencia).where(totales.gt(0)),
            "es_festivo": festivos.astype(int),
        }
    ).sort_values("fecha")
    return resultado.set_index("fecha").asfreq("D")


def main() -> None:
    """Exporta opcionalmente las features del snapshot a un CSV de índices."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot_id", help="SHA-256 del snapshot del Gold.")
    parser.add_argument(
        "--salida", type=Path, default=DATA_DIR / "processed" / "features_indices.csv"
    )
    args = parser.parse_args()
    features = preparar_features(resolver_snapshot(args.snapshot_id))
    args.salida.parent.mkdir(parents=True, exist_ok=True)
    features.to_csv(args.salida, index=True, encoding="utf-8-sig", date_format="%Y-%m-%d")
    print(f"Features de índice guardadas en {args.salida}.")


if __name__ == "__main__":
    main()
