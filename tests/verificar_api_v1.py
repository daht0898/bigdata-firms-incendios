import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
claves = dict(l.split('=', 1) for l in (ROOT / '.env').read_text().splitlines()
    if '=' in l and not l.lstrip().startswith('#'))
base = 'http://localhost:8001'
def consultar(ruta, clave=None, esperado=200):
    req = Request(base + ruta, headers={'X-API-Key': clave} if clave else {})
    try:
        with urlopen(req, timeout=30) as r:
            estado, cuerpo = r.status, r.read()
    except HTTPError as e:
        estado, cuerpo = e.code, e.read()
    assert estado == esperado, f'{ruta}: {estado} != {esperado}'
    print(f'OK {ruta}: HTTP {estado}')
    return json.loads(cuerpo)
admin = claves['FIRMS_KEY_ADMIN']
a = claves['FIRMS_KEY_A']
activo = json.loads((ROOT / 'data/modelo_activo.json').read_text())
salud = consultar('/health')
assert salud['version'] == '1.0' and salud['base_datos']
assert salud['modelo_activo'] == activo['version_modelo']
consultar('/api/clusters', esperado=401)
consultar('/api/clusters', 'clave-invalida', 401)
consultar('/api/admin', a, 403)
consultar('/api/admin/finops', a, 403)
consultar('/api/billing?cliente=cliente_b', a, 403)
consultar('/api/usage?cliente=cliente_b', a, 403)
assert len(consultar('/api/clusters', admin)) == 3
assert len(consultar('/api/points?limit=10', admin)) == 10
assert consultar('/api/summary', admin)['total_incendios'] == 934712
assert len(consultar('/api/years', admin)) == 3
assert consultar('/api/admin', admin)['modelo_activo']['version_modelo'] == activo['version_modelo']
consultar('/api/admin/finops', admin)
cuenta = consultar('/api/billing', a)
assert cuenta['total_mxn'] == 7900 + max(0, cuenta['consultas_realizadas'] - 100)*10
print('OK: pruebas API v1.0 finalizadas')
