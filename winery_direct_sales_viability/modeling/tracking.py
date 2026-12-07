"""Centraliza la configuración local de MLflow y las rutas de salida."""

from __future__ import annotations

import os
from pathlib import Path

import mlflow

from winery_direct_sales_viability.config import DATA_DIR

EXPERIMENTO = "ventas-diarias"
NOMBRE_MODELO = "ventas-diarias"
DIRECTORIO = DATA_DIR / "mlflow"
SALIDAS = DATA_DIR / "salidas"


def configurar_mlflow(directorio: Path = DIRECTORIO) -> None:
    """Configura SQLite y los artefactos locales, y selecciona el experimento.

    Si el experimento aún no existe, lo crea. Usar otro directorio permite, por
    ejemplo, aislar las pruebas de la base y los artefactos reales.
    """
    directorio.mkdir(parents=True, exist_ok=True)
    uri = f"sqlite:///{(directorio / 'mlflow.db').resolve().as_posix()}"
    mlflow.set_tracking_uri(uri)
    cliente = mlflow.MlflowClient()
    experimento = cliente.get_experiment_by_name(EXPERIMENTO)
    if experimento is None:
        cliente.create_experiment(EXPERIMENTO, artifact_location=(directorio / "artefactos").resolve().as_uri())
    mlflow.set_experiment(EXPERIMENTO)
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
