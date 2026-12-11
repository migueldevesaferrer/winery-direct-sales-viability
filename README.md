# Winery Direct Sales Viability

Proyecto académico para apoyar la planificación comercial de la venta directa de
una bodega mediante la previsión de su facturación diaria. Los resultados se
expresan como índices, no como importes en euros.

## Resumen

**Problema.** Apoyar la planificación comercial de la tienda de una bodega previendo su facturación diaria de venta directa, sin exponer importes reales: el objetivo se expresa como un índice con base 100 en la media diaria de los días abiertos de 2022.

**Enfoque.** El flujo prepara un snapshot verificable de los datos, evalúa 30 combinaciones de modelos con cortes temporales, registra champion y challenger en MLflow y exporta la previsión y las tablas de comparación para Power BI. Todo se ejecuta de forma reproducible con Docker; el repositorio incluye tests automatizados y CI.

**Resultado principal.** En la evaluación retrospectiva de 2025 (308 días abiertos, modelos entrenados hasta 2024), el champion —la mediana histórica por día de la semana— obtuvo un WAPE del 26,70 %, ligeramente mejor que el challenger LightGBM «Más simple» (26,78 %). Por eso la previsión operativa usa el champion, sin promocionar automáticamente un modelo más complejo que no mejora el resultado. La previsión predeterminada cubre diciembre de 2026 y enero de 2027, suponiendo que la tienda abre todos los días.

**Alcance.** Es una herramienta académica de apoyo a la planificación, no una decisión automática: no predice cierres, no incorpora mes ni festivos en el champion y los resultados de 2025 son retrospectivos, no una garantía de rendimiento futuro. La ficha completa está en [docs/model_card.md](docs/model_card.md).

## Datos y confidencialidad

El histórico de ventas de 2022 a 2025 y los resultados derivados son privados y
no se incluyen en el repositorio. La carpeta [data/sample](data/sample/README.md)
contiene datos ficticios para mostrar la estructura de preparación de datos.

La muestra no tiene días abiertos de todos los días de la semana, por lo que no
sirve para entrenar el flujo completo sin ampliarla. El archivo Gold real debe
estar disponible localmente en `data/processed/ventas_gold.csv`.

## Preparación y ejecución

Con Docker Desktop instalado y en ejecución, desde la raíz del proyecto:

```powershell
New-Item -ItemType Directory -Force data\salidas | Out-Null
docker compose up --build
```

La carpeta de salida debe existir y pertenecer al usuario que ejecuta Docker.
En Linux puede crearse con `mkdir -p data/salidas`. Los CSV conservan permisos
privados y, cuando el contenedor se ejecuta como root en Linux, pertenecen al
propietario de esa carpeta.

Compose inicia MLflow y ejecuta el flujo completo: prepara los datos, evalúa las
30 combinaciones exploradas, registra los modelos y genera la previsión del
champion. La primera ejecución puede tardar bastante. En las siguientes se
reutilizan los pasos completados si no han cambiado los datos, el código ni las
dependencias. El progreso y los modelos se conservan en un volumen local de
Docker, separado de cualquier instalación local previa de MLflow.

