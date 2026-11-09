"""Grados día (acumulación térmica) y alertas semanales de crecimiento.

Criterio del área técnica del vivero (reunión nov-2026):
  - GD diario = max(0, (Tmax + Tmin)/2 - 13 °C), con tope de 35 °C.
  - Suma móvil de 7 días (el día y los 6 anteriores).
  - 50 a < 70 GD en 7 días  -> alerta para clones de alta tasa de crecimiento.
  - 70 GD o más en 7 días    -> alerta para todos los materiales.
Los valores se configuran en config.toml ([grados_dia]).
"""

NIVELES = {
    0: "Sin alerta",
    1: "Alerta clones de alta tasa",
    2: "Alerta todos los materiales",
}


def gd_diario(tmax, tmin, tb=13.0, tsup=None):
    """Método del promedio: GD = max(0, (Tmax+Tmin)/2 - Tb).

    Si se indica tsup, se aplica corte horizontal: Tmax y Tmin se limitan a tsup
    antes de promediar (la temperatura por encima del umbral no suma).
    """
    if tmax is None or tmin is None:
        return None
    if tsup is not None:
        tmax, tmin = min(tmax, tsup), min(tmin, tsup)
    return max(0.0, (tmax + tmin) / 2 - tb)


def suma_movil(valores, n=7):
    """Suma de cada día con los n-1 anteriores. None si falta algún dato en la ventana."""
    salida = []
    for i in range(len(valores)):
        ventana = valores[i - n + 1:i + 1] if i >= n - 1 else None
        salida.append(None if ventana is None or any(v is None for v in ventana) else sum(ventana))
    return salida


def nivel_alerta(gd_semana, umbral_alta_tasa=50.0, umbral_todos=70.0):
    """0 = sin alerta, 1 = clones de alta tasa (50 a <70), 2 = todos los materiales (>=70)."""
    if gd_semana is None:
        return None
    if gd_semana >= umbral_todos:
        return 2
    if gd_semana >= umbral_alta_tasa:
        return 1
    return 0
