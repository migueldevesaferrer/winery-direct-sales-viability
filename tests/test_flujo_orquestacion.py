import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from winery_direct_sales_viability.modeling import flujo
from winery_direct_sales_viability.snapshot import crear_snapshot, resolver_snapshot


@pytest.fixture
def flujo_aislado(tmp_path, monkeypatch):
    fechas = pd.date_range("2022-01-01", "2025-12-31")
    origen = tmp_path / "gold.csv"
    pd.DataFrame({
        "fecha": fechas,
        "total": 100 + fechas.day_of_week,
        "es_festivo": (fechas.day == 1).astype(int),
    }).to_csv(origen, index=False)
    salidas = tmp_path / "salidas"
    runs = {}
    versiones = {}
    alias = {}
    combinaciones = [
        ("Baseline", "Mediana día semanal", None),
        ("LightGBM", "Más simple", None),
    ]

    class Cliente:
        def get_run(self, run_id):
            return runs[run_id]

        def get_model_version(self, nombre, version):
            return SimpleNamespace(run_id=versiones[version])

        def set_registered_model_alias(self, nombre, nombre_alias, version):
            alias[nombre_alias] = version

    def evaluar(datos, snapshot, familia, configuracion, ventana, horizontes):
        run_id = f"evaluacion-{len(runs)}"
        runs[run_id] = SimpleNamespace(
            info=SimpleNamespace(status="FINISHED"),
            data=SimpleNamespace(
                params={"snapshot_id": snapshot, "familia": familia, "configuracion": configuracion},
                metrics={"test_2025_wape_pct": 1},
            ),
        )
        salidas.mkdir(exist_ok=True)
        for nombre in ("metricas.csv", "predicciones_evaluacion.csv"):
            ruta = salidas / nombre
            pd.DataFrame({"run_id": [run_id]}).to_csv(
                ruta, mode="a", header=not ruta.exists(), index=False
            )
        return run_id

    def registrar(datos, snapshot, familia, configuracion, evaluacion):
        version = str(len(versiones) + 1)
        run_id = f"registro-{version}"
        runs[run_id] = SimpleNamespace(
            info=SimpleNamespace(status="FINISHED"),
            data=SimpleNamespace(params={"snapshot_id": snapshot}, tags={"run_evaluacion_id": evaluacion}),
        )
        versiones[version] = run_id
        return version

    def actualizar(datos, snapshot):
        for nombre_alias, (familia, configuracion, _) in zip(("champion", "challenger"), combinaciones):
            evaluacion = next(
                run_id for run_id, run in reversed(list(runs.items()))
                if run_id.startswith("evaluacion-")
                and run.data.params["snapshot_id"] == snapshot
                and run.data.params["familia"] == familia
                and run.data.params["configuracion"] == configuracion
            )
            actual = alias.get(nombre_alias)
            if actual and runs[versiones[actual]].data.tags["run_evaluacion_id"] == evaluacion:
                continue
            alias[nombre_alias] = registrar(datos, snapshot, familia, configuracion, evaluacion)

    monkeypatch.setattr(flujo, "DATA_DIR", tmp_path)
    monkeypatch.setattr(flujo, "SALIDAS", salidas)
    monkeypatch.setattr(flujo, "ESTADO", tmp_path / "estado.json")
    monkeypatch.setattr(flujo, "firma_codigo", lambda: "codigo")
    monkeypatch.setattr(flujo, "configurar_mlflow", lambda: None)
    monkeypatch.setattr(flujo.mlflow, "MlflowClient", Cliente)
    monkeypatch.setattr(flujo.train, "configuraciones", lambda: combinaciones)
    monkeypatch.setattr(flujo.train, "ejecutar", evaluar)
    monkeypatch.setattr(flujo.register, "actualizar_candidatos", actualizar)
    exportaciones = []
    monkeypatch.setattr(
        flujo.dashboard, "exportar",
        lambda datos, snapshot, destino: exportaciones.append((snapshot, destino)),
    )
    monkeypatch.setattr(
        flujo, "crear_snapshot",
        lambda ruta: crear_snapshot(ruta, tmp_path / "catalog.json", tmp_path / "snapshots"),
    )
    monkeypatch.setattr(
        flujo, "resolver_snapshot",
        lambda identificador: resolver_snapshot(identificador, tmp_path / "catalog.json", tmp_path / "snapshots"),
    )
    monkeypatch.setattr(
        flujo.predict, "predecir",
        lambda inicio, fin, nombre_alias: pd.DataFrame({
            "fecha": pd.date_range(inicio, fin), "indice_predicho": 100,
        }),
    )
    return SimpleNamespace(
        origen=origen, salidas=salidas, runs=runs, versiones=versiones,
        alias=alias, exportaciones=exportaciones,
    )


def test_flujo_reanuda_y_regenera_forecast(flujo_aislado):
    entorno = flujo_aislado
    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    assert len(entorno.runs) == 4
    assert entorno.alias == {"champion": "1", "challenger": "2"}
    assert len(pd.read_csv(entorno.salidas / "forecast.csv")) == 3

    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-04")
    assert len(entorno.runs) == 4
    assert len(pd.read_csv(entorno.salidas / "forecast.csv")) == 4
    assert len(entorno.exportaciones) == 2
    assert entorno.exportaciones[-1][1] == entorno.salidas

    datos = pd.read_csv(entorno.origen)
    datos.loc[0, "total"] = 130
    datos.to_csv(entorno.origen, index=False)
    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-04")
    assert len(entorno.runs) == 8
    assert entorno.alias == {"champion": "3", "challenger": "4"}


def test_flujo_detecta_resultados_perdidos(flujo_aislado):
    entorno = flujo_aislado
    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    (entorno.salidas / "metricas.csv").unlink()
    with pytest.raises(ValueError, match="Falta el resultado"):
        flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    assert len(entorno.runs) == 4


@pytest.mark.parametrize(
    ("inicio", "fin"),
    [
        ("2025-12-31", "2026-01-01"),
        ("2026-01-02", "2026-01-01"),
        ("2026-01-01 12:00", "2026-01-02"),
    ],
)
def test_flujo_rechaza_periodos_invalidos_antes_de_entrenar(flujo_aislado, inicio, fin):
    with pytest.raises(ValueError, match="forecast"):
        flujo.ejecutar(flujo_aislado.origen, inicio, fin)
    assert not flujo_aislado.runs


def test_flujo_vuelve_a_evaluar_si_cambia_el_codigo(flujo_aislado, monkeypatch):
    entorno = flujo_aislado
    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    monkeypatch.setattr(flujo, "firma_codigo", lambda: "codigo_nuevo")
    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    assert len(entorno.runs) == 8


def test_flujo_reanuda_tras_error(flujo_aislado, monkeypatch):
    entorno = flujo_aislado
    evaluar = flujo.train.ejecutar
    llamadas = []

    def fallar_una_vez(*args):
        llamadas.append(args[2])
        if args[2] == "LightGBM":
            raise RuntimeError("error de entrenamiento")
        return evaluar(*args)

    monkeypatch.setattr(flujo.train, "ejecutar", fallar_una_vez)
    with pytest.raises(RuntimeError, match="error de entrenamiento"):
        flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    estado = json.loads((Path(flujo.ESTADO)).read_text(encoding="utf-8"))
    assert len(estado["evaluaciones"]) == 1
    monkeypatch.setattr(flujo.train, "ejecutar", evaluar)
    flujo.ejecutar(entorno.origen, "2026-12-01", "2026-12-03")
    assert llamadas == ["Baseline", "LightGBM"]
    assert len(entorno.runs) == 4
