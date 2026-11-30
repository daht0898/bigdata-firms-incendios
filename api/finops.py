"""FinOps: estimaciones por solicitud y registro separado de gastos documentados."""
import csv
import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime


def reporte_finops(bd, ambiente, config_path, ledger_path):
    cfg = json.loads(config_path.read_text())
    hoy = datetime.now().astimezone().date().isoformat()
    mes = hoy[:7]
    with sqlite3.connect(bd, timeout=15) as db:
        filas = db.execute("""SELECT fecha, proyecto, ambiente, componente, endpoint,
            tiempo_ms, estado_http, facturable FROM uso_api
            WHERE ambiente=? AND substr(fecha,1,7)=?""", (ambiente, mes)).fetchall()
    diario = defaultdict(lambda: {"peticiones":0,"facturables":0,"estimado_mxn":0.0})
    exitosas_clusters = []
    costo_total = 0.0
    facturables = 0
    for fecha, proy, amb, comp, endpoint, ms, estado, facturable in filas:
        seg = max(1, math.ceil(max(0, ms or 0)/100))*0.1
        costo = (seg*(cfg["vcpu"]*cfg["cpu_usd_seg"] + cfg["ram_gib"]*cfg["ram_usd_gib_seg"]) + cfg["solicitud_usd"])*cfg["mxn_por_usd"]
        k = (fecha[:10], proy, amb, comp)
        diario[k]["peticiones"] += 1
        diario[k]["facturables"] += int(facturable or 0)
        diario[k]["estimado_mxn"] += costo
        facturables += int(facturable or 0)
        costo_total += costo
        if endpoint == "/api/clusters" and estado == 200:
            exitosas_clusters.append((ms,costo))
    diario_rows = [dict(fecha=k[0],proyecto=k[1],ambiente=k[2],componente=k[3],**v) for k,v in sorted(diario.items())]
    componentes = []
    real = defaultdict(list)
    if ledger_path.is_file():
        with ledger_path.open(newline="",encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["ambiente"] == ambiente and row["fecha"].startswith(mes) and row["evidencia"].strip():
                    monto = float(row["costo_mxn"])
                    if not math.isfinite(monto) or monto < 0:
                        raise ValueError("Costo registrado invalido")
                    real[row["componente"]].append((row["fecha"],monto,row["evidencia"]))
    conocidos = []
    for comp in sorted({"FastAPI","Streamlit","SQLite/almacenamiento","PySpark/entrenamiento","red"} | set(real)):
        estimado = sum(r["estimado_mxn"] for r in diario_rows if r["componente"]==comp) if comp=="FastAPI" else None
        gasto = sum(x[1] for x in real[comp]) if real[comp] else None
        if gasto is not None:
            conocidos.append(gasto)
        componentes.append({"proyecto":"BigData-FIRMS","ambiente":ambiente,"componente":comp,
            "estimado_hoy_mxn":sum(r["estimado_mxn"] for r in diario_rows if r["componente"]==comp and r["fecha"]==hoy) if comp=="FastAPI" else None,
            "estimado_mes_mxn":estimado,"real_hoy_mxn":sum(x[1] for x in real[comp] if x[0]==hoy) if any(x[0]==hoy for x in real[comp]) else None,
            "real_mes_registrado_mxn":gasto,"cobertura_real":"Parcial/documentada" if real[comp] else "Sin medicion"})
    gasto_real = sum(conocidos) if conocidos else None
    unitario = costo_total/facturables if facturables else None
    comparable = sum(x[1] for x in exitosas_clusters)/len(exitosas_clusters) if exitosas_clusters else None
    umbral = cfg["presupuesto_mxn"]*cfg["umbral_presupuesto"]
    return {"fecha_generacion":datetime.now().astimezone().isoformat(),"mes":mes,"ambiente":ambiente,"supuestos":cfg,
        "peticiones_mes":len(filas),"consultas_facturables_mes":facturables,
        "api_hoy_estimado_mxn":sum(r["estimado_mxn"] for r in diario_rows if r["fecha"]==hoy),"api_mes_estimado_mxn":costo_total,
        "costo_unitario_facturable_mxn":unitario,"comparacion_clusters":{"peticiones_exitosas":len(exitosas_clusters),"latencia_interna_promedio_ms":sum(x[0] for x in exitosas_clusters)/len(exitosas_clusters) if exitosas_clusters else None,"costo_estimado_v1_mxn":comparable,"costo_estimado_v02_mxn":cfg["costo_unitario_v02_mxn"],"variacion_pct":100*(comparable/cfg["costo_unitario_v02_mxn"]-1) if comparable is not None else None},
        "presupuesto_mxn":cfg["presupuesto_mxn"],"umbral_alerta_mxn":umbral,"gasto_real_registrado_mes_mxn":gasto_real,
        "alerta_presupuesto":costo_total>=umbral or (gasto_real is not None and gasto_real>=umbral),
        "componentes":componentes,"costos_diarios_api":diario_rows,"gastos_reales_diarios":[dict(componente=k,fecha=x[0],costo_mxn=x[1],evidencia=x[2]) for k,v in real.items() for x in v],
        "limitacion":"Costos Cloud Run de referencia sobre latencia interna medida; no representan factura, ni costo integral. El modelo por peticion no refleja facturacion por instancia ni concurrencia. Los gastos reales sin evidencia se reportan como no disponibles. La alerta solo cubre importes conocidos; no acredita cumplimiento del presupuesto total."}
