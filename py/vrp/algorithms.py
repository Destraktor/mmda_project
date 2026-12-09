"""Алгоритмы решения TSP / VRPTW.

  brute_force          — полный перебор (точный, только для маленьких задач);
  nearest_neighbor     — «ближайший сосед» (жадная эвристика построения);
  cheapest_insertion   — «самая дешёвая вставка» (эвристика построения);
  two_opt              — улучшение 2-opt: разворот участка маршрута;
  relocate             — улучшение: перенос ПВЗ в другое место/другой маршрут;
  two_opt_star         — улучшение 2-opt*: обмен «хвостами» двух маршрутов;
  local_search         — 2-opt + relocate + 2-opt*, пока есть улучшения;
  simulated_annealing  — имитация отжига (метаэвристика).

Все функции возвращают список маршрутов: [[3, 1, 2], [5, 4]] — две машины.
"""
from __future__ import annotations

import math
import random
from itertools import permutations

from .evaluate import evaluate_route, route_cost, evaluate_solution
from .model import Problem

EPS = 1e-9


# ---------------------------------------------------------------- полный перебор
def count_tours(n: int, symmetric: bool = True) -> int:
    """Сколько разных замкнутых маршрутов через склад и n ПВЗ.

    Порядков обхода n!; если направление не важно (нет временных окон),
    маршрут и его разворот одинаковы по длине → n!/2 (при n ≥ 2).
    """
    if n <= 1:
        return 1
    return math.factorial(n) // 2 if symmetric else math.factorial(n)


def brute_force(p: Problem, max_n: int = 9) -> tuple[list[list[int]], int]:
    """Перебирает ВСЕ порядки обхода одной машиной, возвращает лучший и число вариантов.

    Сравнение: сначала меньше нарушений (опоздание + перегруз), потом меньше км.
    """
    cust = p.customers
    if len(cust) > max_n:
        raise ValueError(f"Перебор для {len(cust)} точек слишком долгий (> {max_n})")
    if not cust:
        return [], 1
    best, best_key, checked = None, None, 0
    for perm in permutations(cust):
        checked += 1
        r = evaluate_route(p, list(perm))
        key = (round(r.late_min + r.depot_late + r.overload, 9), round(r.km, 9))
        if best_key is None or key < best_key:
            best, best_key = list(perm), key
    return [best], checked


# ------------------------------------------------------------ ближайший сосед
def nearest_neighbor(p: Problem) -> list[list[int]]:
    """Из текущей точки едем в БЛИЖАЙШИЙ ещё не посещённый ПВЗ,
    в который успеваем до закрытия окна и груз для которого помещается.
    Если таких нет — машина возвращается на склад, выезжает следующая.
    """
    unvisited = set(p.customers)
    routes: list[list[int]] = []
    while unvisited:
        route: list[int] = []
        cur, time, load = 0, p.points[0].tw_open, 0
        while True:
            best, best_d = None, math.inf
            for j in unvisited:
                pj = p.points[j]
                arrival = time + p.t(cur, j)
                if load + pj.demand > p.capacity or arrival > pj.tw_close + EPS:
                    continue
                dj = p.d(cur, j)
                if dj < best_d - EPS or (abs(dj - best_d) <= EPS and j < best):
                    best, best_d = j, dj
            if best is None:
                break
            pj = p.points[best]
            arrival = time + p.t(cur, best)
            time = max(arrival, pj.tw_open) + pj.service
            load += pj.demand
            route.append(best)
            unvisited.discard(best)
            cur = best
        if not route:
            # ни в одну точку нельзя успеть даже с пустой машиной прямо со склада:
            # такую точку возим отдельной машиной, нарушение будет видно в отчёте
            j = min(unvisited, key=lambda k: (p.d(0, k), k))
            route = [j]
            unvisited.discard(j)
        routes.append(route)
    return routes


