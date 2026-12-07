# Registro de cambios

## Sin publicar

### Añadido

- Flujo local de snapshot, preparación de índices y evaluación temporal de
  configuraciones baseline, SARIMAX, Prophet y LightGBM.
- Seguimiento de experimentos en MLflow, registro provisional de champion y
  challenger y previsiones condicionadas a la apertura, exportadas a CSV.
- Pruebas con datos sintéticos para validación de datos, métricas, integridad,
  fuga temporal, registro y previsión.
- Docker Compose ejecuta el flujo completo con MLflow, datos privados montados
  en lectura y resultados persistentes en `data/salidas`.
- Integración continua de comprobaciones Python y Docker, y guía de contribución.
- Firma de entradas y salidas de los modelos registrados y ficha del modelo.
- Cobertura de tests, auditoría de dependencias y búsqueda de posibles secretos
  en integración continua.
- Tablas resumidas para Power BI: comparación de modelos y predicciones de
  2025, y previsión semanal del champion.

### Corregido

- La previsión ya no exige un calendario futuro de aperturas; el escenario de
  SARIMAX sin festivos debe indicarse explícitamente.
- La preparación de índices sustituye la plantilla de `features.py`.
- El challenger se selecciona por WAPE de 2025 entre evaluaciones comparables y
  se reentrena con la misma ventana, sin cambiar automáticamente el champion.
- Los CSV creados por Docker en Linux pertenecen al propietario de la carpeta
  de salidas, conservando permisos privados.
- El escáner de secretos reconoce como falsos positivos revisados los gráficos
  PNG guardados en los notebooks y continúa buscando secretos nuevos.
- El CSV de forecast ya no incluye una columna de condición; la previsión sigue
  suponiendo que la tienda abre.
