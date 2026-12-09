"""Мост между страницей и алгоритмами: принимает JSON с параметрами, возвращает JSON с результатом.
Алгоритмы (пакет vrp) — те же файлы, что в проекте на Python, без изменений."""
import json, time
from vrp import (Point, Problem, straight_line_matrix, solve, evaluate_solution,
                 check_solution, hhmm, METHODS)


def _problem(cfg):
    d = cfg['depot']
    pts = [Point(d['name'], d['lat'], d['lon'], 0, cfg['depart'], 21 * 60, 0)]
    for p in cfg['points']:
        pts.append(Point(p['name'], p['lat'], p['lon'], cfg['demand'], p['open'], p['close'], cfg['service']))
    m = straight_line_matrix(pts, cfg['k'])
    if cfg.get('round2'):
        m = [[round(v, 2) for v in row] for row in m]
    return Problem(pts, m, speed_kmh=cfg['speed'], capacity=cfg['capacity'])


def _result(p, routes, method, dt, info):
    s = evaluate_solution(p, routes, detail=True)
    out = dict(method=method, method_name=METHODS[method], km=round(s.km, 2), vehicles=s.vehicles,
               late=round(s.late_min, 1), wait=round(s.wait_min, 1), feasible=s.feasible,
               time_s=round(dt, 3), errors=check_solution(p, routes),
               shift_h=round(sum(r.end_time - p.points[0].tw_open for r in s.per_route) / 60, 2), routes=[])
    for r in s.per_route:
        out['routes'].append(dict(
            nodes=r.route, km=round(r.km, 2), load=r.load, end=hhmm(r.end_time),
            stops=[dict(node=x.node, name=p.points[x.node].name, arr=hhmm(x.arrival), wait=round(x.wait),
                        start=hhmm(x.start), late=round(x.late), tw=f"{hhmm(p.points[x.node].tw_open)}–{hhmm(p.points[x.node].tw_close)}")
                   for x in r.stops]))
    if 'checked' in info:
        out['checked'] = info['checked']
    if 'history' in info:
        out['history'] = [[h[0], round(h[2], 2) if h[2] < 1e9 else None] for h in info['history']]
    return out


def run(cfg_json):
    cfg = json.loads(cfg_json)
    p = _problem(cfg)
    kw = {'seed': cfg.get('seed', 1)} if cfg['method'] == 'sa' else {}
    t = time.perf_counter()
    routes, info = solve(p, cfg['method'], **kw)
    return json.dumps(_result(p, routes, cfg['method'], time.perf_counter() - t, info), ensure_ascii=False)


def compare(cfg_json):
    cfg = json.loads(cfg_json)
    p = _problem(cfg)
    res = []
    methods = ['nn', 'nn+2opt', 'ins', 'ins+ls', 'sa'] + (['brute'] if p.n_customers <= 8 else [])
    for m in methods:
        t = time.perf_counter()
        routes, info = solve(p, m, **({'seed': 1} if m == 'sa' else {}))
        r = _result(p, routes, m, time.perf_counter() - t, info)
        res.append({k: r[k] for k in ('method', 'method_name', 'km', 'vehicles', 'late', 'wait', 'time_s', 'feasible')})
    return json.dumps(res, ensure_ascii=False)


def matrix(cfg_json):
    cfg = json.loads(cfg_json)
    p = _problem(cfg)
    return json.dumps([[round(v, 2) for v in row] for row in p.dist])