# ------------------------------------------------------- самая дешёвая вставка
def cheapest_insertion(p: Problem) -> list[list[int]]:
    """Начинаем с пустых маршрутов. На каждом шаге среди всех ещё не вставленных
    ПВЗ и всех мест во всех маршрутах выбираем вставку, которая увеличивает пробег
    меньше всего и не нарушает окна и вместимость. Если вставить некуда —
    открываем новый маршрут с самой дальней от склада точкой.
    """
    unrouted = set(p.customers)
    routes: list[list[int]] = []
    costs: list[float] = []
    while unrouted:
        best = None  # (delta, route_idx, pos, node)
        for ri, r in enumerate(routes):
            for u in unrouted:
                for pos in range(len(r) + 1):
                    cand = r[:pos] + [u] + r[pos:]
                    rr = evaluate_route(p, cand)
                    if not rr.feasible:
                        continue
                    delta = rr.km - costs[ri]
                    if best is None or delta < best[0] - EPS:
                        best = (delta, ri, pos, u)
        if best is None:
            seed = max(unrouted, key=lambda k: (p.d(0, k), -k))
            routes.append([seed])
            costs.append(evaluate_route(p, [seed]).km)
            unrouted.discard(seed)
            continue
        _, ri, pos, u = best
        routes[ri].insert(pos, u)
        costs[ri] = evaluate_route(p, routes[ri]).km
        unrouted.discard(u)
    return routes


# ------------------------------------------------------------------- 2-opt
def two_opt(p: Problem, route: list[int]) -> list[int]:
    """Берём участок маршрута с i-й по k-ю точку и проходим его в обратном порядке.
    Если стало лучше (короче и без новых нарушений) — оставляем. Повторяем,
    пока улучшения находятся. Убирает «самопересечения» маршрута.
    """
    best = list(route)
    best_cost = route_cost(p, best)
    improved = True
    while improved:
        improved = False
        for i in range(len(best) - 1):
            for k in range(i + 1, len(best)):
                cand = best[:i] + best[i:k + 1][::-1] + best[k + 1:]
                c = route_cost(p, cand)
                if c < best_cost - EPS:
                    best, best_cost, improved = cand, c, True
    return best


# ----------------------------------------------------------------- relocate
def relocate(p: Problem, routes: list[list[int]]) -> tuple[list[list[int]], bool]:
    """Пробуем перенести один ПВЗ на другое место (в том же или другом маршруте).
    Выполняется лучший перенос, если он уменьшает суммарную стоимость."""
    routes = [list(r) for r in routes]
    costs = [route_cost(p, r) for r in routes]
    best = None  # (gain, from_r, idx, to_r, pos)
    for a, ra in enumerate(routes):
        for idx, node in enumerate(ra):
            ra_wo = ra[:idx] + ra[idx + 1:]
            ca_wo = route_cost(p, ra_wo) if ra_wo else 0.0
            for b, rb in enumerate(routes):
                base_b = ra_wo if a == b else rb
                for pos in range(len(base_b) + 1):
                    if a == b and pos == idx:
                        continue
                    cand = base_b[:pos] + [node] + base_b[pos:]
                    if a == b:
                        gain = costs[a] - route_cost(p, cand)
                    else:
                        gain = costs[a] + costs[b] - ca_wo - route_cost(p, cand)
                    if gain > EPS and (best is None or gain > best[0]):
                        best = (gain, a, idx, b, pos)
    if best is None:
        return routes, False
    _, a, idx, b, pos = best
    node = routes[a].pop(idx)
    routes[b].insert(pos, node)
    return [r for r in routes if r], True


def two_opt_star(p: Problem, routes: list[list[int]]) -> tuple[list[list[int]], bool]:
    """2-opt* — обмен «хвостами» двух маршрутов: машина A после своей i-й точки
    едет по оставшейся части маршрута B, а машина B — по хвосту A.
    Выполняется лучший обмен, если он уменьшает суммарную стоимость."""
    routes = [list(r) for r in routes]
    costs = [route_cost(p, r) for r in routes]
    best = None  # (gain, a, i, b, j)
    for a in range(len(routes)):
        for b in range(a + 1, len(routes)):
            ra, rb = routes[a], routes[b]
            for i in range(len(ra) + 1):
                for j in range(len(rb) + 1):
                    na, nb = ra[:i] + rb[j:], rb[:j] + ra[i:]
                    gain = costs[a] + costs[b] - (route_cost(p, na) if na else 0.0) \
                        - (route_cost(p, nb) if nb else 0.0)
                    if gain > EPS and (best is None or gain > best[0]):
                        best = (gain, a, i, b, j)
    if best is None:
        return routes, False
    _, a, i, b, j = best
    ra, rb = routes[a], routes[b]
    routes[a], routes[b] = ra[:i] + rb[j:], rb[:j] + ra[i:]
    return [r for r in routes if r], True


