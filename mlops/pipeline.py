import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.ml import Pipeline
from pyspark.ml.feature import VectorAssembler, StandardScaler
from pyspark.ml.clustering import KMeans
from pyspark.ml.evaluation import ClusteringEvaluator

# Rutas del proyecto
RAIZ = Path(__file__).resolve().parents[1]

DATOS = RAIZ / "data/processed/firms_mexico_limpio.parquet"
MODELOS = RAIZ / "models"
REPORTES = RAIZ / "report/evidencias/mlops"

config = json.loads(
    (RAIZ / "mlops/config.json").read_text()
)

MODELOS.mkdir(exist_ok=True)
REPORTES.mkdir(parents=True, exist_ok=True)

version = datetime.now(timezone.utc).strftime(
    "%Y%m%d_%H%M%S_%f"
)


# Identificar la version del dataset
def hash_dataset(ruta):
    sha = hashlib.sha256()

    for archivo in sorted(ruta.rglob("*.parquet")):
        sha.update(str(archivo.relative_to(ruta)).encode())

        with open(archivo, "rb") as f:
            for bloque in iter(lambda: f.read(1024 * 1024), b""):
                sha.update(bloque)

    return sha.hexdigest()


# Configuracion de Spark
spark = (
    SparkSession.builder
    .appName("MLOps Incendios MVP")
    .master("local[2]")
    .config("spark.driver.memory", "2g")
    .config("spark.hadoop.fs.defaultFS", "file:///")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("ERROR")


# Construccion del modelo
def crear_pipeline(k):

    assembler = VectorAssembler(
        inputCols=config["columnas"],
        outputCol="features"
    )

    scaler = StandardScaler(
        inputCol="features",
        outputCol="scaled_features",
        withStd=True,
        withMean=True
    )

    kmeans = KMeans(
        featuresCol="scaled_features",
        predictionCol="cluster",
        k=k,
        seed=config["seed"]
    )

    return Pipeline(stages=[assembler, scaler, kmeans])


try:

    print("\n=== PIPELINE MLOPS V1.0 ===")

    print("\n1. Cargando dataset")

    datos = spark.read.parquet(DATOS.as_uri())

    total = datos.count()

    print("Registros totales:", total)

    huella = hash_dataset(DATOS)

    # Seleccionar una muestra reproducible
    muestra = (
        datos.select(config["columnas"])
        .dropna()
        .sample(False, config["muestra"], config["seed"])
        .cache()
    )

    print("\n2. Separando los datos")

    train, validacion, test = muestra.randomSplit(
        [0.70, 0.15, 0.15],
        seed=config["seed"]
    )

    train.cache()
    validacion.cache()
    test.cache()

    n_train = train.count()
    n_val = validacion.count()
    n_test = test.count()

    print("Entrenamiento:", n_train)
    print("Validacion:", n_val)
    print("Prueba:", n_test)

    if min(n_train, n_val, n_test) < config["k"]:
        raise RuntimeError("Datos insuficientes")

    print("\n3. Entrenando modelo")

    modelo = crear_pipeline(config["k"]).fit(train)

    evaluador = ClusteringEvaluator(
        featuresCol="scaled_features",
        predictionCol="cluster",
        metricName="silhouette",
        distanceMeasure="squaredEuclidean"
    )

    print("\n4. Evaluando modelo en validacion")

    silhouette_val = evaluador.evaluate(
        modelo.transform(validacion)
    )

    print("Silhouette validacion:", silhouette_val)

    print("\n5. Compuerta de aceptacion")

    aceptado = bool(
        silhouette_val >= config["umbral_silhouette"]
    )

    reporte = {
        "version_modelo": version,
        "version_spark": spark.version,
        "hash_dataset": huella,
        "registros_totales": total,
        "entrenamiento": n_train,
        "validacion": n_val,
        "prueba": n_test,
        "configuracion": config,
        "silhouette_validacion": silhouette_val,
        "aceptado": aceptado
    }

    if aceptado:

        print("MODELO ACEPTADO")

        print("\n6. Evaluacion final y linea base")

        modelo_base = crear_pipeline(
            config["k_base"]
        ).fit(train)

        silhouette_base = evaluador.evaluate(
            modelo_base.transform(test)
        )

        silhouette_test = evaluador.evaluate(
            modelo.transform(test)
        )

        print("Silhouette K=2:", silhouette_base)
        print("Silhouette K=3:", silhouette_test)

        reporte["silhouette_base"] = silhouette_base
        reporte["silhouette_prueba"] = silhouette_test

        print("\n7. Guardando modelo versionado")

        ruta_modelo = MODELOS / version

        modelo.write().save(str(ruta_modelo))

        reporte["ruta_modelo"] = str(
            ruta_modelo.relative_to(RAIZ)
        )

        print("Modelo guardado en:", ruta_modelo)

    else:

        print("MODELO RECHAZADO")
        print("No se autoriza su despliegue")

    # Guardar evidencia de la ejecucion
    ruta_reporte = REPORTES / f"{version}.json"

    ruta_reporte.write_text(
        json.dumps(reporte, indent=4),
        encoding="utf-8"
    )

    print("\nReporte guardado en:", ruta_reporte)
    print("\n=== PIPELINE FINALIZADO ===")

finally:

    spark.stop()