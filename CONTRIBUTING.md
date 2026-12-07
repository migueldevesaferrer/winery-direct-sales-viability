# Contribuir

## Entorno y comprobaciones

El proyecto usa Python 3.13.14 y `uv`. Desde la raíz:

```powershell
uv sync --locked
uv run ruff check winery_direct_sales_viability tests
uv run pytest -q --cov=winery_direct_sales_viability --cov-report=term-missing --cov-fail-under=51
uv run pip-audit
$env:PYTHONUTF8 = "1"
uv run detect-secrets-hook --no-verify --baseline .secrets.baseline (git ls-files)
```

El umbral de cobertura es el 51 % del paquete, por encima del 50 % de la
rúbrica; mide código ejecutado, no corrección. La auditoría consulta
vulnerabilidades conocidas de las dependencias instaladas. El escaneo de
secretos comprueba los archivos versionados, no el historial de Git ni los
datos ignorados. La variable `PYTHONUTF8` evita que Windows omita archivos UTF-8.
El baseline `.secrets.baseline` contiene únicamente los gráficos PNG existentes
revisados como falsos positivos; los notebooks siguen sometidos al escaneo.
Ante un nuevo hallazgo, revísalo antes de actualizar el baseline: nunca añadas
automáticamente secretos reales como excepciones. El escaneo no intenta
verificar posibles secretos mediante peticiones de red.

Las pruebas usan datos sintéticos y directorios temporales; no requieren el Gold
real. La prueba de Docker se omite por defecto. Con Docker Desktop activo:

```powershell
$env:RUN_DOCKER_TESTS = "1"
uv run pytest tests\test_docker.py -q
Remove-Item Env:\RUN_DOCKER_TESTS
```

La prueba crea un proyecto, volumen e imagen de Compose aislados y los elimina al acabar.
Construye una imagen y puede tardar varios minutos. GitHub Actions ejecuta las
comprobaciones de Python y la prueba Docker en trabajos separados.

## Cambios

- Trabaja en una rama y describe el objetivo y las pruebas en el pull request.
- Mantén los cambios acotados, añade pruebas de comportamiento y actualiza la
  documentación relacionada cuando corresponda.
- Utiliza mensajes de commit convencionales, por ejemplo `feat: add forecast`
  o `fix: validate dates`. Registra cambios relevantes en `CHANGELOG.md` bajo
  `Sin publicar`.
- Si modificas dependencias, actualiza `uv.lock` y comprueba `uv lock --check`.
- No subas importes, archivos de origen, snapshots, bases de MLflow, modelos,
  credenciales ni archivos de Power BI sin autorización. Está autorizado
  mostrar índices y métricas; comprueba que no se incluyan otros datos privados.
- La muestra de `data/sample` es ficticia; usa exclusivamente datos sintéticos
  para pruebas, ejemplos y automatizaciones públicas.
