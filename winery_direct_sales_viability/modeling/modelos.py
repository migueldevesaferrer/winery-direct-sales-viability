"""Configuraciones y modelos de calendario explorados en los notebooks.

Todos predicen un índice diario condicionado a la apertura. La clase común
permite guardar y cargar cada modelo con la interfaz pyfunc de MLflow.
"""

from __future__ import annotations

import logging

from cmdstanpy.utils import get_logger
from lightgbm import LGBMRegressor
import mlflow.pyfunc
import numpy as np
import pandas as pd
from prophet import Prophet
from statsmodels.tsa.statespace.sarimax import SARIMAX

DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
MESES_TEMPORADA_ALTA = (8, 9, 10, 12)

BASELINES = ["Mediana día semanal", "Mediana mes y día", "Naïve anual", "Media anual", "Mediana anual"]
SARIMAX_CONFIG = {
    "Inicial": ((1, 0, 0), (0, 0, 0, 0), False),
    "SAR semanal": ((0, 0, 0), (1, 0, 0, 7), False),
    "AR + SAR semanal": ((1, 0, 0), (1, 0, 0, 7), False),
    "AR + SMA semanal": ((1, 0, 0), (0, 0, 1, 7), False),
    "Inicial + sábado en temporada alta": ((1, 0, 0), (0, 0, 0, 0), True),
}
PROPHET_CONFIG = {
    "Inicial": {"growth": "linear", "changepoint_prior_scale": 0.05, "fourier_anual": 10},
    "Tendencia plana": {"growth": "flat", "changepoint_prior_scale": 0.05, "fourier_anual": 10},
    "Tendencia regularizada": {"growth": "linear", "changepoint_prior_scale": 0.01, "fourier_anual": 10},
    "Estacionalidad anual suave": {"growth": "linear", "changepoint_prior_scale": 0.05, "fourier_anual": 5},
    "Sábado en temporada alta": {"growth": "linear", "changepoint_prior_scale": 0.05, "fourier_anual": 10, "interaccion": True},
    "Tendencia plana + sábado": {"growth": "flat", "changepoint_prior_scale": 0.05, "fourier_anual": 10, "interaccion": True},
    "Tendencia plana + anual suave": {"growth": "flat", "changepoint_prior_scale": 0.05, "fourier_anual": 5},
    "Plana sin patrón semanal": {"growth": "flat", "changepoint_prior_scale": 0.05, "fourier_anual": 10, "weekly_seasonality": False},
    "Plana con días como regresores": {"growth": "flat", "changepoint_prior_scale": 0.05, "fourier_anual": 10, "weekly_seasonality": False, "indicadores_semana": True},
}
LIGHTGBM_CONFIG = {
    "Inicial": {"objective": "regression", "num_leaves": 7, "min_child_samples": 20, "n_estimators": 200, "detalles": False},
    "Error absoluto": {"objective": "regression_l1", "num_leaves": 7, "min_child_samples": 20, "n_estimators": 200, "detalles": False},
    "Más simple": {"objective": "regression_l1", "num_leaves": 3, "min_child_samples": 30, "n_estimators": 200, "detalles": False},
    "Más detalle": {"objective": "regression_l1", "num_leaves": 15, "min_child_samples": 10, "n_estimators": 300, "detalles": False},
    "Calendario ampliado": {"objective": "regression_l1", "num_leaves": 7, "min_child_samples": 20, "n_estimators": 200, "detalles": True},
}


def variables_sarimax(calendario: pd.DataFrame, interaccion: bool) -> pd.DataFrame:
    """Construye indicadores de día, mes y festivo para SARIMAX.

    Lunes y enero son las categorías de referencia; opcionalmente se añade
    una interacción para los sábados de temporada alta.
    """
    variables = pd.DataFrame(index=calendario.index)
    for dia in range(1, 7):
        variables[f"dia_{DIAS[dia]}"] = (calendario.index.day_of_week == dia).astype(float)
    for mes in range(2, 13):
        variables[f"mes_{mes:02d}"] = (calendario.index.month == mes).astype(float)
    variables["es_festivo"] = calendario["es_festivo"].astype(float)
    if interaccion:
        variables["sabado_temporada_alta"] = (
            (calendario.index.day_of_week == 5) & calendario.index.month.isin(MESES_TEMPORADA_ALTA)
        ).astype(float)
    return variables


