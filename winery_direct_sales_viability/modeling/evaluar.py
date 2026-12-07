"""Compara días abiertos y prepara CSV de índices para el dashboard.

El entrenamiento utiliza estas funciones directamente; no es necesario ejecutar
este módulo por separado. Los archivos derivados de datos reales son sensibles.
"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd


def metricas(datos: pd.DataFrame) -> dict[str, float]:
    """Calcula MAE, MAPE, WAPE y sesgo a partir de índices reales y predichos.

    WAPE divide la suma de errores absolutos diarios entre la suma de los índices
    reales; no es el error neto del total. El sesgo es la media de predicción
    menos realidad, en puntos de índice. Los valores reales deben ser positivos.
    """
    reales = datos["indice_real"]
    predichos = datos["indice_predicho"]
    if datos.empty or not np.isfinite(reales).all() or reales.le(0).any() or not np.isfinite(predichos).all():
        raise ValueError("La evaluación requiere índices reales positivos y predicciones finitas.")
    error = predichos - reales
    return {
        "dias_abiertos": len(datos),
        "mae_indice": float(error.abs().mean()),
        "mape_pct": float(100 * error.abs().div(reales).mean()),
        "wape_pct": float(100 * error.abs().sum() / reales.sum()),
        "sesgo_indice": float(error.mean()),
    }


def comparar(reales: pd.DataFrame, predicciones: pd.DataFrame) -> pd.DataFrame:
    """Une predicciones y realidad por fecha, evaluando solo los días abiertos.

    Exige exactamente una predicción para cada día abierto observado. Los cierres
    se reconocen por tener el índice real ausente y no entran en las métricas.
    """
    observados = reales.loc[reales["indice"].notna(), ["indice"]].rename(columns={"indice": "indice_real"})
    comparacion = predicciones.merge(observados.rename_axis("fecha"), on="fecha", how="inner", validate="one_to_one")
    if comparacion.empty or len(comparacion) != len(observados):
        raise ValueError("No hay días abiertos o faltan predicciones para evaluarlos.")
    metricas(comparacion)
    return comparacion


def guardar_csv(datos: pd.DataFrame, destino: Path) -> None:
    """Escribe un CSV UTF-8 con BOM y sustituye el destino al terminar la escritura."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8-sig", newline="", dir=destino.parent,
            suffix=".csv", delete=False,
        ) as archivo:
            temporal = Path(archivo.name)
            datos.to_csv(archivo, index=False, date_format="%Y-%m-%d")
            archivo.flush()
            # El propietario del directorio montado debe poder leer el CSV privado.
            if os.name == "posix" and os.geteuid() == 0:
                propietario = destino.parent.stat().st_uid
                if propietario != 0:
                    os.fchown(archivo.fileno(), propietario, -1)
        os.replace(temporal, destino)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


def anadir_csv(datos: pd.DataFrame, destino: Path) -> None:
    """Acumula resultados con el mismo esquema, rechazando identificadores de run repetidos.

    La comprobación y escritura no están sincronizadas entre procesos: no se
    deben ejecutar varios entrenamientos simultáneos sobre los mismos CSV.
    """
    if destino.exists():
        previo = pd.read_csv(destino, encoding="utf-8-sig")
        if list(previo.columns) != list(datos.columns):
            raise ValueError(f"El esquema existente de {destino} no coincide con la exportación.")
        if set(previo["run_id"]) & set(datos["run_id"]):
            raise ValueError(f"El run ya existe en {destino}.")
        datos = pd.concat([previo, datos], ignore_index=True)
    guardar_csv(datos, destino)
