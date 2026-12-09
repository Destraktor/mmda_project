"""Оценка маршрута: километры, время прибытия, ожидание, опоздание, загрузка.

Маршрут (route) — список номеров ПВЗ без склада, например [3, 1, 2].
Машина выезжает со склада в момент a_0 (открытие склада), объезжает точки
по порядку и возвращается на склад.

Правило временного окна [a_i, b_i]:
  прибытие A_i = S_prev + s_prev + t(prev, i)    (S — начало обслуживания)
  если A_i < a_i  → машина ЖДЁТ:     W_i = a_i − A_i, начало S_i = a_i
  если A_i > b_i  → ОПОЗДАНИЕ:       L_i = A_i − b_i (окно нарушено)
  иначе           → начало S_i = A_i
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import Problem


@dataclass
class StopInfo:
    node: int
    arrival: float   # A_i
    wait: float      # W_i
    start: float     # S_i
    late: float      # L_i
    load_after: int  # сколько груза осталось в машине после разгрузки


@dataclass
class RouteResult:
    route: list[int]
    km: float = 0.0
    drive_min: float = 0.0
    wait_min: float = 0.0
    late_min: float = 0.0
    n_late: int = 0
    load: int = 0
    overload: int = 0
    end_time: float = 0.0       # время возврата на склад
    depot_late: float = 0.0     # опоздание к закрытию склада
    stops: list[StopInfo] = field(default_factory=list)

    @property
    def feasible(self) -> bool:
        return self.late_min <= 1e-9 and self.overload == 0 and self.depot_late <= 1e-9


def evaluate_route(p: Problem, route: list[int], detail: bool = False) -> RouteResult:
    r = RouteResult(route=list(route))
    depot = p.points[0]
    r.load = sum(p.points[i].demand for i in route)
    r.overload = max(0, r.load - p.capacity)
    load = r.load
    time = depot.tw_open
    prev = 0
    for i in route:
        pt = p.points[i]
        r.km += p.d(prev, i)
        r.drive_min += p.t(prev, i)
        arrival = time + p.t(prev, i)
        wait = max(0.0, pt.tw_open - arrival)
        start = arrival + wait
        late = max(0.0, arrival - pt.tw_close)
        if late > 1e-9:
            r.n_late += 1
        r.wait_min += wait
        r.late_min += late
        load -= pt.demand
        if detail:
            r.stops.append(StopInfo(i, arrival, wait, start, late, load))
        time = start + pt.service
        prev = i
    if route:
        r.km += p.d(prev, 0)
        r.drive_min += p.t(prev, 0)
        time += p.t(prev, 0)
        r.end_time = time
        r.depot_late = max(0.0, time - depot.tw_close)
    else:
        r.end_time = depot.tw_open
    return r


# Штрафы для целевой функции метаэвристик. Нарушение окна или вместимости
# «стоит» намного дороже лишнего километра, поэтому алгоритм в первую очередь
# убирает нарушения, а уже потом сокращает пробег.
PENALTY_LATE_PER_MIN = 100.0
PENALTY_OVERLOAD_PER_UNIT = 1000.0
PENALTY_PER_VEHICLE = 0.0  # >0 — если важно и сократить число машин


def route_cost(p: Problem, route: list[int], w_late: float = PENALTY_LATE_PER_MIN,
               w_over: float = PENALTY_OVERLOAD_PER_UNIT) -> float:
    r = evaluate_route(p, route)
    return (r.km + w_late * (r.late_min + r.depot_late) + w_over * r.overload)


@dataclass
class SolutionResult:
    routes: list[list[int]]
    km: float
    vehicles: int
    late_min: float
    n_late: int
    overload: int
    wait_min: float
    drive_min: float
    feasible: bool
    cost: float
    per_route: list[RouteResult]


def evaluate_solution(p: Problem, routes: list[list[int]], detail: bool = False) -> SolutionResult:
    routes = [r for r in routes if r]
    rr = [evaluate_route(p, r, detail) for r in routes]
    km = sum(x.km for x in rr)
    late = sum(x.late_min + x.depot_late for x in rr)
    over = sum(x.overload for x in rr)
    veh_excess = 0 if p.max_vehicles is None else max(0, len(routes) - p.max_vehicles)
    cost = (km + PENALTY_LATE_PER_MIN * late + PENALTY_OVERLOAD_PER_UNIT * over
            + PENALTY_PER_VEHICLE * len(routes) + 10_000.0 * veh_excess)
    return SolutionResult(
        routes=[list(r) for r in routes], km=km, vehicles=len(routes), late_min=late,
        n_late=sum(x.n_late for x in rr), overload=over,
        wait_min=sum(x.wait_min for x in rr), drive_min=sum(x.drive_min for x in rr),
        feasible=all(x.feasible for x in rr) and veh_excess == 0, cost=cost, per_route=rr)


def check_solution(p: Problem, routes: list[list[int]]) -> list[str]:
    """Проверка корректности решения: каждый ПВЗ ровно один раз, нет лишних точек."""
    errors = []
    seen: dict[int, int] = {}
    for r in routes:
        for i in r:
            seen[i] = seen.get(i, 0) + 1
    for i in p.customers:
        if seen.get(i, 0) == 0:
            errors.append(f"ПВЗ {i} не посещён")
        elif seen[i] > 1:
            errors.append(f"ПВЗ {i} посещён {seen[i]} раз")
    for i in seen:
        if i == 0 or i not in range(1, len(p.points)):
            errors.append(f"Недопустимая точка {i} в маршруте")
    return errors
