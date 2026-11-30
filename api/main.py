from pathlib import Path
from datetime import datetime
import sqlite3
import time
import os
import json
import hmac
import math

from fastapi import FastAPI, Request, Query, HTTPException
from fastapi.responses import JSONResponse
from api.finops import reporte_finops

# Ubicación de nuestra base de datos
RAIZ = Path(__file__).resolve().parents[1]
BD = RAIZ / "data" / "firms.sqlite3"

app = FastAPI(
    title="API Big Data - Incendios Forestales México",
    description="Consulta de resultados NASA FIRMS, PySpark y K-Means",
    version="1.0"
)


def consultar(sql, parametros=()):
    """Ejecuta una consulta y devuelve los registros."""
    with sqlite3.connect(BD) as conexion:
        conexion.row_factory = sqlite3.Row
        filas = conexion.execute(sql, parametros).fetchall()
        return [dict(fila) for fila in filas]


# Identidades asociadas a claves privadas del entorno
AMBIENTE = os.getenv("FIRMS_AMBIENTE", "local-v1.0")
CLAVES = {
    "cliente_demo": os.getenv("FIRMS_KEY_DEMO", ""),
    "cliente_a": os.getenv("FIRMS_KEY_A", ""),
    "cliente_b": os.getenv("FIRMS_KEY_B", ""),
    "administrador": os.getenv("FIRMS_KEY_ADMIN", "")
}


def identificar(clave):
    if not clave:
        return None
    for cliente, valor in CLAVES.items():
        if valor and hmac.compare_digest(clave.encode(), valor.encode()):
            return cliente
    return None


def cliente_autorizado(request, cliente):
    identidad = request.state.cliente
    destino = cliente or identidad
    if identidad != "administrador" and destino != identidad:
        raise HTTPException(403, "No puedes consultar otro cliente")
    return destino


def leer_json(ruta):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# Tabla para registrar el uso de la API
with sqlite3.connect(BD) as conexion:
    conexion.execute("""
        CREATE TABLE IF NOT EXISTS uso_api (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT,
            cliente TEXT,
            endpoint TEXT,
            tiempo_ms REAL,
            cpu_ms REAL,
            proyecto TEXT,
            ambiente TEXT,
            componente TEXT,
            estado_http INTEGER,
            facturable INTEGER
        )
    """)


