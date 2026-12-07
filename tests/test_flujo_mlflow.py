import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import mlflow
import numpy as np
import pandas as pd
import pytest

from winery_direct_sales_viability.features import preparar_features
from winery_direct_sales_viability.modeling import dashboard, predict, register, train
from winery_direct_sales_viability.modeling.evaluar import anadir_csv, guardar_csv, metricas
from winery_direct_sales_viability.modeling.tracking import configurar_mlflow
from winery_direct_sales_viability.snapshot import crear_snapshot, resolver_snapshot

MUESTRA = Path("data") / "sample" / "processed" / "ventas_gold_sintetico.csv"


@pytest.fixture
def datos_completos():
    datos = preparar_features(MUESTRA)
    rng = np.random.default_rng(42)
    datos["indice"] = 100 + 10 * np.sin(datos.index.day_of_year * 2 * np.pi / 365) + rng.normal(0, 15, len(datos))
    datos.loc[(datos.index.day_of_week == 6) & (datos.index.day % 3 == 0), "indice"] = np.nan
    return datos


def test_snapshot_integridad_y_features(tmp_path):
    catalogo, snapshots = tmp_path / "catalog.json", tmp_path / "snapshots"
    identificador = crear_snapshot(MUESTRA, catalogo, snapshots)
    assert crear_snapshot(MUESTRA, catalogo, snapshots) == identificador
    ruta = resolver_snapshot(identificador, catalogo, snapshots)
    datos = preparar_features(ruta)
    assert list(datos.columns) == ["indice", "es_festivo"]
    assert datos.loc["2022", "indice"].mean() == pytest.approx(100)
    ruta.write_text("corrupto", encoding="utf-8")
    with pytest.raises(ValueError, match="contenido"):
        resolver_snapshot(identificador, catalogo, snapshots)


def test_metricas_y_csv(tmp_path):
    datos = pd.DataFrame({"indice_real": [100, 200], "indice_predicho": [120, 160]})
    resultado = metricas(datos)
    assert resultado["wape_pct"] == pytest.approx(20)
    assert resultado["mape_pct"] == pytest.approx(20)
    assert resultado["sesgo_indice"] == pytest.approx(-10)
    destino = tmp_path / "metricas.csv"
    tabla = pd.DataFrame({"run_id": ["uno"], "wape_pct": [20.0]})
    anadir_csv(tabla, destino)
    with pytest.raises(ValueError, match="ya existe"):
        anadir_csv(tabla, destino)
    anadir_csv(pd.DataFrame({"run_id": ["dos"], "wape_pct": [25.0]}), destino)
    assert pd.read_csv(destino)["run_id"].tolist() == ["uno", "dos"]


@pytest.mark.skipif(
    os.name != "posix" or os.geteuid() != 0,
    reason="La prueba requiere un proceso root en Linux.",
)
def test_csv_privado_legible_por_dueno_del_directorio():
    uid, gid = 12345, 12345
    with tempfile.TemporaryDirectory() as directorio:
        os.chown(directorio, uid, gid)
        destino = Path(directorio) / "forecast.csv"
        guardar_csv(pd.DataFrame({"indice": [100]}), destino)
        assert destino.stat().st_uid == uid
        assert destino.stat().st_mode & 0o777 == 0o600
        subprocess.run(
            [sys.executable, "-c", "import sys; print(open(sys.argv[1]).read())", str(destino)],
            user=uid, group=gid, check=True, capture_output=True, text=True,
        )


def test_cortes_sin_fuga(datos_completos):
    datos = datos_completos
    inicio, fin = pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31")
    primero, _ = train.evaluar_corte(datos, "Baseline", "Mediana día semanal", None, inicio, fin)
    modificados = datos.copy()
    modificados.loc["2025", "indice"] *= 2
    segundo, _ = train.evaluar_corte(modificados, "Baseline", "Mediana día semanal", None, inicio, fin)
    pd.testing.assert_series_equal(primero["indice_predicho"], segundo["indice_predicho"])
    assert len(train.configuraciones()) == 30
    assert ("Prophet", "Tendencia plana", 1) in train.configuraciones()
    assert ("Prophet", "Tendencia plana", 2) in train.configuraciones()