def local_search(p: Problem, routes: list[list[int]], max_rounds: int = 1000) -> list[list[int]]:
    """2-opt в каждом маршруте + relocate + 2-opt*, пока есть улучшения."""
    routes = [two_opt(p, r) for r in routes if r]
    for _ in range(max_rounds):
        routes, moved = relocate(p, routes)
        if not moved:
            routes, moved = two_opt_star(p, routes)
        if not moved:
            break
        routes = [two_opt(p, r) for r in routes]
    return routes


# ------------------------------------------------------- имитация отжига
def _random_move(cur: list[list[int]], rng: random.Random, n_cust: int):
    """Случайное изменение решения. Возвращает {номер маршрута: новый маршрут}."""
    move = rng.random()
    R = len(cur)
    if move < 0.25:  # 2-opt-разворот участка внутри маршрута
        a = rng.randrange(R)
        r = cur[a]
        if len(r) >= 2:
            i, j = sorted(rng.sample(range(len(r)), 2))
            return {a: r[:i] + r[i:j + 1][::-1] + r[j + 1:]}
    elif move < 0.55:  # перенос цепочки из 1–3 подряд идущих ПВЗ (or-opt)
        a = rng.randrange(R)
        r = cur[a]
        L = min(len(r), rng.choice((1, 1, 2, 3)))
        i = rng.randrange(len(r) - L + 1)
        seg, r_wo = r[i:i + L], r[:i] + r[i + L:]
        if rng.random() < 0.5:
            seg = seg[::-1]
        if rng.random() < 0.03 and R < n_cust:
            return {a: r_wo, R: seg}
        b = rng.randrange(R)
        base = r_wo if b == a else cur[b]
        pos = rng.randrange(len(base) + 1)
        if b == a:
            return {a: base[:pos] + seg + base[pos:]}
        return {a: r_wo, b: base[:pos] + seg + base[pos:]}
    elif move < 0.75:  # обмен двух ПВЗ местами
        a, b = rng.randrange(R), rng.randrange(R)
        ra, rb = cur[a], cur[b]
        i, j = rng.randrange(len(ra)), rng.randrange(len(rb))
        if a == b:
            if i != j:
                r2 = list(ra)
                r2[i], r2[j] = r2[j], r2[i]
                return {a: r2}
        else:
            ra2, rb2 = list(ra), list(rb)
            ra2[i], rb2[j] = rb[j], ra[i]
            return {a: ra2, b: rb2}
    elif R >= 2:  # 2-opt*: обмен хвостами двух маршрутов
        a, b = rng.sample(range(R), 2)
        ra, rb = cur[a], cur[b]
        i, j = rng.randrange(len(ra) + 1), rng.randrange(len(rb) + 1)
        return {a: ra[:i] + rb[j:], b: rb[:j] + ra[i:]}
    return None


