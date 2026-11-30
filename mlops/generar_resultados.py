import csv
import json
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.ml import PipelineModel

RAIZ = Path(__file__).resolve().parents[1]

DATOS = RAIZ / "data/processed/firms_mexico_limpio.parquet"
REPORTES = RAIZ / "report/evidencias/mlops"

# Recuperar el ultimo modelo aceptado
for archivo in sorted(REPORTES.glob("*.json"), reverse=True):
    reporte = json.loads(archivo.read_text())

    if reporte.get("aceptado"):
        break
else:
    raise RuntimeError("No hay modelos aceptados")

version = reporte["version_modelo"]

# Preparar resultados sin modificar el dashboard actual
SALIDA = RAIZ / "data/releases" / version
SALIDA.mkdir(parents=True, exist_ok=True)

spark = (
    SparkSession.builder
    .appName("Resultados MVP v1.0")
    .master("local[2]")
    .config("spark.driver.memory", "2g")
    .config("spark.hadoop.fs.defaultFS", "file:///")
    .getOrCreate()
)

spark.sparkContext.setLogLevel("ERROR")


# Guardar resultados como CSV
def guardar_csv(df, nombre):

    with open(SALIDA / nombre, "w", newline="") as archivo:
        escritor = csv.writer(archivo)
        escritor.writerow(df.columns)

        for fila in df.toLocalIterator():
            escritor.writerow(list(fila))

    print("Archivo generado:", nombre)


try:

    print("Modelo seleccionado:", version)

    modelo = PipelineModel.load(
        (RAIZ / reporte["ruta_modelo"]).as_uri()
    )

    datos = spark.read.parquet(DATOS.as_uri())

    columnas = reporte["configuracion"]["columnas"]

    datos = datos.select(
        columnas + [
            "confidence", "daynight", "acq_date",
            "anio", "mes", "hora"
        ]
    ).dropna()

    print("Generando agrupamientos...")

    predicciones = modelo.transform(datos).select(
        *datos.columns, "cluster"
    ).cache()

    # Ordenar agrupamientos por FRP promedio
    resumen = predicciones.groupBy("cluster").agg(
        F.count("*").alias("total_incendios"),
        F.round(F.avg("latitude"), 4).alias("lat_promedio"),
        F.round(F.avg("longitude"), 4).alias("lon_promedio"),
        F.round(F.avg("brightness"), 2).alias("brightness_promedio"),
        F.round(F.avg("frp"), 2).alias("frp_promedio"),
        F.round(F.max("frp"), 2).alias("frp_maximo"),
        F.round(F.avg("confidence_num"), 2).alias("confianza_promedio"),
        F.round(F.avg("daynight_num"), 2).alias("proporcion_dia")
    )

    orden = resumen.orderBy(
        F.desc("frp_promedio"), F.asc("cluster")
    ).select("cluster").collect()

    if len(orden) != 3:
        raise RuntimeError("No se obtuvieron los tres clusters")

    # Conservar las etiquetas del segundo parcial
    riesgo = (
        F.when(F.col("cluster") == orden[0]["cluster"], "Alto")
        .when(F.col("cluster") == orden[1]["cluster"], "Medio")
        .otherwise("Bajo")
    )

    resumen = resumen.withColumn("riesgo", riesgo)

    resumen = resumen.select(
        "cluster", "riesgo", "total_incendios",
        "lat_promedio", "lon_promedio",
        "brightness_promedio", "frp_promedio",
        "frp_maximo", "confianza_promedio",
        "proporcion_dia"
    )

    guardar_csv(
        resumen.orderBy(F.desc("frp_promedio")),
        "resumen_clusters_final.csv"
    )

    # Generar muestra geografica
    puntos = predicciones.withColumn("riesgo", riesgo)

    puntos = puntos.select(
        "latitude", "longitude", "brightness",
        "frp", "confidence", "daynight",
        "acq_date", "anio", "mes", "hora",
        "cluster", "riesgo"
    )

    muestra = puntos.orderBy(F.rand(42)).limit(50000)

    guardar_csv(
        muestra,
        "puntos_cluster_dashboard_sample.csv"
    )

    # Guardar la metrica del conjunto de prueba
    metricas = spark.createDataFrame(
        [(3, float(reporte["silhouette_prueba"]))],
        ["k", "silhouette_score"]
    )

    guardar_csv(
        metricas,
        "metricas_modelo_final.csv"
    )

    print("\n=== RESULTADOS GENERADOS ===")
    print("Registros agrupados:", predicciones.count())
    print("Version:", version)
    print("Carpeta:", SALIDA)

    resumen.show(truncate=False)

finally:
    spark.stop()