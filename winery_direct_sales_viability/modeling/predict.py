"""Genera un CSV de índices previstos usando un modelo del registro.

Se predice para cada fecha del periodo solicitado bajo la condición de que la
tienda abra; no se intenta predecir su calendario de aperturas.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import mlflow
import pandas as pd

from winery_direct_sales_viability.modeling.evaluar import guardar_csv
from winery_direct_sales_viability.modeling.tracking import (
    NOMBRE_MODELO,
    SALIDAS,
    configurar_mlflow,
)


def predecir(
    inicio: str, fin: str, alias: str, sin_festivos: bool = False
) -> pd.DataFrame:
    """Carga el alias de MLflow y devuelve previsiones para las fechas solicitadas.

    ``inicio`` y ``fin`` son fechas inclusivas posteriores al entrenamiento.
    Para modelos que requieren festivos, ``sin_festivos=True`` declara el escenario
    hipotético de ausencia de festivos desde el final del entrenamiento. La
    salida identifica esa hipótesis, el modelo y su run de evaluación anterior.
    """
    inicio, fin = pd.Timestamp(inicio), pd.Timestamp(fin)
    if pd.isna(inicio) or pd.isna(fin) or inicio != inicio.normalize() or fin != fin.normalize():
        raise ValueError("Las fechas deben ser fechas válidas sin hora.")
    if inicio > fin:
        raise ValueError("La fecha inicial debe ser anterior o igual a la final.")
    cliente = mlflow.MlflowClient()
    version = cliente.get_model_version_by_alias(NOMBRE_MODELO, alias)
    modelo = mlflow.pyfunc.load_model(f"models:/{NOMBRE_MODELO}/{version.version}")
    interno = modelo.unwrap_python_model()
    desde = interno.fin_entrenamiento + pd.Timedelta(days=1)
    if inicio < desde:
        raise ValueError("El forecast debe empezar después del final del entrenamiento.")
    # El modelo exige un calendario continuo desde el fin de su entrenamiento,
    # aunque el usuario solo quiera mostrar una parte posterior del horizonte.
    entradas = pd.DataFrame({"fecha": pd.date_range(desde, fin, freq="D")})
    hipotesis_festivos = "no_aplica"
    if interno.familia != "Baseline":
        if not sin_festivos:
            raise ValueError(
                "Este modelo necesita festivos; usa --sin-festivos solo para un escenario "
                "hipotético sin festivos desde el fin del entrenamiento."
            )
        entradas["es_festivo"] = 0
        hipotesis_festivos = "sin_festivos_desde_fin_entrenamiento"
    predicciones = modelo.predict(entradas)
    salida = predicciones.loc[predicciones["fecha"].between(inicio, fin)].copy()
    salida.insert(0, "hipotesis_festivos", hipotesis_festivos)
    salida.insert(0, "condicion", "si_abre")
    run = cliente.get_run(version.run_id)
    salida.insert(0, "run_evaluacion_id", run.data.tags["run_evaluacion_id"])
    salida.insert(0, "snapshot_id", run.data.params["snapshot_id"])
    salida.insert(0, "run_id", version.run_id)
    salida.insert(0, "version_modelo", str(version.version))
    salida.insert(0, "alias", alias)
    salida.insert(0, "modelo", NOMBRE_MODELO)
    return salida


def main() -> None:
    """Genera y guarda el forecast solicitado mediante los argumentos CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inicio", required=True, help="Primera fecha del forecast (AAAA-MM-DD).")
    parser.add_argument("--fin", required=True, help="Última fecha del forecast (AAAA-MM-DD).")
    parser.add_argument("--alias", choices=["champion", "challenger"], default="champion")
    parser.add_argument(
        "--sin-festivos", action="store_true",
        help="Para modelos que usan festivos: escenario hipotético sin festivos desde el fin del entrenamiento.",
    )
    parser.add_argument("--salida", type=Path, default=SALIDAS / "forecast.csv")
    args = parser.parse_args()
    configurar_mlflow()
    resultado = predecir(args.inicio, args.fin, args.alias, args.sin_festivos)
    guardar_csv(resultado, args.salida)
    print(f"Forecast de {len(resultado)} fechas, condicionado a la apertura, guardado en {args.salida}.")


if __name__ == "__main__":
    main()
