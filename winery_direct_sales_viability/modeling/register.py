"""Selecciona el challenger por WAPE y registra los modelos en MLflow."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import tempfile

import mlflow
from mlflow.entities import Run
from mlflow.exceptions import MlflowException
from mlflow.models import ModelSignature
from mlflow.types.schema import ColSpec, Schema
import numpy as np
import pandas as pd

from winery_direct_sales_viability.features import preparar_features
from winery_direct_sales_viability.modeling.evaluar import metricas
from winery_direct_sales_viability.modeling.modelos import (
    BASELINES,
    LIGHTGBM_CONFIG,
    PROPHET_CONFIG,
    SARIMAX_CONFIG,
    ModeloCalendario,
)
from winery_direct_sales_viability.modeling.tracking import (
    EXPERIMENTO,
    NOMBRE_MODELO,
    configurar_mlflow,
)
from winery_direct_sales_viability.snapshot import resolver_snapshot

CHAMPION = ("Baseline", "Mediana día semanal", "expansiva")
VENTANAS = {"expansiva": None, "1_ano": 1, "2_ano": 2}
CONFIGURACIONES = {
    "Baseline": BASELINES,
    "SARIMAX": SARIMAX_CONFIG,
    "Prophet": PROPHET_CONFIG,
    "LightGBM": LIGHTGBM_CONFIG,
}


@dataclass(frozen=True)
class Evaluacion:
    """Resultado comparable de un modelo sobre los días abiertos de 2025."""

    run_id: str
    familia: str
    configuracion: str
    ventana: str
    wape: float
    predicciones: pd.DataFrame


def buscar_evaluacion(snapshot_id: str, familia: str, configuracion: str) -> str:
    """Busca la evaluación expansiva terminada más reciente de una configuración."""
    for run in obtener_runs():
        parametros = run.data.params
        if (
            run.data.tags.get("tipo") == "evaluacion"
            and parametros.get("snapshot_id") == snapshot_id
            and parametros.get("familia") == familia
            and parametros.get("configuracion") == configuracion
            and parametros.get("ventana") == "expansiva"
            and "test_2025_wape_pct" in run.data.metrics
        ):
            return run.info.run_id
    raise ValueError(f"Falta una evaluación completa para {familia}: {configuracion}.")


def obtener_runs() -> list[Run]:
    """Lee todas las evaluaciones terminadas del experimento, paginando."""
    cliente = mlflow.MlflowClient()
    experimento = cliente.get_experiment_by_name(EXPERIMENTO)
    if experimento is None:
        raise ValueError("No existe el experimento de evaluación.")
    runs = []
    pagina = None
    while True:
        resultado = cliente.search_runs(
            [experimento.experiment_id], filter_string="attributes.status = 'FINISHED'",
            order_by=["attributes.start_time DESC"], max_results=1000, page_token=pagina,
        )
        runs.extend(resultado)
        pagina = resultado.token
        if not pagina:
            return runs


def comprobar_resultado(run: Run, datos: pd.DataFrame, directorio: Path) -> Evaluacion:
    """Verifica fechas, índices reales y WAPE del artefacto de evaluación."""
    parametros = run.data.params
    cliente = mlflow.MlflowClient()
    ruta = cliente.download_artifacts(run.info.run_id, "predicciones_evaluacion.csv", str(directorio))
    predicciones = pd.read_csv(ruta, parse_dates=["fecha", "corte"])
    predicciones = predicciones.loc[predicciones["periodo"].eq("test_2025")].copy()
    esperado = datos.loc["2025", "indice"].dropna()
    predicciones = predicciones.sort_values("fecha")
    if (
        predicciones.empty
        or predicciones["fecha"].duplicated().any()
        or not pd.DatetimeIndex(predicciones["fecha"]).equals(esperado.index)
        or not predicciones["corte"].eq(pd.Timestamp("2025-01-01")).all()
        or not np.allclose(predicciones["indice_real"], esperado.to_numpy(), rtol=1e-10, atol=1e-8)
    ):
        raise ValueError(f"El run {run.info.run_id} no evalúa los mismos días e índices de 2025.")
    for columna in ("run_id", "snapshot_id", "familia", "configuracion", "ventana"):
        valor = run.info.run_id if columna == "run_id" else parametros[columna]
        if not predicciones[columna].eq(valor).all():
            raise ValueError(f"El artefacto del run {run.info.run_id} no coincide en {columna}.")
    wape = metricas(predicciones)["wape_pct"]
    registrado = run.data.metrics["test_2025_wape_pct"]
    if not math.isfinite(registrado) or not math.isclose(wape, registrado, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError(f"El WAPE del run {run.info.run_id} no coincide con sus predicciones.")
    return Evaluacion(
        run.info.run_id, parametros["familia"], parametros["configuracion"],
        parametros["ventana"], wape, predicciones,
    )


def evaluar_candidatos(snapshot_id: str, datos: pd.DataFrame) -> list[Evaluacion]:
    """Reúne evaluaciones comparables del mismo snapshot y del año 2025."""
    fechas = datos.index[(datos.index >= "2025-01-01") & (datos.index <= "2025-12-31")]
    if not fechas.equals(pd.date_range("2025-01-01", "2025-12-31", freq="D")):
        raise ValueError("La selección requiere el calendario completo de 2025.")
    evaluaciones = []
    with tempfile.TemporaryDirectory() as temporal:
        for run in obtener_runs():
            parametros = run.data.params
            if run.data.tags.get("tipo") != "evaluacion" or parametros.get("snapshot_id") != snapshot_id:
                continue
            familia = parametros.get("familia")
            configuracion = parametros.get("configuracion")
            ventana = parametros.get("ventana")
            if (
                familia not in CONFIGURACIONES
                or configuracion not in CONFIGURACIONES[familia]
                or ventana not in VENTANAS
                or parametros.get("indice_base") != "media_dias_abiertos_2022"
                or run.data.tags.get("test_2025") != "retrospectivo"
                or "test_2025_wape_pct" not in run.data.metrics
            ):
                print(f"Evaluación {run.info.run_id} descartada: metadatos incompletos o no compatibles.")
                continue
            evaluaciones.append(comprobar_resultado(run, datos, Path(temporal)))
    return evaluaciones


def version_actual(alias: str):
    """Devuelve el alias si existe; propaga los demás errores de MLflow."""
    cliente = mlflow.MlflowClient()
    try:
        modelo = cliente.get_registered_model(NOMBRE_MODELO)
    except MlflowException as error:
        if error.error_code == "RESOURCE_DOES_NOT_EXIST":
            return None
        raise
    version = modelo.aliases.get(alias)
    if version is None:
        return None
    return cliente.get_model_version(NOMBRE_MODELO, str(version))


def version_coincide(version, snapshot_id: str, evaluacion: Evaluacion) -> bool:
    """Comprueba si una versión ya registrada representa la evaluación indicada."""
    if version is None:
        return False
    run = mlflow.MlflowClient().get_run(version.run_id)
    parametros = run.data.params
    return (
        run.info.status == "FINISHED"
        and parametros.get("snapshot_id") == snapshot_id
        and parametros.get("familia") == evaluacion.familia
        and parametros.get("configuracion") == evaluacion.configuracion
        and parametros.get("ventana") == evaluacion.ventana
        and parametros.get("fin_entrenamiento") == "2025-12-31"
        and parametros.get("indice_base") == "media_dias_abiertos_2022"
        and run.data.tags.get("tipo") == "produccion"
        and run.data.tags.get("run_evaluacion_id") == evaluacion.run_id
    )


def comprobar_reproduccion(datos: pd.DataFrame, evaluacion: Evaluacion) -> None:
    """Comprueba que el código actual reproduce las predicciones evaluadas."""
    from winery_direct_sales_viability.modeling.train import evaluar_corte

    resultado, _ = evaluar_corte(
        datos, evaluacion.familia, evaluacion.configuracion, VENTANAS[evaluacion.ventana],
        pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31"),
    )
    resultado = resultado.sort_values("fecha")
    if (
        not pd.DatetimeIndex(resultado["fecha"]).equals(pd.DatetimeIndex(evaluacion.predicciones["fecha"]))
        or not np.allclose(
            resultado["indice_predicho"], evaluacion.predicciones["indice_predicho"],
            rtol=1e-7, atol=1e-6,
        )
    ):
        raise ValueError(
            f"El run {evaluacion.run_id} no se reproduce con el código actual; "
            "vuelve a evaluar esa configuración antes de registrarla."
        )


def firma_modelo(familia: str) -> ModelSignature:
    """Define el esquema de entrada y salida de la familia registrada."""
    entradas = [ColSpec("datetime", "fecha")]
    if familia != "Baseline":
        entradas.append(ColSpec("long", "es_festivo"))
    return ModelSignature(
        inputs=Schema(entradas),
        outputs=Schema([ColSpec("datetime", "fecha"), ColSpec("double", "indice_predicho")]),
    )


def firma_coincide(version, familia: str) -> bool:
    """Comprueba la firma de una versión sin cargar el modelo entrenado."""
    if version is None:
        return False
    info = mlflow.models.get_model_info(f"models:/{NOMBRE_MODELO}/{version.version}")
    return info.signature == firma_modelo(familia)


def registrar(
    datos: pd.DataFrame, snapshot_id: str, familia: str, configuracion: str,
    evaluacion: str, ventana: str = "expansiva",
) -> str:
    """Reentrena hasta 2025 usando la misma ventana que el run de evaluación."""
    if ventana not in VENTANAS:
        raise ValueError(f"Ventana desconocida: {ventana}")
    run_evaluacion = mlflow.MlflowClient().get_run(evaluacion)
    if (
        run_evaluacion.info.status != "FINISHED"
        or run_evaluacion.data.tags.get("tipo") != "evaluacion"
        or any(run_evaluacion.data.params.get(k) != v for k, v in {
            "snapshot_id": snapshot_id, "familia": familia,
            "configuracion": configuracion, "ventana": ventana,
        }.items())
    ):
        raise ValueError("El run de evaluación no corresponde a la configuración que se registra.")
    entrenamiento = datos.loc[:"2025-12-31"]
    if entrenamiento.index.min() != pd.Timestamp("2022-01-01") or entrenamiento.index.max() != pd.Timestamp("2025-12-31"):
        raise ValueError("El entrenamiento requiere 2022–2025 completos.")
    anos = VENTANAS[ventana]
    if anos is not None:
        entrenamiento = entrenamiento.loc[pd.Timestamp("2026-01-01") - pd.DateOffset(years=anos):]
    with mlflow.start_run(run_name=f"Registro | {familia} | {configuracion}") as run:
        mlflow.log_params({
            "snapshot_id": snapshot_id, "familia": familia, "configuracion": configuracion,
            "ventana": ventana, "fin_entrenamiento": "2025-12-31",
            "indice_base": "media_dias_abiertos_2022",
        })
        mlflow.set_tags({"tipo": "produccion", "run_evaluacion_id": evaluacion})
        modelo = ModeloCalendario(familia, configuracion, entrenamiento)
        info = mlflow.pyfunc.log_model(
            name="modelo", python_model=modelo, signature=firma_modelo(familia),
            pip_requirements=["mlflow>=3.0,<4", "pandas", "numpy", "statsmodels", "prophet", "lightgbm"],
        )
        version = mlflow.register_model(info.model_uri, NOMBRE_MODELO)
        print(f"Modelo registrado: {familia} {configuracion}; versión {version.version}; run {run.info.run_id}")
        return str(version.version)


def actualizar_candidatos(
    datos: pd.DataFrame, snapshot_id: str, permitir_pendientes: bool = False
) -> dict[str, str] | None:
    """Conserva el champion y asigna al challenger el menor WAPE comparable."""
    evaluaciones = evaluar_candidatos(snapshot_id, datos)
    campeones = [e for e in evaluaciones if (e.familia, e.configuracion, e.ventana) == CHAMPION]
    alternativas = [e for e in evaluaciones if (e.familia, e.configuracion, e.ventana) != CHAMPION]
    if not campeones or not alternativas:
        mensaje = "Se necesitan evaluaciones comparables del champion y al menos otra configuración."
        if permitir_pendientes:
            print(f"Registro pendiente: {mensaje}")
            return None
        raise ValueError(mensaje)
    actuales = {alias: version_actual(alias) for alias in ("champion", "challenger")}
    mejor_wape = min(e.wape for e in alternativas)
    mejores = [e for e in alternativas if e.wape == mejor_wape]
    challenger = next(
        (e for e in mejores if version_coincide(actuales["challenger"], snapshot_id, e)),
        mejores[0],
    )
    champion = next(
        (e for e in campeones if version_coincide(actuales["champion"], snapshot_id, e)),
        campeones[0],
    )
    seleccion = {"champion": champion, "challenger": challenger}
    reutilizar = {
        alias: (
            version_coincide(actuales[alias], snapshot_id, evaluacion)
            and firma_coincide(actuales[alias], evaluacion.familia)
        )
        for alias, evaluacion in seleccion.items()
    }
    for alias, evaluacion in seleccion.items():
        if not reutilizar[alias]:
            comprobar_reproduccion(datos, evaluacion)
    cliente = mlflow.MlflowClient()
    versiones = {}
    for alias, evaluacion in seleccion.items():
        actual = actuales[alias]
        if reutilizar[alias]:
            version = str(actual.version)
        else:
            version = registrar(
                datos, snapshot_id, evaluacion.familia, evaluacion.configuracion,
                evaluacion.run_id, evaluacion.ventana,
            )
        versiones[alias] = version
    for alias, evaluacion in seleccion.items():
        version = versiones[alias]
        if not reutilizar[alias]:
            cliente.set_registered_model_alias(NOMBRE_MODELO, alias, version)
        print(f"{alias}: {evaluacion.familia} / {evaluacion.configuracion} / "
              f"{evaluacion.ventana}; WAPE 2025 {evaluacion.wape:.2f} %; versión {version}")
    if challenger.wape < champion.wape:
        print("El challenger mejora al champion en 2025; el champion no se cambia automáticamente.")
    return versiones


def main() -> None:
    """Compara evaluaciones del snapshot y actualiza los alias de MLflow."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot_id")
    args = parser.parse_args()
    datos = preparar_features(resolver_snapshot(args.snapshot_id))
    configurar_mlflow()
    if actualizar_candidatos(datos, args.snapshot_id):
        from winery_direct_sales_viability.modeling.dashboard import exportar

        exportar(datos, args.snapshot_id)


if __name__ == "__main__":
    main()