La interfaz de MLflow está en [localhost:5000](http://localhost:5000). Los CSV
para Power BI se guardan en `data/salidas`. El forecast predeterminado cubre
diciembre de 2026 y enero de 2027; las variables `WINERY_INICIO` y `WINERY_FIN`
permiten cambiar el periodo en formato `AAAA-MM-DD`.

El forecast se sustituye al generarlo de nuevo. Los CSV de evaluación acumulan
ejecuciones: utiliza `run_id` para distinguirlas.
La predicción incluye todas las fechas, suponiendo que la tienda abre todos los
días; el modelo no predice cierres. El champion asigna el mismo índice a cada
fecha con el mismo día de la semana. No utiliza el mes ni los festivos.

Para la página de modelos de Power BI, el flujo también sustituye estos CSV
resumidos en `data/salidas`:

- `modelos_2025.csv`: champion, challenger y mejor configuración disponible
  por familia según WAPE de 2025, con ventana, métricas y `run_id`.
- `comparacion_diaria_2025.csv`: una fila por día abierto y modelo seleccionado,
  con índices reales y predichos. Relaciónalo con el anterior por `run_id` y
  selecciona un solo modelo antes de agregar el índice real.
- `forecast_semanal.csv`: siete índices del champion ordenados de lunes a
  domingo, sin fechas. Supone apertura; no predice cierres.

El champion y el challenger siempre se incluyen, aunque no sean el mejor de su
familia. Las configuraciones se comparan sobre el mismo snapshot y los mismos
días abiertos. La previsión semanal solo es válida para el champion actual de
mediana semanal; si este cambia a otro tipo de modelo, la exportación avisa
con un error en lugar de presentar siete valores engañosos.

Para regenerar únicamente estos tres archivos desde el registro local actual:

```powershell
uv run python -m winery_direct_sales_viability.modeling.dashboard
```

El flujo Docker utiliza su propio registro, distinto del registro local.
Los scripts de entrenamiento y registro actualizan los CSV resumidos al
actualizar los alias.

Para detener los servicios conservando los resultados:

```powershell
docker compose down
```

El Gold se monta en el contenedor en modo de solo lectura y no se incluye en la
imagen. Los datos de origen, snapshots, modelos y bases de MLflow se conservan
localmente; la bodega autoriza mostrar los índices y métricas. El repositorio
ignora las salidas bajo `data` excepto la muestra sintética.

## Flujo de MLflow

1. [snapshot.py](winery_direct_sales_viability/snapshot.py) identifica y
   conserva una copia verificable de los datos utilizados.
2. [features.py](winery_direct_sales_viability/features.py) valida los datos y
   calcula el índice de ventas, con base 100 en la media diaria de 2022.
3. [train.py](winery_direct_sales_viability/modeling/train.py) entrena y compara
   los modelos mediante cortes temporales; [evaluar.py](winery_direct_sales_viability/modeling/evaluar.py)
   calcula las métricas y exporta los resultados.
4. [register.py](winery_direct_sales_viability/modeling/register.py) conserva el
   champion y selecciona automáticamente el challenger por WAPE en 2025 entre
   evaluaciones comparables; reentrena los modelos con su ventana y los vincula
   a su evaluación previa.
5. [predict.py](winery_direct_sales_viability/modeling/predict.py) genera el
   forecast del champion. [flujo.py](winery_direct_sales_viability/modeling/flujo.py)
   coordina los pasos anteriores y [tracking.py](winery_direct_sales_viability/modeling/tracking.py)
   configura MLflow. [dashboard.py](winery_direct_sales_viability/modeling/dashboard.py)
   prepara las tres tablas resumidas para Power BI.

El champion es la mediana por día de la semana; con los resultados actuales, el
challenger es LightGBM «Más simple». Al ejecutar el flujo o el script de entrenamiento,
se revisan los runs del mismo snapshot y se actualiza el challenger si otra
configuración obtiene menor WAPE. El champion no cambia automáticamente. La
selección no vigila MLflow continuamente: los runs creados por otras vías se
revisan en la siguiente ejecución del flujo o del registro. Se usa 2025, ya
observado; no es una prueba ciega de rendimiento futuro.
Los modelos registrados se reentrenan hasta 2025: sus métricas anteriores no son
una evaluación independiente de esas versiones. Los notebooks recogen la
exploración previa. La [ficha del modelo](docs/model_card.md) resume el uso,
las métricas y sus limitaciones. Los modelos nuevos se registran con una firma
de entradas y salidas. Al actualizar los alias, las versiones antiguas sin esa
firma se reentrenan y registran de nuevo con la misma evaluación, si esta se
reproduce. La versión anterior no se modifica.

## Tests

Las pruebas utilizan datos sintéticos. Con `uv` instalado:

```powershell
uv run pytest -q --cov=winery_direct_sales_viability --cov-report=term-missing --cov-fail-under=51
```

La prueba opcional de Docker y otras comprobaciones se describen en
[CONTRIBUTING.md](CONTRIBUTING.md). CI también revisa las dependencias con
`pip-audit` y busca posibles secretos en los archivos versionados con
`detect-secrets`.

## Organización

```text
data/sample/                     Datos sintéticos de ejemplo
docs/entregas/                   Documentación académica
notebooks/                       Exploración y pruebas de modelos
references/                      Consultas Power Query de preparación
tests/                           Pruebas automatizadas
winery_direct_sales_viability/   Preparación y flujo de modelado
Dockerfile y compose.yaml        Entorno y ejecución con Docker
pyproject.toml y uv.lock         Dependencias reproducibles
```
