# Ficha del modelo de previsión diaria

## Uso previsto

El modelo apoya la planificación comercial de la tienda de una bodega. Predice
la facturación total diaria como índice, **suponiendo que la tienda abre**.
El índice 100 representa la facturación media de los días abiertos de 2022.
No predice aperturas ni cierres y no permite calcular beneficios o rentabilidad.

La inferencia es batch: el flujo carga el modelo registrado en MLflow y exporta
un CSV para su análisis en Power BI. Es una herramienta académica de apoyo, no
una decisión automática ni un servicio público.

## Datos y modelo

El histórico procede de los cierres diarios de caja de 2022 a 2025. Los días
cerrados no se utilizan como ventas cero. Los datos reales son privados; el
repositorio contiene una muestra ficticia para ilustrar su estructura.

El **champion provisional** es la mediana de los índices históricos de cada
día de la semana. No distingue meses ni festivos. El **challenger** actual es
LightGBM «Más simple», que utiliza variables de día, mes y festivo. Su selección
puede cambiar al comparar nuevas ejecuciones compatibles por WAPE en 2025; el
champion no se promociona automáticamente.

Las nuevas versiones se registran con una firma de entrada y salida. Todos
reciben fechas y devuelven fechas e índices previstos; los modelos distintos
de los baselines requieren además un indicador de festivo. Las fechas deben
formar un calendario diario continuo desde el día siguiente al entrenamiento.
Al actualizar los alias se vuelve a registrar cualquier versión sin firma,
después de comprobar que su evaluación sigue siendo reproducible.

## Evaluación retrospectiva de 2025

Los siguientes resultados comparan predicciones para los 308 días que abrieron
en 2025. Los modelos evaluados se entrenaron con datos hasta 2024:

| Modelo | MAPE | WAPE | Sesgo medio |
|---|---:|---:|---:|
| Champion: mediana día semanal | 32,12 % | 26,70 % | +1,61 puntos de índice |
| Challenger: LightGBM «Más simple» | 32,65 % | 26,78 % | +2,96 puntos de índice |

El WAPE es la suma de errores absolutos diarios dividida por la suma de índices
reales; no es el error neto del total anual. El sesgo positivo indica
sobreestimación media. Se prioriza WAPE para seleccionar el challenger porque
da mayor peso a los días de mayor facturación.

2025 ya se ha utilizado para elegir configuraciones, por lo que estos resultados
son retrospectivos y no garantizan el comportamiento futuro. Las versiones
registradas se reentrenan hasta 2025: estas métricas no son una evaluación
independiente de esas versiones. Es necesario contrastar futuras predicciones
con datos nuevos antes de extraer conclusiones sobre su rendimiento.

## Limitaciones

- Los resultados dependen del número y la composición de los días abiertos.
- El champion no refleja estacionalidad mensual, festivos ni eventos.
- El calendario futuro de festivos no se conoce automáticamente. Para
  modelos que lo necesitan debe declararse la hipótesis usada.
- Los índices no aportan información sobre costes, márgenes ni otros canales.
