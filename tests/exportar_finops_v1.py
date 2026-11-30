"""Exporta FinOps desde API autenticada, sin guardar credenciales."""
from pathlib import Path
import json
import urllib.request

root=Path(__file__).resolve().parents[1]
claves=dict(line.split('=',1) for line in (root/'.env').read_text().splitlines() if '=' in line and not line.lstrip().startswith('#'))
req=urllib.request.Request('http://localhost:8001/api/admin/finops',headers={'X-API-Key':claves['FIRMS_KEY_ADMIN']})
with urllib.request.urlopen(req,timeout=30) as response:
    datos=json.load(response)
p=root/'report/evidencias/finops_v1.json'
p.write_text(json.dumps(datos,indent=2,ensure_ascii=False),encoding='utf-8')
print('Peticiones:',datos['peticiones_mes'])
print('Consultas facturables:',datos['consultas_facturables_mes'])
print('Costo API estimado (MXN):',datos['api_mes_estimado_mxn'])
print('Costo unitario estimado (MXN):',datos['costo_unitario_facturable_mxn'])
print('Gasto real registrado:',datos['gasto_real_registrado_mes_mxn'])
print('Reporte:',p)
