"""Pruebas HTTP locales de seguridad y conciliacion. No genera cobros reales."""
import json
import os
import sqlite3
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path.cwd()
BASE = os.getenv('FIRMS_TEST_URL', 'http://localhost:8001').rstrip('/')
keys = dict(line.split('=', 1) for line in (ROOT / '.env').read_text().splitlines()
            if '=' in line and not line.lstrip().startswith('#'))

def consultar(ruta, clave=None, esperado=200, extra=None):
    headers = {} if clave is None else {'X-API-Key': clave}
    headers.update(extra or {})
    try:
        with urlopen(Request(BASE + ruta, headers=headers), timeout=30) as r:
            estado, body = r.status, r.read()
    except HTTPError as e:
        estado, body = e.code, e.read()
    if estado != esperado:
        raise RuntimeError(f'{ruta}: HTTP {estado}, esperado {esperado}')
    return json.loads(body)

admin, a, b = (keys[k] for k in ('FIRMS_KEY_ADMIN','FIRMS_KEY_A','FIRMS_KEY_B'))
ambiente = consultar('/api/admin', admin)['ambiente']
pruebas = []
for nombre, ruta, clave, esperado, extra in [
    ('Sin autenticacion', '/api/clusters', None, 401, {}),
    ('Clave incorrecta', '/api/clusters', 'clave-invalida-de-prueba', 401, {}),
    ('Cliente sin permiso administrativo', '/api/admin', a, 403, {}),
    ('Cliente sin permiso FinOps', '/api/admin/finops', a, 403, {}),
    ('Consulta de cuenta ajena', '/api/billing?cliente=cliente_b', a, 403, {}),
    ('Consulta de uso ajeno', '/api/usage?cliente=cliente_b', a, 403, {}),
]:
    consultar(ruta, clave, esperado, extra)
    pruebas.append({'prueba': nombre, 'http': esperado, 'correcta': True})
    print(f'OK {nombre}: HTTP {esperado}')

cuentas = []
for cliente, clave, meta in [('cliente_a', a, 110), ('cliente_b', b, 150)]:
    anterior = consultar('/api/billing', clave)
    pendientes = max(0, meta - anterior['consultas_realizadas'])
    print(f'{cliente}: {pendientes} peticiones nuevas')
    for _ in range(pendientes):
        consultar('/api/clusters', clave)
    cuenta = consultar('/api/billing', clave)
    with sqlite3.connect(ROOT / 'data/firms.sqlite3') as db:
        n = db.execute('''SELECT COUNT(*) FROM uso_api WHERE cliente=? AND ambiente=?
            AND substr(fecha,1,7)=? AND facturable=1''',
            (cliente, ambiente, cuenta['mes'])).fetchone()[0]
    cuenta['consultas_registradas_bd'] = n
    cuenta['consultas_nuevas'] = pendientes
    cuenta['conciliacion_correcta'] = n == cuenta['consultas_realizadas']
    cuenta['incremento_correcto'] = (cuenta['mes'] == anterior['mes'] and
        cuenta['consultas_realizadas'] - anterior['consultas_realizadas'] == pendientes)
    cuenta['importe_correcto'] = cuenta['total_mxn'] == 7900 + max(0, n-100)*10
    cuentas.append(cuenta)
    print(json.dumps(cuenta, indent=2, ensure_ascii=False))

salida = ROOT / 'report/evidencias'
salida.mkdir(parents=True, exist_ok=True)
(salida / 'seguridad_v1.json').write_text(json.dumps(pruebas, indent=2), encoding='utf-8')
(salida / 'facturacion_v1.json').write_text(json.dumps(cuentas, indent=2), encoding='utf-8')
if not all(c['conciliacion_correcta'] and c['incremento_correcto'] and c['importe_correcto'] for c in cuentas):
    raise SystemExit('Revisar conciliacion; evidencias guardadas.')
print('OK: seguridad y conciliacion verificadas; evidencias guardadas.')
