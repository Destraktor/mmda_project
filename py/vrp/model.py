"""Модель задачи маршрутизации: точки, матрица расстояний, параметры машины.

Обозначения (совпадают с отчётом):
  точка 0 — склад (сортировочный центр), точки 1..n — ПВЗ;
  d[i][j] — расстояние от i до j, км;
  t[i][j] — время в пути, мин = d[i][j] / v * 60;
  [a_i, b_i] — временное окно точки i (минуты от 00:00);
  s_i — время обслуживания (разгрузки) в точке i, мин;
  q_i — спрос точки i (число посылок/коробов), Q — вместимость машины.

Код намеренно написан на чистом Python без numpy и других библиотек,
чтобы тот же файл без изменений работал на сайте через PyScript.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

EARTH_RADIUS_KM = 6371.0


@dataclass
class Point:
    """Точка маршрута: склад или ПВЗ."""
    name: str
    lat: float
    lon: float
    demand: int = 0           # q_i — сколько единиц груза выгрузить
    tw_open: float = 0.0      # a_i — с какого времени точка принимает, мин от 00:00
    tw_close: float = 1440.0  # b_i — до какого времени нужно приехать, мин от 00:00
    service: float = 0.0      # s_i — время разгрузки, мин


@dataclass
class Problem:
    """Задача: склад + ПВЗ + матрица расстояний + параметры парка."""
    points: list[Point]               # points[0] — склад
    dist: list[list[float]]           # матрица расстояний, км
    speed_kmh: float = 25.0           # v — средняя скорость в городе, км/ч
    capacity: int = 10 ** 9           # Q — вместимость одной машины
    max_vehicles: int | None = None   # ограничение числа машин (None — без ограничения)
    _time: list[list[float]] = field(default=None, repr=False)

    def __post_init__(self) -> None:
        n = len(self.points)
        if n == 0:
            raise ValueError("Нужен хотя бы склад (точка 0)")
        if len(self.dist) != n or any(len(row) != n for row in self.dist):
            raise ValueError("Матрица расстояний должна быть n×n")
        k = 60.0 / self.speed_kmh
        self._time = [[d * k for d in row] for row in self.dist]

    @property
    def n_customers(self) -> int:
        return len(self.points) - 1

    @property
    def customers(self) -> list[int]:
        return list(range(1, len(self.points)))

    def d(self, i: int, j: int) -> float:
        return self.dist[i][j]

    def t(self, i: int, j: int) -> float:
        return self._time[i][j]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по прямой между двумя точками на сфере (формула гаверсинусов), км."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def straight_line_matrix(points: list[Point], detour: float = 1.0) -> list[list[float]]:
    """Матрица расстояний по прямой, умноженных на коэффициент извилистости дорог.

    detour = 1.0 — чистая прямая; для городских дорог обычно берут >1
    (значение для отчёта нужно обосновать источником или сверкой с маршрутизатором).
    """
    n = len(points)
    return [[0.0 if i == j else
             haversine_km(points[i].lat, points[i].lon, points[j].lat, points[j].lon) * detour
             for j in range(n)] for i in range(n)]


def euclid_matrix(xy: list[tuple[float, float]]) -> list[list[float]]:
    """Матрица евклидовых расстояний для тестовых задач на плоскости (координаты в км)."""
    return [[math.dist(a, b) for b in xy] for a in xy]


def hhmm(minutes: float) -> str:
    """Минуты от 00:00 → строка ЧЧ:ММ (для таблиц и сайта)."""
    m = int(round(minutes))
    return f"{m // 60:02d}:{m % 60:02d}"
