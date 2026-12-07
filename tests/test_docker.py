"""Prueba opcional de Docker Compose con almacenamiento aislado y sintético."""

import json
import os
from pathlib import Path
import socket
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen
import uuid

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    os.environ.get("RUN_DOCKER_TESTS") != "1",
    reason="La prueba de Docker se activa con RUN_DOCKER_TESTS=1.",
)
def test_mlflow_docker_persiste_al_recrear_contenedor(tmp_path):
    proyecto = f"winery-test-{uuid.uuid4().hex[:12]}"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        puerto = sock.getsockname()[1]
    entorno = os.environ.copy()
    entorno["MLFLOW_PORT"] = str(puerto)
    muestra = ROOT / "data" / "sample" / "processed" / "ventas_gold_sintetico.csv"
    datos = pd.read_csv(muestra)
    fechas = pd.to_datetime(datos["fecha"])
    rng = np.random.default_rng(42)
    datos["total"] = 100 + 10 * np.sin(fechas.dt.day_of_year * 2 * np.pi / 365) + rng.normal(0, 15, len(datos))
    datos.loc[(fechas.dt.day_of_week == 6) & (fechas.dt.day % 3 == 0), "total"] = 0
    gold = tmp_path / "gold_sintetico.csv"
    datos.to_csv(gold, index=False)
    salidas = tmp_path / "salidas"
    salidas.mkdir()
    entorno["WINERY_GOLD"] = str(gold)
    entorno["WINERY_SALIDAS"] = str(salidas)
    ejecutar_flujo = (
        "from pathlib import Path; import pandas as pd; "
        "from winery_direct_sales_viability.modeling import flujo; "
        "flujo.train.configuraciones = lambda: ["
        "('Baseline', 'Mediana día semanal', None), ('SARIMAX', 'Inicial', None), "
        "('Prophet', 'Tendencia plana', None), ('LightGBM', 'Inicial', None)]; "
        "flujo.train.cortes = lambda *args: iter(["
        "('test_2025', pd.Timestamp('2025-01-01'), pd.Timestamp('2025-12-31'))]); "
        "flujo.ejecutar(Path('/app/input/ventas_gold.csv'), '2026-12-01', '2026-12-03')"
    )
    override = tmp_path / "compose-test.json"
    override.write_text(json.dumps({
        "services": {"flujo": {"command": ["python", "-c", ejecutar_flujo]}}
    }), encoding="utf-8")
    comando = [
        "docker", "compose", "-p", proyecto, "-f", str(ROOT / "compose.yaml"), "-f", str(override),
    ]

    def compose(*args):
        resultado = subprocess.run(
            [*comando, *args], cwd=ROOT, env=entorno, capture_output=True,
            encoding="utf-8", timeout=900, check=False,
        )
        if resultado.returncode:
            raise RuntimeError(
                f"Falló docker compose {' '.join(args)}:\n{resultado.stdout}\n{resultado.stderr}"
            )
        return resultado.stdout

    def esperar_mlflow():
        limite = time.monotonic() + 120
        while time.monotonic() < limite:
            try:
                with urlopen(f"http://127.0.0.1:{puerto}/health", timeout=2) as respuesta:
                    if respuesta.status == 200:
                        return
            except (URLError, TimeoutError, OSError):
                time.sleep(1)
        raise TimeoutError("MLflow no respondió a /health en 120 segundos.")

    def esperar_flujo():
        limite = time.monotonic() + 900
        while time.monotonic() < limite:
            contenedor = compose("ps", "-a", "-q", "flujo").strip()
            if contenedor:
                estado = subprocess.run(
                    ["docker", "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", contenedor],
                    capture_output=True, encoding="utf-8", timeout=30, check=True,
                ).stdout.strip()
                if estado.startswith("exited "):
                    if estado != "exited 0":
                        raise RuntimeError(f"El flujo falló ({estado}):\n{compose('logs', 'flujo')}")
                    return
            time.sleep(2)
        raise TimeoutError("El flujo no terminó en 900 segundos.")

    try:
        compose("build")
        compose("up", "-d", "mlflow")
        esperar_mlflow()
        comprobar_imagen = (
            "from pathlib import Path; "
            "assert Path('/app/data/sample/processed/ventas_gold_sintetico.csv').is_file(); "
            "prohibidos = ['/app/data/processed', '/app/data/snapshots', '/app/reports', "
            "'/app/.env', '/app/winery_direct_sales_viability/ejemplos_clase']; "
            "presentes = [p for p in prohibidos if Path(p).exists()]; "
            "assert not presentes, presentes"
        )
        compose("exec", "-T", "mlflow", "python", "-c", comprobar_imagen)
        compose(
            "exec", "-T", "mlflow", "pytest", "-q",
            "tests/test_data.py", "tests/test_flujo_mlflow.py", "tests/test_flujo_orquestacion.py",
        )
        compose("up", "-d")
        esperar_flujo()
        forecast = pd.read_csv(salidas / "forecast.csv")
        assert forecast["fecha"].tolist() == ["2026-12-01", "2026-12-02", "2026-12-03"]
        assert forecast["alias"].eq("champion").all()
        assert "condicion" not in forecast
        modelos = pd.read_csv(salidas / "modelos_2025.csv")
        detalle = pd.read_csv(salidas / "comparacion_diaria_2025.csv")
        semanal = pd.read_csv(salidas / "forecast_semanal.csv")
        assert len(modelos) == 4
        assert set(modelos["familia"]) == {"Baseline", "LightGBM", "Prophet", "SARIMAX"}
        assert set(detalle["run_id"]) == set(modelos["run_id"])
        assert semanal["dia_semana_numero"].tolist() == list(range(1, 8))
        metricas_antes = pd.read_csv(salidas / "metricas.csv")
        assert metricas_antes["run_id"].nunique() == 4
        candidatos = metricas_antes[
            metricas_antes["periodo"].eq("test_2025")
            & metricas_antes["agrupacion"].eq("conjunto")
            & ~(
                metricas_antes["familia"].eq("Baseline")
                & metricas_antes["configuracion"].eq("Mediana día semanal")
                & metricas_antes["ventana"].eq("expansiva")
            )
        ]
        mejor = candidatos.loc[candidatos["wape_pct"].idxmin(), "run_id"]
        consultar = (
            "import json, mlflow; "
            "from winery_direct_sales_viability.modeling.tracking import configurar_mlflow; "
            "configurar_mlflow(); c = mlflow.MlflowClient(); "
            "v = c.get_model_version_by_alias('ventas-diarias', 'challenger'); "
            "r = c.get_run(v.run_id); "
            "print(json.dumps({'version': v.version, 'evaluacion': r.data.tags['run_evaluacion_id']}))"
        )
        challenger = json.loads(compose("exec", "-T", "mlflow", "python", "-c", consultar).strip().splitlines()[-1])
        assert challenger["evaluacion"] == mejor
        assert modelos.set_index("papel").loc["challenger", "run_id"] == mejor
        compose("up", "-d")
        esperar_flujo()
        pd.testing.assert_frame_equal(pd.read_csv(salidas / "metricas.csv"), metricas_antes)
        assert json.loads(compose("exec", "-T", "mlflow", "python", "-c", consultar).strip().splitlines()[-1]) == challenger
        script = (
            "import json, mlflow; "
            "from winery_direct_sales_viability.modeling.tracking import configurar_mlflow; "
            "configurar_mlflow(); "
            "run = mlflow.start_run(); "
            "mlflow.log_metric('prueba', 42); "
            "mlflow.log_text('contenido sintético', 'prueba.txt'); "
            "mlflow.end_run(); "
            "print(json.dumps({'run_id': run.info.run_id}))"
        )
        salida = compose("exec", "-T", "mlflow", "python", "-c", script)
        run_id = json.loads(salida.strip().splitlines()[-1])["run_id"]
        compose("down")
        compose("up", "-d")
        esperar_mlflow()
        esperar_flujo()
        assert json.loads(compose("exec", "-T", "mlflow", "python", "-c", consultar).strip().splitlines()[-1]) == challenger
        with urlopen(
            f"http://127.0.0.1:{puerto}/api/2.0/mlflow/runs/get?run_id={run_id}",
            timeout=10,
        ) as respuesta:
            run = json.load(respuesta)["run"]
        assert run["info"]["status"] == "FINISHED"
        assert any(m["key"] == "prueba" and m["value"] == 42 for m in run["data"]["metrics"])
        verificar = (
            "import mlflow; "
            "from winery_direct_sales_viability.modeling.tracking import configurar_mlflow; "
            "configurar_mlflow(); "
            f"p = mlflow.artifacts.download_artifacts(run_id='{run_id}', artifact_path='prueba.txt'); "
            "assert open(p, encoding='utf-8').read() == 'contenido sintético'"
        )
        compose("exec", "-T", "mlflow", "python", "-c", verificar)
        pd.testing.assert_frame_equal(pd.read_csv(salidas / "metricas.csv"), metricas_antes)
    finally:
        compose("down", "--volumes", "--rmi", "local", "--remove-orphans")