# Registrar peticiones y tiempos de procesamiento
@app.middleware("http")
async def registrar_uso(request: Request, call_next):
    inicio = time.perf_counter()
    inicio_cpu = time.process_time()

    ruta = request.url.path
    cliente = None
    if ruta.startswith("/api/"):
        cliente = identificar(request.headers.get("X-API-Key", ""))
        request.state.cliente = cliente
        if not cliente:
            respuesta = JSONResponse({"detail": "Clave API requerida o invalida"}, status_code=401)
        elif (ruta == "/api/admin" or ruta.startswith("/api/admin/")) and cliente != "administrador":
            respuesta = JSONResponse({"detail": "Acceso administrativo requerido"}, status_code=403)
        else:
            respuesta = await call_next(request)
    else:
        respuesta = await call_next(request)

    tiempo_ms = (time.perf_counter() - inicio) * 1000
    cpu_ms = (time.process_time() - inicio_cpu) * 1000

    if ruta.startswith("/api/"):
        cliente = cliente or "no_autenticado"

        rutas_facturables = {
            "/api/summary",
            "/api/years",
            "/api/clusters",
            "/api/points"
        }

        facturable = int(
            cliente != "administrador"
            and ruta in rutas_facturables
            and 200 <= respuesta.status_code < 300
        )

        with sqlite3.connect(BD) as conexion:
            conexion.execute("""
                INSERT INTO uso_api (
                    fecha, cliente, endpoint, tiempo_ms,
                    cpu_ms, proyecto, ambiente, componente,
                    estado_http, facturable
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                datetime.now().astimezone().isoformat(),
                cliente,
                ruta,
                round(tiempo_ms, 3),
                round(cpu_ms, 3),
                "BigData-FIRMS",
                AMBIENTE,
                "FastAPI",
                respuesta.status_code,
                facturable
            ))

    respuesta.headers["X-Tiempo-API-ms"] = str(round(tiempo_ms, 3))
    return respuesta


@app.get("/health")
def health():
    return {
        "estado": "funcionando",
        "base_datos": BD.exists(),
        "version": "1.0",
        "modelo_activo": leer_json(RAIZ / "data/modelo_activo.json").get("version_modelo")
    }


@app.get("/api/summary")
def obtener_resumen():
    datos = consultar("SELECT * FROM resumen LIMIT 1")

    if not datos:
        raise HTTPException(404, "No se encontró el resumen")

    return datos[0]


@app.get("/api/years")
def obtener_anios():
    return consultar("SELECT * FROM anios")


@app.get("/api/clusters")
def obtener_clusters():
    return consultar("SELECT * FROM clusters")


@app.get("/api/points")
def obtener_puntos(
    limit: int = Query(default=1000, ge=1, le=50000)
):
    return consultar(
        "SELECT * FROM puntos LIMIT ?",
        (limit,)
    )


@app.get("/api/usage")
def consultar_uso(request: Request, cliente: str = None):
    cliente = cliente_autorizado(request, cliente)
    return consultar("""
        SELECT *
        FROM uso_api
        WHERE cliente = ? AND ambiente = ?
        ORDER BY id DESC
        LIMIT 20
    """, (cliente, AMBIENTE))


@app.get("/api/billing")
def generar_estado_cuenta(
    request: Request,
    cliente: str = None,
    mes: str = None
):
    cliente = cliente_autorizado(request, cliente)
    if mes is None:
        mes = datetime.now().astimezone().strftime("%Y-%m")

    resultados = consultar("""
        SELECT COUNT(*) AS consultas
        FROM uso_api
        WHERE cliente = ?
          AND substr(fecha, 1, 7) = ?
          AND facturable = 1
          AND ambiente = ?
    """, (cliente, mes, AMBIENTE))

    total = resultados[0]["consultas"]

    tarifa_base = 7900
    incluidas = 100
    precio_extra = 10

    extras = max(0, total - incluidas)
    importe = tarifa_base + extras * precio_extra

    return {
        "cliente": cliente,
        "mes": mes,
        "consultas_realizadas": total,
        "consultas_incluidas": incluidas,
        "consultas_adicionales": extras,
        "tarifa_base_mxn": tarifa_base,
        "precio_consulta_extra_mxn": precio_extra,
        "total_mxn": importe,
        "tipo": "Estado de cuenta de prueba (sin cobro real)"
    }


@app.get("/api/admin")
def administracion():
    filas = consultar("""
        SELECT tiempo_ms, estado_http, facturable
        FROM uso_api WHERE ambiente = ?
    """, (AMBIENTE,))
    tiempos = sorted(float(f["tiempo_ms"]) for f in filas if f["tiempo_ms"] is not None)

    def percentil(p):
        return round(tiempos[max(0, math.ceil(p * len(tiempos)) - 1)], 3) if tiempos else None

    total = len(filas)
    errores = sum(f["estado_http"] >= 400 for f in filas)
    activos = leer_json(RAIZ / "data/modelo_activo.json")
    deriva = leer_json(RAIZ / "report/evidencias/deriva.json")
    coincide = bool(activos) and deriva.get("version_modelo") == activos.get("version_modelo")
    alertas = []
    if not activos:
        alertas.append("No hay registro de modelo activo")
    if not coincide:
        alertas.append("Monitoreo pendiente para el modelo activo")
    elif deriva.get("deriva_detectada"):
        alertas.append("Deriva detectada")
    if errores:
        alertas.append(f"{errores} respuestas HTTP de error registradas")
    return {
        "estado": "funcionando", "ambiente": AMBIENTE,
        "peticiones": total, "consultas_facturables": sum(f["facturable"] for f in filas),
        "errores_http": errores, "tasa_error_pct": round(100 * errores / total, 2) if total else 0,
        "p50_ms": percentil(0.50), "p95_ms": percentil(0.95), "p99_ms": percentil(0.99),
        "modelo_activo": activos, "deriva": deriva if coincide else {}, "alertas": alertas
    }


@app.get("/api/admin/finops")
def finops():
    return reporte_finops(BD, AMBIENTE, RAIZ / "data/finops_config.json", RAIZ / "data/costos_reales.csv")