def test_registro_requiere_evaluacion(tmp_path):
    configurar_mlflow(tmp_path / "mlflow")
    with pytest.raises(ValueError, match="Falta una evaluación completa"):
        register.buscar_evaluacion("snapshot-inexistente", "Baseline", "Mediana día semanal")


def test_version_sin_firma_no_se_reutiliza(monkeypatch):
    monkeypatch.setattr(mlflow.models, "get_model_info", lambda _: SimpleNamespace(signature=None))
    assert not register.firma_coincide(SimpleNamespace(version="1"), "Baseline")


def test_registro_forecast_y_exportacion(tmp_path, monkeypatch, datos_completos):
    configurar_mlflow(tmp_path / "mlflow")
    monkeypatch.setattr(train, "SALIDAS", tmp_path / "salidas")
    monkeypatch.setattr(
        train, "cortes",
        lambda *args: iter([("test_2025", pd.Timestamp("2025-01-01"), pd.Timestamp("2025-12-31"))]),
    )
    datos = datos_completos
    snapshot = "snapshot-sintetico"
    candidatos = [("Baseline", "Mediana día semanal"), ("SARIMAX", "Inicial")]
    evaluaciones = {}
    for familia, configuracion in candidatos:
        evaluaciones[familia] = train.ejecutar(datos, snapshot, familia, configuracion, None, False)
        assert register.buscar_evaluacion(snapshot, familia, configuracion) == evaluaciones[familia]
    cliente = mlflow.MlflowClient()
    for alias, (familia, configuracion) in zip(("champion", "challenger"), candidatos):
        version = register.registrar(datos, snapshot, familia, configuracion, evaluaciones[familia])
        cliente.set_registered_model_alias(register.NOMBRE_MODELO, alias, version)
    for alias in ("champion", "challenger"):
        opciones = {"sin_festivos": True} if alias == "challenger" else {}
        version = cliente.get_model_version_by_alias(register.NOMBRE_MODELO, alias)
        assert register.firma_coincide(version, candidatos[alias == "challenger"][0])
        modelo = mlflow.pyfunc.load_model(f"models:/{register.NOMBRE_MODELO}/{version.version}")
        firma = modelo.metadata.signature
        assert firma is not None
        entradas = ["fecha"] if alias == "champion" else ["fecha", "es_festivo"]
        assert firma.inputs.input_names() == entradas
        assert firma.outputs.input_names() == ["fecha", "indice_predicho"]
        if alias == "challenger":
            with pytest.raises(mlflow.exceptions.MlflowException, match="es_festivo"):
                modelo.predict(pd.DataFrame({"fecha": [pd.Timestamp("2026-01-01")]}))
        salida = predict.predecir("2026-01-30", "2026-02-01", alias, **opciones)
        assert salida["fecha"].tolist() == list(pd.date_range("2026-01-30", "2026-02-01"))
        assert "indice_predicho" in salida and "total" not in salida
        assert "condicion" not in salida
        esperado_festivos = "no_aplica" if alias == "champion" else "sin_festivos_desde_fin_entrenamiento"
        assert salida["hipotesis_festivos"].eq(esperado_festivos).all()
        familia = candidatos[alias == "challenger"][0]
        run = cliente.get_run(salida["run_id"].iloc[0])
        assert run.data.tags["run_evaluacion_id"] == evaluaciones[familia]
        assert salida["run_evaluacion_id"].iloc[0] == evaluaciones[familia]
        assert not run.data.metrics
        if alias == "champion":
            entrenamiento = datos.loc[:"2025-12-31", "indice"]
            medianas = entrenamiento.groupby(entrenamiento.index.day_of_week).median()
            esperado = salida["fecha"].dt.day_of_week.map(medianas).to_numpy()
            np.testing.assert_allclose(salida["indice_predicho"], esperado)
    forecast = predict.predecir("2026-12-01", "2027-01-31", "champion")
    assert len(forecast) == 62
    assert forecast.groupby(forecast["fecha"].dt.day_of_week)["indice_predicho"].nunique().eq(1).all()
    dashboard.exportar(datos, snapshot, tmp_path / "dashboard")
    resumen = pd.read_csv(tmp_path / "dashboard" / "modelos_2025.csv")
    detalle = pd.read_csv(tmp_path / "dashboard" / "comparacion_diaria_2025.csv")
    semanal = pd.read_csv(tmp_path / "dashboard" / "forecast_semanal.csv")
    assert set(resumen["run_id"]) == set(evaluaciones.values())
    assert set(resumen["papel"]) == {"champion", "challenger"}
    assert detalle.groupby("run_id").size().eq(datos.loc["2025", "indice"].notna().sum()).all()
    assert semanal["dia_semana_numero"].tolist() == list(range(1, 8))
    np.testing.assert_allclose(semanal["indice_predicho"], medianas.to_numpy())
    with pytest.raises(ValueError, match="festivos"):
        predict.predecir("2026-01-30", "2026-02-01", "challenger")
    with pytest.raises(ValueError, match="posterior|después"):
        predict.predecir("2025-12-31", "2026-01-01", "champion")
    with pytest.raises(ValueError, match="inicial"):
        predict.predecir("2026-02-01", "2026-01-30", "champion")
    with pytest.raises(ValueError, match="sin hora"):
        predict.predecir("2026-01-30 12:00", "2026-02-01", "champion")
    assert set(pd.read_csv(tmp_path / "salidas" / "metricas.csv")["run_id"]) == set(evaluaciones.values())