def simulated_annealing(p: Problem, start: list[list[int]] | None = None,
                        iters: int | None = None, t_start: float | None = None,
                        t_end: float = 0.005, seed: int = 1, w_late: float = 2.0,
                        history_points: int = 200):
    """Имитация отжига.

    Идея: на каждом шаге случайно меняем решение (разворот участка, перенос
    цепочки ПВЗ, обмен двух ПВЗ, обмен хвостами двух маршрутов). Улучшение
    принимаем всегда, ухудшение — с вероятностью P = exp(−Δ / T), где Δ —
    насколько стало хуже, T — «температура». В начале T большая — алгоритм
    смело пробует разные варианты и не застревает в первом найденном;
    T уменьшается по закону T_k = T0·(T_end/T0)^(k/N), в конце принимаются
    почти только улучшения.

    Внутри отжига опоздание штрафуется мягко (w_late км за минуту), чтобы
    алгоритм мог «пройти» через временно недопустимые решения к лучшим.
    Запоминается лучшее ДОПУСТИМОЕ решение (без опозданий и перегруза).

    Возвращает (лучшие маршруты, история [(шаг, текущая стоимость, лучший пробег)]).
    """
    from .evaluate import PENALTY_OVERLOAD_PER_UNIT as W_OVER
    rng = random.Random(seed)
    cur = [list(r) for r in (start if start is not None else nearest_neighbor(p)) if r]
    if not cur:
        return [], [(0, 0.0, 0.0)]
    n_cust = p.n_customers
    if iters is None:
        iters = max(5000, 1500 * n_cust)
    if t_start is None:
        # T0 = средний размер ухудшения при случайном ходе: тогда в начале
        # примерно 37% ухудшений принимается (exp(−1) ≈ 0,37)
        deltas = []
        rc0 = [route_cost(p, r, w_late, W_OVER) for r in cur]
        for _ in range(200):
            mv = _random_move(cur, rng, n_cust)
            if mv:
                d = sum((route_cost(p, r, w_late, W_OVER) if r else 0.0)
                        - (rc0[k] if k < len(rc0) else 0.0) for k, r in mv.items())
                if d > 0:
                    deltas.append(d)
        t_start = (sum(deltas) / len(deltas)) if deltas else 1.0
        t_start = max(t_start, 10 * t_end)

    def cost(r):
        return route_cost(p, r, w_late, W_OVER) if r else 0.0

    rc = [cost(r) for r in cur]
    cur_cost = sum(rc)
    start_eval = evaluate_solution(p, cur)
    best = [list(r) for r in cur] if start_eval.feasible else None
    best_km = start_eval.km if start_eval.feasible else math.inf
    best_any, best_any_cost = [list(r) for r in cur], start_eval.cost
    step = max(1, iters // history_points)
    history = [(0, cur_cost, best_km)]
    for k in range(1, iters + 1):
        temp = t_start * (t_end / t_start) ** (k / iters)
        new = _random_move(cur, rng, n_cust)
        if new:
            new_costs = {i: cost(r) for i, r in new.items()}
            delta = sum(c - (rc[i] if i < len(rc) else 0.0) for i, c in new_costs.items())
            if delta < -EPS or rng.random() < math.exp(-delta / temp):
                for i, r in new.items():
                    if i < len(cur):
                        cur[i], rc[i] = r, new_costs[i]
                    else:
                        cur.append(r)
                        rc.append(new_costs[i])
                if any(not r for r in cur):
                    keep = [i for i, r in enumerate(cur) if r]
                    cur, rc = [cur[i] for i in keep], [rc[i] for i in keep]
                cur_cost = sum(rc)
                # стоимость ≥ км, поэтому новый рекорд возможен, только если cur_cost < best_km
                if delta < -EPS or cur_cost < best_km - EPS:
                    ev = evaluate_solution(p, cur)
                    if ev.feasible and ev.km < best_km - EPS:
                        best, best_km = [list(r) for r in cur], ev.km
                    if ev.cost < best_any_cost - EPS:
                        best_any, best_any_cost = [list(r) for r in cur], ev.cost
        if k % step == 0 or k == iters:
            history.append((k, cur_cost, best_km))
    return (best if best is not None else best_any), history


# --------------------------------------------------------------- диспетчер
METHODS = {
    "nn": "Ближайший сосед",
    "nn+2opt": "Ближайший сосед + 2-opt",
    "ins": "Самая дешёвая вставка",
    "ins+ls": "Вставка + локальный поиск",
    "sa": "Имитация отжига",
    "brute": "Полный перебор",
}


def solve(p: Problem, method: str, **kw):
    """Единая точка входа: возвращает (маршруты, доп. информация)."""
    info: dict = {}
    if method == "nn":
        routes = nearest_neighbor(p)
    elif method == "nn+2opt":
        routes = [two_opt(p, r) for r in nearest_neighbor(p)]
    elif method == "ins":
        routes = cheapest_insertion(p)
    elif method == "ins+ls":
        routes = local_search(p, cheapest_insertion(p))
    elif method == "sa":
        start = local_search(p, cheapest_insertion(p))
        routes, hist = simulated_annealing(p, start=start, **kw)
        routes = local_search(p, routes)
        info["history"] = hist
    elif method == "brute":
        routes, checked = brute_force(p)
        info["checked"] = checked
    else:
        raise ValueError(f"Неизвестный метод {method}")
    return routes, info
