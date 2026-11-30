# Manual de operacion MVP v1.0

## Inicio y diagnostico
Desde la raiz del repositorio, con `.env` configurado (claves privadas independientes), ejecutar `docker compose up --build -d --wait`. Consultar `docker compose ps` y `curl http://localhost:8001/health`. Si falla, revisar `docker compose logs --tail=100 api dashboard`, comprobar archivos de datos y permisos y reiniciar con `docker compose up -d --wait`. No publicar claves ni eliminar SQLite.

## Entrenamiento y publicacion
Activar el entorno Python con dependencias de `requirements-mlops.txt` y Java 21. Recuperar el Parquet original verificado (no incluido en Git por su tamano). Ejecutar `python mlops/pipeline.py && python mlops/publicar.py --generar`. Si la compuerta rechaza, mantener el modelo activo y revisar el reporte. Si acepta, ejecutar `python mlops/monitorear.py`, verificar `data/modelo_activo.json`, el dashboard y `python tests/verificar_modelo_v1.py`. El publicador respalda resultados y SQLite. Ante una falla de publicacion, verificar la restauracion y el estado de servicios antes de reintentar.

## Deriva
Ejecutar `python mlops/monitorear.py` con los datos disponibles. El monitoreo actual compara medias del ultimo mes historico con las de entrenamiento, no es un servicio en tiempo real. Si detecta alerta, revisar calidad y distribucion de datos; evaluar reentrenamiento y publicar solo si se supera la compuerta. No modificar el umbral para forzar una aceptacion.

## Seguridad, costos y pruebas
Mantener las claves en `.env`, cambiar cualquier clave expuesta y no publicar la API sin autenticacion ni HTTPS remoto. Revisar alertas de administracion y FinOps. Los costos de referencia no son facturas; registrar gastos comprobados por separado. Ejecutar `python tests/verificar_api_v1.py` y `python tests/verificar_modelo_v1.py` tras cambios. Las pruebas de carga se ejecutan por separado en un entorno autorizado.