def test_dashboard_selecciona_por_familia_y_conserva_alias(tmp_path, monkeypatch, datos_completos):
    observados = datos_completos.loc["2025", "indice"].dropna()

    def evaluacion(run_id, familia, configuracion, ventana, error):
        detalle = pd.DataFrame({
            "fecha": observados.index, "indice_real": observados.to_numpy(),
            "indice_predicho": observados.to_numpy() * (1 + error / 100),
        })
        return register.Evaluacion(run_id, familia, configuracion, ventana, error, detalle)

    candidatos = [
        evaluacion("champ", "Baseline", "Mediana día semanal", "expansiva", 20),
        evaluacion("baseline-mejor", "Baseline", "Mediana mes y día", "expansiva", 15),
        evaluacion("chall", "LightGBM", "Más simple", "expansiva", 14),
        evaluacion("lgb-peor", "LightGBM", "Inicial", "1_ano", 25),
        evaluacion("prophet", "Prophet", "Tendencia plana", "2_ano", 17),
        evaluacion("sarimax", "SARIMAX", "SAR semanal", "expansiva", 18),
    ]
    monkeypatch.setattr(register, "evaluar_candidatos", lambda *_: candidatos)
    monkeypatch.setattr(register, "version_coincide", lambda *_: True)
    runs = {
        "version-champ": SimpleNamespace(data=SimpleNamespace(
            tags={"run_evaluacion_id": "champ"}, params={
                "familia": "Baseline", "configuracion": "Mediana día semanal",
                "fin_entrenamiento": "2025-12-31",
            },
        )),
        "version-chall": SimpleNamespace(data=SimpleNamespace(
            tags={"run_evaluacion_id": "chall"}, params={},
        )),
    }

    class Cliente:
        def get_model_version_by_alias(self, nombre, alias):
            return SimpleNamespace(run_id=f"version-{alias[:5]}")

        def get_run(self, run_id):
            return runs[run_id]

    monkeypatch.setattr(dashboard.mlflow, "MlflowClient", Cliente)
    monkeypatch.setattr(
        predict, "predecir",
        lambda inicio, fin, alias: pd.DataFrame({
            "fecha": pd.date_range(inicio, fin),
            "indice_predicho": 100 + pd.date_range(inicio, fin).day_of_week,
        }),
    )
    dashboard.exportar(datos_completos, "snapshot", tmp_path)
    modelos = pd.read_csv(tmp_path / "modelos_2025.csv")
    detalle = pd.read_csv(tmp_path / "comparacion_diaria_2025.csv")
    semanal = pd.read_csv(tmp_path / "forecast_semanal.csv")
    assert set(modelos["run_id"]) == {"champ", "baseline-mejor", "chall", "prophet", "sarimax"}
    assert modelos.set_index("run_id").loc["champ", "papel"] == "champion"
    assert modelos.set_index("run_id").loc["chall", "papel"] == "challenger"
    assert modelos.set_index("run_id").loc["prophet", "ventana"] == "2_ano"
    assert modelos.set_index("run_id").loc["chall", "wape_pct"] == pytest.approx(14)
    assert set(detalle["run_id"]) == set(modelos["run_id"])
    assert detalle.groupby("run_id").size().eq(len(observados)).all()
    assert semanal["dia_semana_numero"].tolist() == list(range(1, 8))
    assert semanal["indice_predicho"].tolist() == list(range(100, 107))

    runs["version-chall"].data.tags["run_evaluacion_id"] = "run-incomparable"
    with pytest.raises(ValueError, match="challenger.*evaluación comparable"):
        dashboard.exportar(datos_completos, "snapshot", tmp_path)
    runs["version-chall"].data.tags["run_evaluacion_id"] = "chall"

    runs["version-champ"].data.params["configuracion"] = "Mediana mes y día"
    with pytest.raises(ValueError, match="previsión semanal"):
        dashboard.exportar(datos_completos, "snapshot", tmp_path)