def variables_lightgbm(calendario: pd.DataFrame, detalles: bool) -> pd.DataFrame:
    """Construye indicadores de calendario y, si se solicita, variables adicionales."""
    variables = pd.DataFrame(index=calendario.index)
    for dia, nombre in enumerate(DIAS):
        variables[f"dia_{nombre}"] = (calendario.index.day_of_week == dia).astype(int)
    for mes in range(1, 13):
        variables[f"mes_{mes:02d}"] = (calendario.index.month == mes).astype(int)
    variables["es_festivo"] = calendario["es_festivo"].astype(int)
    if detalles:
        variables["dia_del_mes"] = calendario.index.day
        variables["sabado_temporada_alta"] = (
            (calendario.index.day_of_week == 5) & calendario.index.month.isin(MESES_TEMPORADA_ALTA)
        ).astype(int)
    return variables


def variables_prophet(calendario: pd.DataFrame, configuracion: dict) -> pd.DataFrame:
    """Prepara fechas y regresores de festivo, interacción o día para Prophet."""
    variables = pd.DataFrame({"ds": calendario.index, "es_festivo": calendario["es_festivo"].to_numpy(dtype=float)})
    if configuracion.get("interaccion", False):
        variables["sabado_temporada_alta"] = (
            (calendario.index.day_of_week == 5) & calendario.index.month.isin(MESES_TEMPORADA_ALTA)
        ).astype(float)
    if configuracion.get("indicadores_semana", False):
        for dia in range(1, 7):
            variables[f"dia_semana_{dia}"] = (calendario.index.day_of_week == dia).astype(float)
    return variables


def fecha_equivalente(fecha: pd.Timestamp, anio: int) -> pd.Timestamp | None:
    """Busca en otro año el mismo día semanal en el mismo bloque semanal del año.

    Devuelve None si ese bloque no tiene una fecha equivalente dentro del año.
    Los baselines anuales utilizan esta referencia en lugar de la misma fecha
    de calendario, que puede corresponder a otro día de la semana.
    """
    primero = pd.Timestamp(year=anio, month=1, day=1)
    ordinal = (fecha.day_of_year - 1) // 7
    equivalente = primero + pd.Timedelta(days=(fecha.day_of_week - primero.day_of_week) % 7 + 7 * ordinal)
    return equivalente if equivalente.year == anio else None


