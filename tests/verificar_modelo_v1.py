import csv
import json
from pathlib import Path
from pyspark.sql import SparkSession
from pyspark.ml import PipelineModel

ROOT = Path(__file__).resolve().parents[1]
activo = json.loads((ROOT / 'data/modelo_activo.json').read_text())
version = activo['version_modelo']
reporte = json.loads((ROOT / 'report/evidencias/mlops' / (version + '.json')).read_text())
assert reporte['aceptado'], 'Modelo activo no aceptado'
assert reporte['silhouette_validacion'] >= reporte['configuracion']['umbral_silhouette']
assert activo['hash_dataset'] == reporte['hash_dataset']
assert abs(activo['silhouette_prueba'] - reporte['silhouette_prueba']) < 1e-9
ruta = ROOT / reporte['ruta_modelo']
assert ruta.is_dir(), 'Falta el modelo versionado'
with (ROOT / 'data/output/metricas_modelo_final.csv').open() as f:
    metrica = next(csv.DictReader(f))
assert int(metrica['k']) == 3
assert abs(float(metrica['silhouette_score']) - reporte['silhouette_prueba']) < 1e-9
with (ROOT / 'data/output/puntos_cluster_dashboard_sample.csv').open() as f:
    filas = list(csv.DictReader(f))[:50]
assert len(filas) == 50
confianza = {'l': 1, 'n': 2, 'h': 3}
filas_modelo = [(float(r['latitude']), float(r['longitude']), float(r['brightness']),
    float(r['frp']), confianza.get(r['confidence'], 0), {'D': 1, 'N': 0}[r['daynight']],
    int(r['cluster']), i) for i, r in enumerate(filas)]
spark = (SparkSession.builder.appName('Prueba modelo MVP').master('local[2]')
    .config('spark.hadoop.fs.defaultFS', 'file:///').getOrCreate())
spark.sparkContext.setLogLevel('ERROR')
try:
    modelo = PipelineModel.load(ruta.as_uri())
    datos = spark.createDataFrame(filas_modelo, ['latitude', 'longitude', 'brightness',
        'frp', 'confidence_num', 'daynight_num', 'esperado', 'id'])
    pred = modelo.transform(datos).select('cluster', 'esperado').collect()
    assert len(pred) == 50 and all(r.cluster == r.esperado for r in pred), 'Predicciones distintas al CSV publicado'
    print('OK: modelo activo, compuerta, metrica y 50 predicciones verificadas')
finally:
    spark.stop()