def crear_evaluacion(
    datos, tmp_path, snapshot, familia, configuracion, ventana, wape,
    *, omitir_dia=False, wape_registrado=None,
):
    observados = datos.loc["2025", "indice"].dropna()
    if omitir_dia:
        observados = observados.iloc[1:]
    with mlflow.start_run() as run:
        parametros = {
            "snapshot_id": snapshot, "familia": familia, "configuracion": configuracion,
            "ventana": ventana, "indice_base": "media_dias_abiertos_2022",
        }
        mlflow.log_params(parametros)
        mlflow.set_tags({"tipo": "evaluacion", "test_2025": "retrospectivo"})
        mlflow.log_metric("test_2025_wape_pct", wape if wape_registrado is None else wape_registrado)
        tabla = pd.DataFrame({
            "fecha": observados.index, "indice_real": observados.to_numpy(),
            "indice_predicho": observados.to_numpy() * (1 + wape / 100),
        })
        tabla["periodo"] = "test_2025"
        tabla["corte"] = "2025-01-01"
        tabla["run_id"] = run.info.run_id
        for clave, valor in parametros.items():
            if clave != "indice_base":
                tabla[clave] = valor
        ruta = tmp_path / "predicciones_evaluacion.csv"
        tabla.to_csv(ruta, index=False)
        mlflow.log_artifact(str(ruta))
        return run.info.run_id


def test_challenger_automatico_filtra_compara_y_conserva_empates(tmp_path, monkeypatch, datos_completos):
    configurar_mlflow(tmp_path / "mlflow")
    cliente = mlflow.MlflowClient()
    cliente.create_registered_model(register.NOMBRE_MODELO)
    datos = datos_completos
    snapshot = "snapshot-sintetico"
    crear_evaluacion(datos, tmp_path, snapshot, "Baseline", "Mediana día semanal", "expansiva", 10)
    crear_evaluacion(datos, tmp_path, snapshot, "SARIMAX", "Inicial", "expansiva", 18)
    mejor = crear_evaluacion(datos, tmp_path, snapshot, "LightGBM", "Más simple", "1_ano", 15)
    crear_evaluacion(datos, tmp_path, "otro-snapshot", "LightGBM", "Inicial", "expansiva", 1)

    reproducciones = []
    monkeypatch.setattr(register, "comprobar_reproduccion", lambda _, evaluacion: reproducciones.append(evaluacion.run_id))

    def registrar_falso(_, snapshot_id, familia, configuracion, evaluacion, ventana):
        with mlflow.start_run() as run:
            mlflow.log_params({
                "snapshot_id": snapshot_id, "familia": familia, "configuracion": configuracion,
                "ventana": ventana, "fin_entrenamiento": "2025-12-31",
                "indice_base": "media_dias_abiertos_2022",
            })
            mlflow.set_tags({"tipo": "produccion", "run_evaluacion_id": evaluacion})
            version = cliente.create_model_version(
                register.NOMBRE_MODELO, tmp_path.as_uri(), run.info.run_id
            )
            return str(version.version)

    monkeypatch.setattr(register, "registrar", registrar_falso)
    monkeypatch.setattr(register, "firma_coincide", lambda version, _: version is not None)
    versiones = register.actualizar_candidatos(datos, snapshot)
    assert versiones is not None
    challenger = cliente.get_model_version_by_alias(register.NOMBRE_MODELO, "challenger")
    run = cliente.get_run(challenger.run_id)
    assert run.data.tags["run_evaluacion_id"] == mejor
    assert run.data.params["ventana"] == "1_ano"
    assert len(reproducciones) == 2

    crear_evaluacion(datos, tmp_path, snapshot, "Prophet", "Inicial", "expansiva", 15)
    assert register.actualizar_candidatos(datos, snapshot) == versiones
    assert len(reproducciones) == 2

    nuevo = crear_evaluacion(datos, tmp_path, snapshot, "LightGBM", "Error absoluto", "expansiva", 9)
    nuevas = register.actualizar_candidatos(datos, snapshot)
    assert nuevas is not None
    assert nuevas["champion"] == versiones["champion"]
    assert nuevas["challenger"] != versiones["challenger"]
    challenger = cliente.get_model_version_by_alias(register.NOMBRE_MODELO, "challenger")
    assert cliente.get_run(challenger.run_id).data.tags["run_evaluacion_id"] == nuevo
    assert reproducciones[-1] == nuevo

    monkeypatch.setattr(
        register, "firma_coincide",
        lambda version, _: version is not None and str(version.version) != nuevas["champion"],
    )
    migradas = register.actualizar_candidatos(datos, snapshot)
    assert migradas["champion"] != nuevas["champion"]
    assert migradas["challenger"] == nuevas["challenger"]
    champion = cliente.get_model_version_by_alias(register.NOMBRE_MODELO, "champion")
    assert cliente.get_run(champion.run_id).data.tags["run_evaluacion_id"] == reproducciones[-1]


