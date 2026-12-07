# Entrega 4 - Diseño del frontal y experiencia de usuario

## 1. Utilidad y valor del producto

El producto está dirigido a la persona responsable de la bodega. Le permite
analizar la evolución de la venta directa, identificar patrones de actividad y
consultar una referencia de facturación diaria prevista. Los resultados se
expresan en índices, con base 100 en la media de los días abiertos de 2022.

El dashboard apoya la planificación y la interpretación del canal, pero no
decide si debe cerrarse ni permite evaluar su rentabilidad sin costes ni márgenes.

## 2. Flujo de usuario

1. Consultar la portada para entender el contexto y el índice.
2. Explorar el análisis histórico con los filtros de periodo disponibles.
3. Comparar los modelos con la realidad de 2025 y seleccionar uno para ver
   sus predicciones frente a los valores observados.
4. Consultar la referencia semanal del champion y revisar las conclusiones.

La selección de un modelo filtra resultados ya calculados: no vuelve a
entrenarlo ni genera una nueva previsión.

## 3. Diseño del frontal

Se plantea realizar el informe de Power BI con cuatro secciones:

1. **Portada y contexto:** objetivo, periodo y significado del índice.
2. **Análisis histórico:** evolución, aperturas y patrones estacionales.
3. **Modelos:** tabla de WAPE, MAPE y sesgo y gráfica de realidad frente a
   predicción en 2025.
4. **Previsión y conclusiones:** referencia del champion por día semanal,
   principales hallazgos, limitaciones y líneas futuras.

### Capturas del dashboard

**1. Portada y contexto**

![Portada y contexto](../../reports/figures/01_portada.png)

**2. Análisis histórico**

![Análisis histórico](../../reports/figures/02_analisis_historico.png)

**3. Modelos**

![Comparación de modelos](../../reports/figures/03_modelos.png)

**4. Previsión y conclusiones**

![Previsión y conclusiones](../../reports/figures/04_prevision_conclusiones.png)

## 4. Experiencia de usuario

La comparación de modelos y la previsión futura se muestran por separado.
La tabla identifica champion y challenger; un selector permite comparar un
modelo con la realidad sin superponer todas las líneas. La gráfica puede
mostrar la media por mes de los días abiertos y permitir consultar el detalle
diario.

Las fechas y métricas indican que la evaluación corresponde a 2025. Una nota
junto a la previsión explica que se supone que la tienda abre y que el champion
no distingue meses ni festivos. 

## 5. Continuidad hacia el MVP final

El MVP mostrará el análisis existente con contexto, comparación de modelos,
previsión y conclusiones. Power BI utilizará el Gold preparado en la
[entrega 2](02_datos_y_preparación.md) y los CSV generados.

La previsión semanal muestra los siete valores del champion actual. Como
mejoras futuras se podría estudiar la complementación del estudio con márgenes y costes para evaluar realmente la rentabilidad del canal de venta directo.
