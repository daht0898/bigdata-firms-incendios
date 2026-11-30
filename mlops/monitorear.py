import json
from pathlib import Path
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.ml import PipelineModel

RAIZ = Path(__file__).resolve().parents[1]

DATOS = RAIZ / "data/processed/firms_mexico_limpio.parquet"
REPORTES = RAIZ / "report/evidencias/mlops"

UMBRAL = 0.5

# Recuperar el ultimo entrenamiento
archivos = sorted(REPORTES.glob("*.json"))

if not archivos:
    raise RuntimeError("No existen modelos evaluados")

reporte = json.loads(archivos[-1].read_text())

if not reporte["aceptado"]:
    raise RuntimeError("El ultimo modelo no fue aceptado")

columnas = reporte["configuracion"]["columnas"]

spark = (
    SparkSession.builder
    .appName("Monitoreo de deriva")
    .master("local[2]")
    .config("spark.driver.memory", "2g")
    .config("spark.hadoop.fs.defaultFS", "file:///")
    .getOrCreate()
)

spark.sparkContext.setLogLevel("ERROR")

try:

    # Cargar el modelo aceptado
    modelo = PipelineModel.load(
        str(RAIZ / reporte["ruta_modelo"])
    )

    escalador = modelo.stages[1]

    medias_ref = escalador.mean.toArray()
    desviaciones_ref = escalador.std.toArray()

    # Cargar datos historicos
    datos = spark.read.parquet(DATOS.as_uri())
    
    # Utilizar el ultimo mes disponible
    datos = datos.withColumn(
        "periodo",
        F.date_format("acq_date", "yyyy-MM")
    )

    periodo = datos.agg(
        F.max("periodo")
    ).first()[0]

    recientes = datos.filter(
        F.col("periodo") == periodo
    ).select(columnas).dropna()

    total = recientes.count()

    if total == 0:
        raise RuntimeError("No hay datos para monitorear")

    medias_actuales = recientes.agg(
        *[F.avg(c).alias(c) for c in columnas]
    ).first()

    resultados = []

    print("\n=== MONITOREO DE DERIVA ===")
    print("Periodo:", periodo)
    print("Registros analizados:", total)

    for i, columna in enumerate(columnas):

        referencia = float(medias_ref[i])
        actual = float(medias_actuales[columna])
        desviacion = float(desviaciones_ref[i])

        if desviacion > 0:
            diferencia = abs(actual - referencia) / desviacion
            alerta = diferencia >= UMBRAL
        else:
            diferencia = None
            alerta = actual != referencia

        resultados.append({
            "variable": columna,
            "media_entrenamiento": referencia,
            "media_actual": actual,
            "diferencia_normalizada": diferencia,
            "deriva": alerta
        })

        estado = "ALERTA" if alerta else "ESTABLE"

        print(columna, ":", estado)

    deriva = any(r["deriva"] for r in resultados)

    salida = {
        "fecha": datetime.now(timezone.utc).isoformat(),
        "version_modelo": reporte["version_modelo"],
        "periodo_evaluado": periodo,
        "tipo": "Evaluacion retrospectiva",
        "registros": total,
        "umbral": UMBRAL,
        "deriva_detectada": deriva,
        "variables": resultados,
        "recomendacion": (
            "Revisar datos y evaluar reentrenamiento"
            if deriva else
            "Mantener modelo bajo monitoreo"
        )
    }

    destino = RAIZ / "report/evidencias/deriva.json"

    destino.write_text(
        json.dumps(salida, indent=4),
        encoding="utf-8"
    )

    print("\nDeriva detectada:", deriva)
    print("Reporte guardado:", destino)

finally:

    spark.stop()