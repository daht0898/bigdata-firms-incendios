"""Carga controlada para la API propia FIRMS. Ejecutar desde la raiz del proyecto."""
import argparse
import csv
import json
import math
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def percentil(valores, p):
    if not valores:
        return None
    orden = sorted(valores)
    return round(orden[max(0, math.ceil(p * len(orden)) - 1)], 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://localhost:8001')
    parser.add_argument('--max-peticiones', type=int, default=2400)
    parser.add_argument('--niveles', type=int, nargs=3, default=[5, 20, 50])
    parser.add_argument('--min-peticiones', type=int, default=1000)
    parser.add_argument('--timeout', type=float, default=30)
    args = parser.parse_args()
    if not (0 < args.niveles[0] < args.niveles[1] < args.niveles[2]):
        parser.error('Los tres niveles deben ser positivos y crecientes')
    if args.min_peticiones < 1 or args.max_peticiones < args.min_peticiones or args.timeout <= 0:
        parser.error('Volumen o timeout invalido')
    raiz = Path(__file__).resolve().parents[1]
    if not (raiz / '.env').is_file():
        raiz = Path.cwd()
    env = dict(linea.split('=', 1) for linea in (raiz / '.env').read_text().splitlines()
               if '=' in linea and not linea.lstrip().startswith('#'))
    clave = os.environ.get('FIRMS_KEY_ADMIN') or env.get('FIRMS_KEY_ADMIN')
    if not clave:
        raise SystemExit('Falta FIRMS_KEY_ADMIN')
    base = args.url.rstrip('/')
    if not (base.startswith('https://') or base.startswith('http://localhost:') or base.startswith('http://127.0.0.1:')):
        parser.error('Usa HTTPS para entornos remotos; no enviar claves por HTTP remoto')
    cabeceras = {'X-API-Key': clave}
    ruta = '/api/clusters'
    # Administrador: consultas no facturables en la implementacion v1.0.
    def obtener(path):
        with urlopen(Request(base + path, headers=cabeceras), timeout=args.timeout) as r:
            return json.load(r)
    salud = obtener('/health')
    info = obtener('/api/admin')
    if not isinstance(obtener(ruta), list):
        raise SystemExit('Respuesta inicial inesperada')
    print('Ambiente:', info.get('ambiente'), '| Modelo:', salud.get('modelo_activo'), flush=True)
    def peticion(i):
        inicio = time.perf_counter()
        codigo = 0
        interno = None
        error = ''
        try:
            with urlopen(Request(base + ruta, headers=cabeceras), timeout=args.timeout) as r:
                codigo = r.status
                cuerpo = r.read()
                header = r.headers.get('X-Tiempo-API-ms')
                if header:
                    try:
                        interno = float(header)
                    except ValueError:
                        pass
                if not isinstance(json.loads(cuerpo), list):
                    error = 'respuesta inesperada'
        except HTTPError as e:
            codigo = e.code
            e.close()
        except (URLError, OSError, ValueError) as e:
            error = type(e).__name__
        return {'peticion': i, 'http': codigo, 'latencia_cliente_ms': round((time.perf_counter()-inicio)*1000, 3),
                'latencia_api_ms': interno, 'error': error,
                'exitosa': codigo == 200 and not error}
    salida = raiz / 'report/evidencias'
    salida.mkdir(parents=True, exist_ok=True)
    marca = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
    csv_path = salida / f'estres_v1_{marca}.csv'
    json_path = salida / f'estres_v1_{marca}.json'
    resultados = []
    with csv_path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['concurrencia','peticion','http','latencia_cliente_ms','latencia_api_ms','error','exitosa'])
        writer.writeheader()
        for nivel, cantidad in zip(args.niveles, [args.min_peticiones,args.min_peticiones,args.max_peticiones]):
            print(f'\n=== {nivel} concurrentes / {cantidad} peticiones ===', flush=True)
            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=nivel) as pool:
                filas = list(pool.map(peticion, range(1, cantidad+1)))
            duracion = time.perf_counter()-t0
            writer.writerows({'concurrencia': nivel, **fila} for fila in filas)
            f.flush()
            ok = [fila for fila in filas if fila['exitosa']]
            tiempos = [fila['latencia_cliente_ms'] for fila in ok]
            internos = [fila['latencia_api_ms'] for fila in ok if fila['latencia_api_ms'] is not None]
            r = {'concurrencia': nivel,'peticiones': cantidad,'exitosas':len(ok), 'errores':cantidad-len(ok),
                 'tasa_error_pct':round(100*(cantidad-len(ok))/cantidad,4), 'duracion_s':round(duracion,3),
                 'peticiones_s':round(cantidad/duracion,3), 'exitosas_s':round(len(ok)/duracion,3),
                 'p50_ms':percentil(tiempos,.5), 'p95_ms':percentil(tiempos,.95), 'p99_ms':percentil(tiempos,.99),
                 'p50_api_ms':percentil(internos,.5),'p95_api_ms':percentil(internos,.95),'p99_api_ms':percentil(internos,.99),
                 'codigos_http':dict(Counter(str(fila['http']) for fila in filas))}
            r['cumple_exito_98_pct'] = len(ok)/cantidad >= .98
            resultados.append(r)
            print(json.dumps(r, indent=2, ensure_ascii=False), flush=True)
    saturacion = None
    for i, actual in enumerate(resultados):
        previo = resultados[i-1] if i else None
        if not actual['cumple_exito_98_pct']:
            saturacion = {'concurrencia':actual['concurrencia'], 'criterio':'exito inferior a 98% (criterio de prueba)'}
            break
        if previo and previo['exitosas_s'] > 0 and previo['p95_ms'] and actual['p95_ms'] is not None and actual['exitosas_s'] <= previo['exitosas_s']*1.05 and actual['p95_ms'] >= previo['p95_ms']*1.5:
            saturacion = {'concurrencia':actual['concurrencia'], 'criterio':'rendimiento exitoso aumenta <=5% y p95 aumenta >=50% frente al nivel previo (heuristica)'}
            break
    reporte = {'fecha_utc':datetime.now(timezone.utc).isoformat(), 'url':base, 'endpoint':ruta,'ambiente':info.get('ambiente'),
               'modelo_activo':salud.get('modelo_activo'),'version_api':salud.get('version'),'identidad':'administrador (no facturable)',
               'total_peticiones':sum(r['peticiones'] for r in resultados),'niveles':resultados,'saturacion_observada':saturacion,
               'nota':'Percentiles de solicitudes exitosas; 98% es referencia de exito HTTP, no disponibilidad mensual. Saturacion es indicio dentro de niveles ensayados; no prueba capacidad maxima. Comparar latencia cliente con v0.2; no existia meta numerica de latencia.',
               'csv':csv_path.name}
    json_path.write_text(json.dumps(reporte,indent=2,ensure_ascii=False),encoding='utf-8')
    print('\nSaturacion:', saturacion or 'No observada con criterios definidos', '\nCSV:', csv_path, '\nJSON:', json_path)


if __name__ == '__main__':
    main()