def test_evaluacion_unica_deja_registro_pendiente(tmp_path, datos_completos, capsys):
    configurar_mlflow(tmp_path / "mlflow")
    assert register.version_actual("champion") is None
    crear_evaluacion(
        datos_completos, tmp_path, "snapshot-sintetico", "Baseline", "Mediana día semanal",
        "expansiva", 10,
    )
    assert register.actualizar_candidatos(datos_completos, "snapshot-sintetico", True) is None
    assert "Registro pendiente" in capsys.readouterr().out


def test_entrenamiento_cli_actualiza_challenger(monkeypatch, datos_completos):
    llamadas = []
    exportaciones = []
    monkeypatch.setattr("sys.argv", [
        "train", "snapshot-sintetico", "--familia", "LightGBM", "--configuracion", "Más simple",
    ])
    monkeypatch.setattr(train, "resolver_snapshot", lambda _: Path("snapshot"))
    monkeypatch.setattr(train, "preparar_features", lambda _: datos_completos)
    monkeypatch.setattr(train, "configurar_mlflow", lambda: None)
    monkeypatch.setattr(train, "ejecutar", lambda *args: "evaluacion")
    monkeypatch.setattr(
        register, "actualizar_candidatos",
        lambda datos, snapshot, permitir_pendientes: (
            llamadas.append((datos, snapshot, permitir_pendientes)) or {"champion": "1"}
        ),
    )
    monkeypatch.setattr(dashboard, "exportar", lambda datos, snapshot: exportaciones.append((datos, snapshot)))
    train.main()
    assert len(llamadas) == 1
    assert llamadas[0][0] is datos_completos
    assert llamadas[0][1:] == ("snapshot-sintetico", True)
    assert exportaciones == [(datos_completos, "snapshot-sintetico")]


def test_registro_cli_actualiza_dashboard(monkeypatch, datos_completos):
    exportaciones = []
    monkeypatch.setattr("sys.argv", ["register", "snapshot-sintetico"])
    monkeypatch.setattr(register, "resolver_snapshot", lambda _: Path("snapshot"))
    monkeypatch.setattr(register, "preparar_features", lambda _: datos_completos)
    monkeypatch.setattr(register, "configurar_mlflow", lambda: None)
    monkeypatch.setattr(register, "actualizar_candidatos", lambda *_: {"champion": "1"})
    monkeypatch.setattr(dashboard, "exportar", lambda datos, snapshot: exportaciones.append((datos, snapshot)))
    register.main()
    assert exportaciones == [(datos_completos, "snapshot-sintetico")]