class ModeloCalendario(mlflow.pyfunc.PythonModel):
    """Entrena y expone con MLflow una configuración de las familias exploradas.

    El entrenamiento requiere un índice de fechas diario completo y columnas
    ``indice`` y ``es_festivo``. Los cierres tienen índice NaN: SARIMAX conserva
    esas fechas en la serie, mientras Prophet, LightGBM y los baselines ajustan
    con los días abiertos.
    """

    def __init__(self, familia: str, configuracion: str, entrenamiento: pd.DataFrame):
        """Ajusta el modelo de la familia y configuración sobre el historial dado."""
        self.familia = familia
        self.configuracion = configuracion
        self.fin_entrenamiento = entrenamiento.index.max()
        if not entrenamiento.index.equals(pd.date_range(entrenamiento.index.min(), self.fin_entrenamiento, freq="D")):
            raise ValueError("El entrenamiento debe contener el calendario diario completo.")
        abiertos = entrenamiento.loc[entrenamiento["indice"].notna()]
        if abiertos.empty or set(abiertos.index.day_of_week) != set(range(7)):
            raise ValueError("El entrenamiento debe contener días abiertos de cada día semanal.")

        if familia == "Baseline":
            if configuracion not in BASELINES:
                raise ValueError(f"Baseline desconocido: {configuracion}")
            self.historial = abiertos["indice"]
            self.mediana_dia = self.historial.groupby(self.historial.index.day_of_week).median()
            self.mediana_mes_dia = self.historial.groupby([self.historial.index.month, self.historial.index.day_of_week]).median()
        elif familia == "SARIMAX":
            orden, estacional, self.interaccion = SARIMAX_CONFIG[configuracion]
            modelo = SARIMAX(entrenamiento["indice"], exog=variables_sarimax(entrenamiento, self.interaccion), order=orden, seasonal_order=estacional, trend="c")
            self.modelo = modelo.fit(disp=False, maxiter=1000)
            if not self.modelo.mle_retvals.get("converged", False):
                raise RuntimeError(f"SARIMAX {configuracion} no ha convergido.")
        elif familia == "Prophet":
            self.opciones = PROPHET_CONFIG[configuracion]
            get_logger().setLevel(logging.WARNING)
            semanal = self.opciones.get("weekly_seasonality", True)
            indicadores = self.opciones.get("indicadores_semana", False)
            if semanal and indicadores:
                raise ValueError("La estacionalidad semanal y los indicadores no pueden combinarse.")
            self.modelo = Prophet(growth=self.opciones["growth"], changepoint_prior_scale=self.opciones["changepoint_prior_scale"], weekly_seasonality=semanal, yearly_seasonality=False, daily_seasonality=False, seasonality_mode="additive", interval_width=0.90, uncertainty_samples=1000)
            self.modelo.add_seasonality(name="yearly", period=365.25, fourier_order=self.opciones["fourier_anual"])
            self.modelo.add_regressor("es_festivo")
            if self.opciones.get("interaccion", False):
                self.modelo.add_regressor("sabado_temporada_alta")
            if indicadores:
                for dia in range(1, 7):
                    self.modelo.add_regressor(f"dia_semana_{dia}", standardize=False)
            datos = variables_prophet(abiertos, self.opciones)
            datos["y"] = abiertos["indice"].to_numpy()
            self.modelo.fit(datos, seed=42)
        elif familia == "LightGBM":
            self.opciones = LIGHTGBM_CONFIG[configuracion]
            self.modelo = LGBMRegressor(objective=self.opciones["objective"], num_leaves=self.opciones["num_leaves"], min_child_samples=self.opciones["min_child_samples"], n_estimators=self.opciones["n_estimators"], learning_rate=0.05, reg_lambda=1.0, random_state=42, n_jobs=1, verbosity=-1)
            self.modelo.fit(variables_lightgbm(abiertos, self.opciones["detalles"]), abiertos["indice"])
        else:
            raise ValueError(f"Familia desconocida: {familia}")

    def predecir_baseline(self, fechas: pd.DatetimeIndex) -> np.ndarray:
        """Calcula el baseline elegido para cada fecha a partir de días abiertos.

        Los baselines anuales consultan hasta tres años equivalentes. Si faltan
        datos, utilizan la mediana de mes y día, o la mediana semanal como último
        respaldo.
        """
        valores = []
        for fecha in fechas:
            respaldo = self.mediana_mes_dia.get((fecha.month, fecha.day_of_week), np.nan)
            if pd.isna(respaldo):
                respaldo = self.mediana_dia.loc[fecha.day_of_week]
            equivalentes = []
            for anio in range(fecha.year - 1, fecha.year - 4, -1):
                equivalente = fecha_equivalente(fecha, anio)
                if equivalente is not None and equivalente in self.historial.index:
                    equivalentes.append((anio, self.historial.loc[equivalente]))
            if self.configuracion == "Mediana día semanal":
                valor = self.mediana_dia.loc[fecha.day_of_week]
            elif self.configuracion == "Mediana mes y día":
                valor = respaldo
            elif self.configuracion == "Naïve anual":
                valor = next((v for a, v in equivalentes if a == fecha.year - 1), respaldo)
            elif self.configuracion == "Media anual":
                valor = np.mean([v for _, v in equivalentes]) if equivalentes else respaldo
            else:
                valor = np.median([v for _, v in equivalentes]) if equivalentes else respaldo
            valores.append(valor)
        return np.asarray(valores, dtype=float)

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        """Devuelve fecha e índice predicho para un calendario futuro continuo.

        El calendario debe comenzar el día posterior al entrenamiento. Salvo los
        baselines, las familias requieren ``es_festivo`` para cada fecha. Los
        argumentos ``context`` y ``params`` forman parte de la interfaz pyfunc.
        """
        calendario = model_input.copy()
        calendario["fecha"] = pd.to_datetime(calendario["fecha"], errors="raise")
        calendario = calendario.set_index("fecha")
        if calendario.index.empty or not calendario.index.equals(
            pd.date_range(self.fin_entrenamiento + pd.Timedelta(days=1), calendario.index.max(), freq="D")
        ):
            raise ValueError("El calendario debe ser diario y comenzar el día posterior al entrenamiento.")
        if self.familia == "Baseline":
            valores = self.predecir_baseline(calendario.index)
        else:
            if "es_festivo" not in calendario or not calendario["es_festivo"].isin([0, 1]).all():
                raise ValueError("Se necesita un indicador de festivo 0 o 1 para cada fecha.")
            if self.familia == "SARIMAX":
                valores = np.asarray(self.modelo.get_forecast(steps=len(calendario), exog=variables_sarimax(calendario, self.interaccion)).predicted_mean)
            elif self.familia == "Prophet":
                np.random.seed(42)
                valores = self.modelo.predict(variables_prophet(calendario, self.opciones))["yhat"].to_numpy()
            else:
                valores = self.modelo.predict(variables_lightgbm(calendario, self.opciones["detalles"]))
        if not np.isfinite(valores).all():
            raise ValueError("Hay predicciones no finitas.")
        return pd.DataFrame({"fecha": calendario.index, "indice_predicho": valores})
