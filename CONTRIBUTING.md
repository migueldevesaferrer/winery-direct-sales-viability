# Contribuir

## Entorno y comprobaciones

El proyecto usa Python 3.13.14 y `uv`. Desde la raíz:

```powershell
uv sync --locked
uv run ruff check winery_direct_sales_viability tests
uv run pytest -q
```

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
- No subas datos reales, snapshots, bases de MLflow, modelos, credenciales,
  archivos de Power BI ni salidas derivadas de la bodega. Los índices también
  pueden ser sensibles. Comprueba los archivos antes de compartirlos.
- La muestra de `data/sample` es ficticia; usa exclusivamente datos sintéticos
  para pruebas, ejemplos y automatizaciones públicas.
