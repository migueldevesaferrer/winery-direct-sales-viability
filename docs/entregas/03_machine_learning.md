# Entrega 3 - Machine Learning

## 1. Qué problema resuelve el modelo

La solución incorpora una previsión de la **facturación total diaria de la
tienda, suponiendo que abre**. Se trata de un problema de predicción temporal.
La persona responsable de la bodega puede utilizarla como referencia para
planificar la atención y los recursos de la tienda.

Esta previsión complementa el análisis de la evolución del canal de venta
directa descrito en la [entrega de datos](02_datos_y_preparación.md). No
predice las aperturas ni determina por sí sola si el canal debe cerrar: no se
dispone de costes ni márgenes para evaluar su rentabilidad.

## 2. Datos de entrada y salida

Se parte del Gold diario de 2022 a 2025. El objetivo es la facturación total,
expresada como índice: **100 equivale a la media de facturación de los días
abiertos de 2022**. Así se comparan las predicciones sin mostrar importes.

Los modelos aprenden de los índices históricos de los días abiertos y utilizan
la fecha; según la configuración, también emplean el día de la semana, el mes
y un indicador de festivo. La mediana semanal solo utiliza el día de la
semana. Los días cerrados se mantienen en el calendario como valores no
observados, no como ventas cero.

En cada predicción se conocen las fechas futuras, pero no sus ventas ni si la
tienda abrirá. Para evaluar los modelos que usan festivos se supone conocido el
calendario del periodo previsto; para una previsión futura debe estar disponible
o declararse una hipótesis. Las ventas posteriores al corte se usan únicamente
para evaluar. La menor frecuencia de domingos abiertos y la ausencia de datos
sobre eventos o costes limitan la interpretación.

## 3. Baseline y selección de modelos

Se exploraron **30 combinaciones** de configuración y ventana:

- **Baselines:** mediana por día semanal, mediana por mes y día, y referencias
  anuales naïve, media y mediana.
- **SARIMAX:** configuraciones con relaciones diarias y semanales, además de
  una variante que distingue los sábados de temporada alta.
- **Prophet:** variantes de tendencia lineal, plana o regularizada y cambios
  en la estacionalidad anual y semanal.
- **LightGBM:** variantes de error cuadrático o absoluto, complejidad de los
  árboles y variables de calendario.

La **mediana por día semanal** se usa como referencia principal: asigna a cada
fecha la mediana histórica del mismo día de la semana. Permite comprobar si
los modelos más complejos mejoran realmente una solución sencilla.

## 4. Validación y evaluación

Se realizaron cortes **trimestrales y anuales**: en 2023–2024 para la ventana
expansiva y en 2024 para las ventanas móviles. En algunas configuraciones se
exploraron también horizontes de 30 y 180 días. Cada corte se entrena con datos
anteriores al periodo previsto.

Para comparar **2025 completo** se probaron estas ventanas:

| Ventana | Entrenamiento para prever 2025 |
|---|---|
| Expansiva | Todo el histórico de 2022–2024 |
| Móvil de un año | 2024 |
| Móvil de dos años | 2023–2024 |

Las ventanas móviles se probaron en SARIMAX inicial, Prophet con tendencia
plana y LightGBM inicial, no en todas las configuraciones. En todos los casos,
la comparación de 2025 utiliza los mismos **308 días que realmente abrieron**.

Se priorizó el **WAPE**, que divide la suma de errores absolutos diarios entre
la suma de índices reales y da mayor peso a los días con más facturación. Se
complementa con el **MAPE**, media del error porcentual diario, y el **sesgo**,
media de predicción menos realidad en puntos de índice.

Las mejores configuraciones por WAPE de cada familia, con ventana expansiva,
fueron:

| Familia | Configuración | MAPE | WAPE | Sesgo |
|---|---|---:|---:|---:|
| Baseline | Mediana día semanal | 32,12 % | 26,70 % | +1,61 |
| LightGBM | Más simple | 32,65 % | 26,78 % | +2,96 |
| Prophet | Tendencia plana + anual suave | 34,72 % | 27,73 % | +7,51 |
| SARIMAX | SAR semanal | 34,69 % | 27,84 % | +7,52 |

El sesgo positivo indica sobreestimación media, no un porcentaje. El WAPE no es
el error neto del total anual y no garantiza la precisión de cada día. En
LightGBM, la variante **Error absoluto** obtuvo menor MAPE que "Más simple",
pero mayor WAPE: 26,92 % frente a 26,78 %.

Las ventas de 2025 no se utilizaron para entrenar estas predicciones, pero sí
para elegir las configuraciones. Por ello, el resultado es retrospectivo y no
garantiza el rendimiento futuro.

## 5. Decisión y uso en el producto

Se eligió como **champion provisional** la mediana semanal: obtuvo el menor
WAPE de las combinaciones comparadas en 2025 y es sencilla de interpretar.
El **challenger** es LightGBM "Más simple", la alternativa con menor WAPE
después del champion. La diferencia es pequeña y el error sigue siendo
considerable; la solución es una referencia para el MVP, no una garantía.

Las versiones registradas se reentrenan hasta 2025. Las métricas anteriores
corresponden a los modelos evaluados hasta 2024, no a una evaluación
independiente de esas versiones. El flujo exporta un CSV con la fecha y el
índice previsto para Power BI, siempre bajo la condición **"si abre"**. El
champion asigna el mismo valor a cada día semanal y no distingue meses ni
festivos.

Los experimentos pueden consultarse en los
[notebooks de modelos](../../notebooks/) y en el
[flujo de entrenamiento](../../winery_direct_sales_viability/modeling/train.py).
El [README](../../README.md) explica su ejecución: reproducir los resultados
reales requiere el Gold privado; la muestra sintética no permite ejecutar el
flujo completo sin ampliarse.
