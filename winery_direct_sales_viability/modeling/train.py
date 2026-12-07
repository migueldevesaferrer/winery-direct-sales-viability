"""Ejecuta los experimentos temporales y registra sus resultados en MLflow.

Para cada combinación de modelo y ventana se crea un run con las validaciones
temporales y la comparación retrospectiva de 2025. También se exportan los
resultados en índices a CSV para Power BI.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

import mlflow
import pandas as pd

from winery_direct_sales_viability.features import preparar_features
from winery_direct_sales_viability.modeling.evaluar import (
    anadir_csv,
    comparar,
    guardar_csv,
    metricas,
)
from winery_direct_sales_viability.modeling.modelos import (
    BASELINES,
    LIGHTGBM_CONFIG,
    PROPHET_CONFIG,
    SARIMAX_CONFIG,
    ModeloCalendario,
)
from winery_direct_sales_viability.modeling.tracking import SALIDAS, configurar_mlflow
from winery_direct_sales_viability.snapshot import resolver_snapshot


def configuraciones() -> list[tuple[str, str, int | None]]:
    """Devuelve las 30 combinaciones exploradas de familia, configuración y ventana.

    ``None`` indica una ventana expansiva: se usa todo el historial anterior al
    corte. Los valores 1 y 2 representan los últimos uno o dos años.
    """
    resultado = [("Baseline", nombre, None) for nombre in BASELINES]
    resultado += [("SARIMAX", nombre, None) for nombre in SARIMAX_CONFIG]
    resultado += [("Prophet", nombre, None) for nombre in PROPHET_CONFIG]
    resultado += [("LightGBM", nombre, None) for nombre in LIGHTGBM_CONFIG]
    # Las ventanas móviles solo se exploraron para estas tres configuraciones.
    for familia, nombre in [
        ("SARIMAX", "Inicial"),
        ("Prophet", "Tendencia plana"),
        ("LightGBM", "Inicial"),
    ]:
        resultado.extend((familia, nombre, ventana) for ventana in (1, 2))
    return resultado


def cortes(ventana: int | None, familia: str, configuracion: str, horizontes: bool):
    """Genera periodos de validación y test como (nombre, inicio, fin).

    Las ventanas expansivas se validan en 2023–2024 y las móviles en 2024,
    con cortes trimestrales y anuales. Cuando corresponda, se añaden horizontes
    de 30 y 180 días. El último periodo es la comparación retrospectiva de 2025.
    """
    inicio_validacion = "2023-01-01" if ventana is None else "2024-01-01"
    for trimestre in pd.period_range(inicio_validacion, "2024-12-31", freq="Q"):
        yield "validacion_trimestral", trimestre.start_time, trimestre.end_time.normalize()
    for anio in range(pd.Timestamp(inicio_validacion).year, 2025):
        yield "validacion_anual", pd.Timestamp(f"{anio}-01-01"), pd.Timestamp(f"{anio}-12-31")
    if horizontes and ventana is None and (
        (familia == "Baseline" and configuracion == "Mediana día semanal")
        or (familia == "Prophet" and configuracion in (
            "Tendencia plana", "Plana sin patrón semanal", "Plana con días como regresores"
        ))
        or (familia == "LightGBM" and configuracion == "Inicial")
    ):
        for longitud, paso in [(30, 30), (180, 90)]:
            for inicio in pd.date_range("2023-01-01", "2024-12-31", freq=f"{paso}D"):
                fin = inicio + pd.Timedelta(days=longitud - 1)
                if fin <= pd.Timestamp("2024-12-31"):
                    yield f"validacion_{longitud}_dias", inicio, fin
    yield "test_2025", pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31")


def evaluar_corte(
    datos: pd.DataFrame, familia: str, configuracion: str,
    ventana: int | None, inicio: pd.Timestamp, fin: pd.Timestamp
) -> tuple[pd.DataFrame, ModeloCalendario]:
    """Entrena hasta el día anterior al corte y compara el periodo solicitado.

    ``datos`` contiene el calendario diario con índices y festivos. El modelo
    recibe las fechas y festivos futuros, pero no las ventas futuras; estas se
    usan después para evaluar únicamente los días realmente abiertos. Devuelve
    la comparación y el modelo ajustado para ese corte.
    """
    desde = datos.index.min() if ventana is None else inicio - pd.DateOffset(years=ventana)
    if desde < datos.index.min():
        raise ValueError(f"No hay datos suficientes para la ventana que comienza en {desde.date()}.")
    entrenamiento = datos.loc[desde:inicio - pd.Timedelta(days=1)]
    futuro = datos.loc[inicio:fin]
    if not futuro.index.equals(pd.date_range(inicio, fin, freq="D")):
        raise ValueError("El Gold no cubre todo el horizonte de evaluación.")
    modelo = ModeloCalendario(familia, configuracion, entrenamiento)
    predicciones = modelo.predict(None, futuro.reset_index()[["fecha", "es_festivo"]])
    return comparar(futuro, predicciones), modelo


def ejecutar(
    datos: pd.DataFrame, snapshot_id: str, familia: str, configuracion: str,
    ventana: int | None, horizontes: bool
) -> str:
    """Evalúa una combinación, registra su run y devuelve el identificador de MLflow.

    Guarda métricas conjuntas por periodo, detalle por corte y, para 2025,
    desgloses por día semanal y mes. El modelo guardado en este run es el
    entrenado hasta 2024 para evaluar 2025, no el reentrenado para prever.
    """
    nombre_ventana = "expansiva" if ventana is None else f"{ventana}_ano"
    with mlflow.start_run(run_name=f"{familia} | {configuracion} | {nombre_ventana}") as run:
        run_id = run.info.run_id
        mlflow.log_params({
            "snapshot_id": snapshot_id, "familia": familia, "configuracion": configuracion,
            "ventana": nombre_ventana, "indice_base": "media_dias_abiertos_2022",
        })
        mlflow.set_tags({"tipo": "evaluacion", "test_2025": "retrospectivo"})
        partes = []
        modelo_test = None
        for tipo, inicio, fin in cortes(ventana, familia, configuracion, horizontes):
            print(f"{familia} / {configuracion} / {nombre_ventana}: {tipo} {inicio.date()}")
            resultado, modelo = evaluar_corte(datos, familia, configuracion, ventana, inicio, fin)
            resultado.insert(0, "corte", inicio)
            resultado.insert(0, "periodo", tipo)
            partes.append(resultado)
            if tipo == "test_2025":
                modelo_test = modelo
        if modelo_test is None:
            raise RuntimeError("No se ha entrenado el modelo para evaluar 2025.")
        predicciones = pd.concat(partes, ignore_index=True)
        registros = []
        # Los horizontes solapados pueden contener una fecha en varios cortes:
        # la métrica conjunta representa observaciones fecha-corte, no fechas únicas.
        for periodo, grupo in predicciones.groupby("periodo", sort=False):
            registros.append({"periodo": periodo, "agrupacion": "conjunto", "grupo": "todos", **metricas(grupo)})
            for corte, detalle in grupo.groupby("corte", sort=True):
                registros.append({"periodo": periodo, "agrupacion": "corte", "grupo": corte.strftime("%Y-%m-%d"), **metricas(detalle)})
            if periodo == "test_2025":
                for dia, detalle in grupo.groupby(grupo["fecha"].dt.day_of_week):
                    registros.append({"periodo": periodo, "agrupacion": "dia_semana", "grupo": str(dia), **metricas(detalle)})
                for mes, detalle in grupo.groupby(grupo["fecha"].dt.month):
                    registros.append({"periodo": periodo, "agrupacion": "mes", "grupo": str(mes), **metricas(detalle)})
        resumen = pd.DataFrame(registros)
        for _, fila in resumen.loc[resumen["agrupacion"].eq("conjunto")].iterrows():
            mlflow.log_metrics({f"{fila['periodo']}_{nombre}": fila[nombre] for nombre in (
                "dias_abiertos", "mae_indice", "mape_pct", "wape_pct", "sesgo_indice"
            )})
        for tabla in (predicciones, resumen):
            tabla.insert(0, "ventana", nombre_ventana)
            tabla.insert(0, "configuracion", configuracion)
            tabla.insert(0, "familia", familia)
            tabla.insert(0, "snapshot_id", snapshot_id)
            tabla.insert(0, "run_id", run_id)
        with tempfile.TemporaryDirectory() as temporal:
            ruta_metricas = Path(temporal) / "metricas.csv"
            ruta_predicciones = Path(temporal) / "predicciones_evaluacion.csv"
            guardar_csv(resumen, ruta_metricas)
            guardar_csv(predicciones, ruta_predicciones)
            mlflow.log_artifact(str(ruta_metricas))
            mlflow.log_artifact(str(ruta_predicciones))
        mlflow.pyfunc.log_model(
            name="modelo",
            python_model=modelo_test,
            pip_requirements=["mlflow>=3.0,<4", "pandas", "numpy", "statsmodels", "prophet", "lightgbm"],
        )
        anadir_csv(resumen, SALIDAS / "metricas.csv")
        anadir_csv(predicciones, SALIDAS / "predicciones_evaluacion.csv")
        return run_id


def main() -> None:
    """Carga el snapshot y ejecuta las combinaciones elegidas mediante filtros CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot_id")
    parser.add_argument("--familia", choices=["Baseline", "SARIMAX", "Prophet", "LightGBM", "todos"], default="todos")
    parser.add_argument("--configuracion", help="Limita la ejecución a una configuración.")
    parser.add_argument("--ventana", choices=["todas", "expansiva", "1_ano", "2_ano"], default="todas")
    parser.add_argument("--sin-horizontes", action="store_true", help="Omite las validaciones adicionales de 30 y 180 días.")
    args = parser.parse_args()
    datos = preparar_features(resolver_snapshot(args.snapshot_id))
    if datos.index.min() != pd.Timestamp("2022-01-01") or datos.index.max() < pd.Timestamp("2025-12-31"):
        raise ValueError("Los experimentos requieren el calendario completo de 2022 a 2025.")
    elegidas = [
        (familia, config, ventana)
        for familia, config, ventana in configuraciones()
        if (args.familia == "todos" or args.familia == familia)
        and (args.configuracion is None or args.configuracion == config)
        and (args.ventana == "todas" or args.ventana == ("expansiva" if ventana is None else f"{ventana}_ano"))
    ]
    if not elegidas:
        raise ValueError("No hay configuraciones que coincidan con los filtros.")
    configurar_mlflow()
    for familia, config, ventana in elegidas:
        run_id = ejecutar(datos, args.snapshot_id, familia, config, ventana, not args.sin_horizontes)
        print(f"Run registrado: {run_id}")
    from winery_direct_sales_viability.modeling.register import actualizar_candidatos

    if actualizar_candidatos(datos, args.snapshot_id, permitir_pendientes=True):
        from winery_direct_sales_viability.modeling.dashboard import exportar

        exportar(datos, args.snapshot_id)


if __name__ == "__main__":
    main()