def test_fallo_al_reentrenar_no_cambia_alias(tmp_path, monkeypatch, datos_completos):
    configurar_mlflow(tmp_path / "mlflow")
    cliente = mlflow.MlflowClient()
    cliente.create_registered_model(register.NOMBRE_MODELO)
    snapshot = "snapshot-sintetico"
    crear_evaluacion(datos_completos, tmp_path, snapshot, "Baseline", "Mediana día semanal", "expansiva", 10)
    crear_evaluacion(datos_completos, tmp_path, snapshot, "LightGBM", "Más simple", "expansiva", 15)
    monkeypatch.setattr(register, "comprobar_reproduccion", lambda *_: None)
    llamadas = []

    def registrar_falla_en_challenger(*args):
        llamadas.append(args[2])
        if args[2] == "LightGBM":
            raise RuntimeError("error de entrenamiento")
        return "1"

    monkeypatch.setattr(register, "registrar", registrar_falla_en_challenger)
    with pytest.raises(RuntimeError, match="error de entrenamiento"):
        register.actualizar_candidatos(datos_completos, snapshot)
    assert llamadas == ["Baseline", "LightGBM"]
    assert not cliente.get_registered_model(register.NOMBRE_MODELO).aliases


def test_evaluaciones_requieren_2025_completo(datos_completos):
    with pytest.raises(ValueError, match="calendario completo"):
        register.evaluar_candidatos("snapshot-sintetico", datos_completos.loc[:"2025-06-30"])


@pytest.mark.parametrize(
    ("opciones", "mensaje"),
    [({"omitir_dia": True}, "mismos días"), ({"wape_registrado": 1}, "no coincide")],
)
def test_rechaza_evaluaciones_incomparables(tmp_path, datos_completos, opciones, mensaje):
    configurar_mlflow(tmp_path / "mlflow")
    crear_evaluacion(
        datos_completos, tmp_path, "snapshot-sintetico", "LightGBM", "Inicial", "expansiva", 20,
        **opciones,
    )
    with pytest.raises(ValueError, match=mensaje):
        register.evaluar_candidatos("snapshot-sintetico", datos_completos)


@pytest.mark.parametrize(("ventana", "inicio"), [("1_ano", "2025-01-01"), ("2_ano", "2024-01-01")])
def test_registro_respeta_ventana_seleccionada(tmp_path, monkeypatch, datos_completos, ventana, inicio):
    configurar_mlflow(tmp_path / "mlflow")
    evaluacion = crear_evaluacion(
        datos_completos, tmp_path, "snapshot-sintetico", "LightGBM", "Inicial", ventana, 20
    )
    entrenamientos = []
    monkeypatch.setattr(register, "ModeloCalendario", lambda _, __, datos: entrenamientos.append(datos) or object())
    monkeypatch.setattr(mlflow.pyfunc, "log_model", lambda **_: SimpleNamespace(model_uri="modelo"))
    monkeypatch.setattr(mlflow, "register_model", lambda *_: SimpleNamespace(version="1"))
    register.registrar(datos_completos, "snapshot-sintetico", "LightGBM", "Inicial", evaluacion, ventana)
    assert entrenamientos[0].index.min() == pd.Timestamp(inicio)
    assert entrenamientos[0].index.max() == pd.Timestamp("2025-12-31")


def test_se_rechaza_un_modelo_que_no_reproduce_su_evaluacion(tmp_path, monkeypatch, datos_completos):
    configurar_mlflow(tmp_path / "mlflow")
    crear_evaluacion(
        datos_completos, tmp_path, "snapshot-sintetico", "LightGBM", "Inicial", "expansiva", 20
    )
    evaluacion = register.evaluar_candidatos("snapshot-sintetico", datos_completos)[0]
    modificadas = evaluacion.predicciones.copy()
    modificadas["indice_predicho"] += 1
    monkeypatch.setattr(train, "evaluar_corte", lambda *args: (modificadas, None))
    with pytest.raises(ValueError, match="no se reproduce"):
        register.comprobar_reproduccion(datos_completos, evaluacion)
