"""Temperatura media semanal para la proyección: pronóstico (Open-Meteo) + normal climatológica.

Igual que la hoja Temperatura del supervisor:
  - Tmed diaria = (Tmáx + Tmín)/2 del pronóstico mientras haya pronóstico.
  - Después: normal climatológica (interpolada a diario entre los días 15 de cada mes) + anomalía.
  - Tmed semanal = promedio de los 7 días (lunes a domingo). Escenario alto: + desvío.
"""
import datetime as dt


def normal_diaria(fecha: dt.date, normales: list) -> float:
    """Interpola linealmente entre los valores mensuales ubicados el día 15."""
    def ancla(anio, mes):                       # mes 1..12, admite desbordes
        anio += (mes - 1) // 12
        mes = (mes - 1) % 12 + 1
        return dt.date(anio, mes, 15), normales[mes - 1]
    if fecha.day >= 15:
        (d0, v0), (d1, v1) = ancla(fecha.year, fecha.month), ancla(fecha.year, fecha.month + 1)
    else:
        (d0, v0), (d1, v1) = ancla(fecha.year, fecha.month - 1), ancla(fecha.year, fecha.month)
    return v0 + (v1 - v0) * (fecha - d0).days / (d1 - d0).days


def lunes_inicio(fecha_conteo: dt.date) -> dt.date:
    """La proyección arranca el lunes siguiente al conteo (o ese mismo día si es lunes)."""
    return fecha_conteo + dt.timedelta(days=(7 - fecha_conteo.weekday()) % 7)


def semanas(fecha_conteo: dt.date, semana_final_iso: int, pronostico: dict, normales: list,
            anomalia: float, desvio_alto: float, max_semanas: int = 40) -> list:
    """Lista de semanas desde el inicio hasta la semana ISO final (inclusive).

    pronostico: {fecha ISO 'AAAA-MM-DD': Tmed °C}.
    """
    inicio = lunes_inicio(fecha_conteo)
    salida = []
    for i in range(max_semanas):
        lunes = inicio + dt.timedelta(weeks=i)
        dias, n_pron = [], 0
        for d in range(7):
            f = lunes + dt.timedelta(days=d)
            if f.isoformat() in pronostico and pronostico[f.isoformat()] is not None:
                dias.append(pronostico[f.isoformat()])
                n_pron += 1
            else:
                dias.append(normal_diaria(f, normales) + anomalia)
        base = sum(dias) / 7
        iso = lunes.isocalendar()[1]
        salida.append({"indice": i + 1, "iso": iso, "inicio": lunes.isoformat(),
                       "tmed": base, "tmed_alto": base + desvio_alto, "dias_pronostico": n_pron})
        if iso == semana_final_iso and i > 0:
            break
    return salida
