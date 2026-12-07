"""Ejecuta y reanuda el flujo local de evaluación, registro y previsión."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import mlflow
import pandas as pd

from winery_direct_sales_viability.config import DATA_DIR, PROJ_ROOT
from winery_direct_sales_viability.features import preparar_features
from winery_direct_sales_viability.modeling import dashboard, predict, register, train
from winery_direct_sales_viability.modeling.evaluar import guardar_csv
from winery_direct_sales_viability.modeling.tracking import (
    SALIDAS,
    configurar_mlflow,
)
from winery_direct_sales_viability.snapshot import crear_snapshot, resolver_snapshot

ESTADO = DATA_DIR / "estado_flujo.json"


def firma_codigo() -> str:
    """Identifica el código y las dependencias usados para los resultados."""
    paquete = PROJ_ROOT / "winery_direct_sales_viability"
    archivos = [
        paquete / "config.py",
        paquete / "features.py",
        paquete / "snapshot.py",
        *sorted((paquete / "modeling").glob("*.py")),
        PROJ_ROOT / "uv.lock",
    ]
    digest = hashlib.sha256()
    for archivo in archivos:
        digest.update(archivo.relative_to(PROJ_ROOT).as_posix().encode("utf-8"))
        digest.update(archivo.read_bytes())
    return digest.hexdigest()


def guardar_estado(estado: dict) -> None:
    """Guarda el progreso de forma atómica tras cada paso completado."""
    ESTADO.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=ESTADO.parent, delete=False
    ) as archivo:
        temporal = Path(archivo.name)
        json.dump(estado, archivo, ensure_ascii=False, indent=2)
    try:
        os.replace(temporal, ESTADO)
    finally:
        temporal.unlink(missing_ok=True)


def cargar_estado(snapshot: str, firma: str) -> dict:
    """Reutiliza el progreso únicamente con los mismos datos, código y dependencias."""
    if ESTADO.exists():
        with ESTADO.open(encoding="utf-8") as archivo:
            estado = json.load(archivo)
        if estado["snapshot"] == snapshot and estado["firma"] == firma:
            return estado
    return {"snapshot": snapshot, "firma": firma, "evaluaciones": {}}


def comprobar_evaluacion(cliente: mlflow.MlflowClient, run_id: str, snapshot: str) -> None:
    """Comprueba que un resultado reanudado y sus CSV siguen disponibles."""
    run = cliente.get_run(run_id)
    if (
        run.info.status != "FINISHED"
        or run.data.params.get("snapshot_id") != snapshot
        or "test_2025_wape_pct" not in run.data.metrics
    ):
        raise ValueError(f"La evaluación guardada {run_id} no está completa.")
    for nombre in ("metricas.csv", "predicciones_evaluacion.csv"):
        ruta = SALIDAS / nombre
        if not ruta.is_file() or run_id not in set(pd.read_csv(ruta, usecols=["run_id"])["run_id"]):
            raise ValueError(f"Falta el resultado de {run_id} en {ruta}.")


def ejecutar(origen: Path, inicio: str, fin: str) -> None:
    """Ejecuta los experimentos pendientes y genera el forecast del champion."""
    primera, ultima = pd.Timestamp(inicio), pd.Timestamp(fin)
    if (
        pd.isna(primera) or pd.isna(ultima)
        or primera != primera.normalize() or ultima != ultima.normalize()
        or primera <= pd.Timestamp("2025-12-31") or primera > ultima
    ):
        raise ValueError("El forecast requiere fechas sin hora posteriores a 2025 y en orden.")

    snapshot = crear_snapshot(origen)
    datos = preparar_features(resolver_snapshot(snapshot))
    if datos.index.min() != pd.Timestamp("2022-01-01") or datos.index.max() < pd.Timestamp("2025-12-31"):
        raise ValueError("Los experimentos requieren el calendario completo de 2022 a 2025.")
    ruta_features = DATA_DIR / "processed" / "features_indices.csv"
    ruta_features.parent.mkdir(parents=True, exist_ok=True)
    datos.to_csv(ruta_features, index=True, encoding="utf-8-sig", date_format="%Y-%m-%d")
    configurar_mlflow()
    cliente = mlflow.MlflowClient()
    estado = cargar_estado(snapshot, firma_codigo())
    evaluaciones = estado["evaluaciones"]
    for familia, configuracion, ventana in train.configuraciones():
        clave = json.dumps([familia, configuracion, ventana], ensure_ascii=False)
        if clave in evaluaciones:
            comprobar_evaluacion(cliente, evaluaciones[clave], snapshot)
            print(f"Evaluación ya completada: {familia} / {configuracion} / {ventana}", flush=True)
        else:
            evaluaciones[clave] = train.ejecutar(datos, snapshot, familia, configuracion, ventana, True)
            guardar_estado(estado)

    register.actualizar_candidatos(datos, snapshot)

    resultado = predict.predecir(inicio, fin, "champion")
    guardar_csv(resultado, SALIDAS / "forecast.csv")
    print(f"Forecast de {len(resultado)} fechas guardado en {SALIDAS / 'forecast.csv'}.", flush=True)
    dashboard.exportar(datos, snapshot, SALIDAS)


def main() -> None:
    """Recibe el Gold y el periodo de previsión que proporciona Compose."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datos", type=Path, required=True)
    parser.add_argument("--inicio", required=True)
    parser.add_argument("--fin", required=True)
    args = parser.parse_args()
    ejecutar(args.datos, args.inicio, args.fin)


if __name__ == "__main__":
    main()
