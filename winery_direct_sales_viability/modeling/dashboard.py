"""Prepara los tres CSV resumidos para la página de modelos de Power BI."""

from __future__ import annotations

from pathlib import Path

import mlflow
import pandas as pd

from winery_direct_sales_viability.features import preparar_features
from winery_direct_sales_viability.modeling import predict, register
from winery_direct_sales_viability.modeling.evaluar import guardar_csv, metricas
from winery_direct_sales_viability.modeling.modelos import DIAS
from winery_direct_sales_viability.modeling.tracking import (
    NOMBRE_MODELO,
    SALIDAS,
    configurar_mlflow,
)
from winery_direct_sales_viability.snapshot import resolver_snapshot


def exportar(datos: pd.DataFrame, snapshot_id: str, salidas: Path = SALIDAS) -> None:
    """Exporta evaluaciones comparables de 2025 y la previsión semanal actual."""
    evaluaciones = register.evaluar_candidatos(snapshot_id, datos)
    por_run = {evaluacion.run_id: evaluacion for evaluacion in evaluaciones}
    cliente = mlflow.MlflowClient()
    alias = {}
    versiones = {}
    for papel in ("champion", "challenger"):
        version = cliente.get_model_version_by_alias(NOMBRE_MODELO, papel)
        run = cliente.get_run(version.run_id)
        evaluacion_id = run.data.tags["run_evaluacion_id"]
        evaluacion = por_run.get(evaluacion_id)
        if evaluacion is None or not register.version_coincide(version, snapshot_id, evaluacion):
            raise ValueError(f"El {papel} no corresponde a una evaluación comparable del snapshot.")
        alias[papel] = evaluacion
        versiones[papel] = run
    if alias["champion"].run_id == alias["challenger"].run_id:
        raise ValueError("Champion y challenger deben corresponder a evaluaciones distintas.")

    elegidas = [alias["champion"], alias["challenger"]]
    for familia in register.CONFIGURACIONES:
        candidatos = [evaluacion for evaluacion in evaluaciones if evaluacion.familia == familia]
        if not candidatos:
            print(f"No hay evaluaciones comparables de {familia} para el dashboard.")
            continue
        mejor_wape = min(evaluacion.wape for evaluacion in candidatos)
        mejor = next(
            (evaluacion for evaluacion in elegidas
             if evaluacion.familia == familia and evaluacion.wape == mejor_wape),
            next(evaluacion for evaluacion in candidatos if evaluacion.wape == mejor_wape),
        )
        if mejor.run_id not in {evaluacion.run_id for evaluacion in elegidas}:
            elegidas.append(mejor)
    elegidas[2:] = sorted(elegidas[2:], key=lambda evaluacion: evaluacion.wape)

    resumen, detalles = [], []
    for evaluacion in elegidas:
        papel = next(
            (nombre for nombre, elegida in alias.items() if elegida.run_id == evaluacion.run_id),
            "mejor_familia",
        )
        resultado = metricas(evaluacion.predicciones)
        resumen.append({
            "run_id": evaluacion.run_id,
            "snapshot_id": snapshot_id,
            "familia": evaluacion.familia,
            "configuracion": evaluacion.configuracion,
            "ventana": evaluacion.ventana,
            "papel": papel,
            "wape_pct": resultado["wape_pct"],
            "mape_pct": resultado["mape_pct"],
            "sesgo_indice": resultado["sesgo_indice"],
        })
        detalle = evaluacion.predicciones[["fecha", "indice_real", "indice_predicho"]].copy()
        detalle.insert(0, "run_id", evaluacion.run_id)
        detalles.append(detalle)

    champion = versiones["champion"]
    if (champion.data.params["familia"], champion.data.params["configuracion"]) != (
        "Baseline", "Mediana día semanal",
    ):
        raise ValueError("La previsión semanal requiere el champion de mediana por día semanal.")
    inicio = pd.Timestamp(champion.data.params["fin_entrenamiento"]) + pd.Timedelta(days=1)
    fin = inicio + pd.Timedelta(days=6)
    semanal = predict.predecir(inicio.strftime("%Y-%m-%d"), fin.strftime("%Y-%m-%d"), "champion")
    fechas = pd.DatetimeIndex(semanal["fecha"])
    if not fechas.equals(pd.date_range(inicio, fin, freq="D")):
        raise ValueError("La previsión semanal debe contener siete fechas consecutivas.")
    semanal = semanal[["fecha", "indice_predicho"]].copy()
    semanal["dia_semana_numero"] = semanal["fecha"].dt.day_of_week + 1
    semanal["dia_semana"] = semanal["dia_semana_numero"].map(dict(enumerate(DIAS, start=1)))
    semanal = semanal.sort_values("dia_semana_numero")[
        ["dia_semana_numero", "dia_semana", "indice_predicho"]
    ]

    guardar_csv(pd.DataFrame(resumen), salidas / "modelos_2025.csv")
    guardar_csv(pd.concat(detalles, ignore_index=True), salidas / "comparacion_diaria_2025.csv")
    guardar_csv(semanal, salidas / "forecast_semanal.csv")
    print(f"CSV para Power BI actualizados en {salidas}.")


def main() -> None:
    """Actualiza los CSV a partir del snapshot asociado al champion actual."""
    configurar_mlflow()
    cliente = mlflow.MlflowClient()
    version = cliente.get_model_version_by_alias(NOMBRE_MODELO, "champion")
    snapshot_id = cliente.get_run(version.run_id).data.params["snapshot_id"]
    datos = preparar_features(resolver_snapshot(snapshot_id))
    exportar(datos, snapshot_id)


if __name__ == "__main__":
    main()
