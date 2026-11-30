import json
import hashlib
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone

RAIZ = Path(__file__).resolve().parents[1]
REPORTES = RAIZ / "report/evidencias/mlops"
OUTPUT = RAIZ / "data/output"
BD = RAIZ / "data/firms.sqlite3"
DATOS = RAIZ / "data/processed/firms_mexico_limpio.parquet"

ARCHIVOS = [
    "resumen_clusters_final.csv",
    "puntos_cluster_dashboard_sample.csv",
    "metricas_modelo_final.csv"
]


def ejecutar(*comando):
    subprocess.run(comando, cwd=RAIZ, check=True)


# Recuperar el ultimo entrenamiento
reportes = sorted(REPORTES.glob("*.json"))

if not reportes:
    sys.exit("No hay modelos evaluados")

reporte = json.loads(reportes[-1].read_text())

# Bloquear la publicacion de modelos rechazados
if not reporte["aceptado"]:
    sys.exit("DESPLIEGUE BLOQUEADO: modelo rechazado")

version = reporte["version_modelo"]
release = RAIZ / "data/releases" / version

if not (RAIZ / reporte["ruta_modelo"]).is_dir():
    sys.exit("No existe el modelo guardado")

# Verificar la version del dataset
sha = hashlib.sha256()

for archivo in sorted(DATOS.rglob("*.parquet")):
    sha.update(str(archivo.relative_to(DATOS)).encode())

    with open(archivo, "rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(bloque)

if sha.hexdigest() != reporte["hash_dataset"]:
    sys.exit("El dataset no coincide con el entrenamiento")

# Generar resultados cuando se solicite
if "--generar" in sys.argv:
    ejecutar(
        sys.executable,
        str(RAIZ / "mlops/generar_resultados.py")
    )

# Verificar los archivos antes de publicar
for nombre in ARCHIVOS:
    if not (release / nombre).is_file():
        sys.exit(f"Falta el archivo: {nombre}")

print("Modelo autorizado:", version)

# Detener temporalmente los servicios
ejecutar("docker", "compose", "stop")

# Respaldar los resultados anteriores
fecha = datetime.now(timezone.utc).strftime(
    "%Y%m%d_%H%M%S_%f"
)

backup = RAIZ / "data/backups" / fecha
backup.mkdir(parents=True)

for nombre in ARCHIVOS:
    shutil.copy2(OUTPUT / nombre, backup / nombre)

# Respaldar SQLite y conservar el historial
with sqlite3.connect(BD) as origen:
    with sqlite3.connect(backup / "firms.sqlite3") as destino:
        origen.backup(destino)

try:

    # Activar los resultados del modelo aceptado
    for nombre in ARCHIVOS:
        shutil.copy2(release / nombre, OUTPUT / nombre)

    # Actualizar SQLite con el importador existente
    ejecutar(
        "docker", "compose", "run",
        "--rm", "--no-deps", "api",
        "python", "-m", "api.importar_datos"
    )

    # Reiniciar y comprobar los servicios
    ejecutar("docker", "compose", "up", "-d", "--wait")

except Exception:

    print("Error durante la publicacion. Restaurando respaldo.")

    ejecutar("docker", "compose", "stop")

    for nombre in ARCHIVOS:
        shutil.copy2(backup / nombre, OUTPUT / nombre)

    with sqlite3.connect(backup / "firms.sqlite3") as origen:
        with sqlite3.connect(BD) as destino:
            origen.backup(destino)

    ejecutar("docker", "compose", "up", "-d")
    raise

# Registrar la version activa
registro = {
    "version_modelo": version,
    "fecha_publicacion": datetime.now(timezone.utc).isoformat(),
    "silhouette_prueba": reporte["silhouette_prueba"],
    "hash_dataset": reporte["hash_dataset"],
    "estado": "desplegado"
}

(RAIZ / "data/modelo_activo.json").write_text(
    json.dumps(registro, indent=4),
    encoding="utf-8"
)

print("\n=== PUBLICACION COMPLETADA ===")
print("Modelo activo:", version)
print("Silhouette:", reporte["silhouette_prueba"])
print("Respaldo:", backup)