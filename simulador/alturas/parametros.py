"""Parámetros del modelo de proyección de alturas.

Valores por defecto = modelo del supervisor (Proyeccion_Alturas_2027-1.xlsx, hoja Supuestos).
Se editan desde la pantalla /alturas/parametros y se guardan en la base del servidor.
"""
import copy

ETAPAS = ["V", "S", "C", "R", "A"]
NOMBRES_ETAPA = {"V": "Vegetación", "S": "Sombra", "C": "Crecimiento", "R": "Rustificación", "A": "Acopio"}
LOCAL_A_ETAPA = {"VEGETACION": "V", "SOMBRA": "S", "CRECIMIENTO": "C", "RUSTIFICACION": "R", "ACOPIO": "A"}
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]

DEFAULTS = {
    "version": 1,
    "tb": 10.0,                 # temperatura base de crecimiento (°C): tasa ∝ (Tmed − Tb)
    "tref": 24.3,               # temperatura a la que la tasa base vale 100 %
    "anomalia": -0.5,           # se suma a la normal climatológica (INUMET DEF 2026/27: verano más fresco)
    "desvio_alto": 1.0,         # escenario alto: +1 °C en todas las semanas
    "h_min": 23.0,              # altura mínima de despacho (cm)
    "h_max": 55.0,              # altura máxima de despacho (cm)
    "semana_despacho": 8,       # semana ISO de despacho (se evalúa al cierre de la semana)
    "semana_atraso": 10,        # semana ISO de despacho con atraso
    "fert_umbral": 20.0,        # fertilizar planta por debajo de esta altura (cm)
    "fert_semana_corte": 5,     # última semana ISO con fertilización (1–7/02)
    "etapas": {
        #     duración (sem), TC esperada y alta (cm/sem a Tref)
        "V": {"dur": 5, "tc": 0.4, "tc_alta": 0.5},
        "S": {"dur": 2, "tc": 0.9, "tc_alta": 1.1},
        "C": {"dur": 4, "tc": 1.55, "tc_alta": 2.0},
        "R": {"dur": 3, "tc": 1.15, "tc_alta": 1.5},
        "A": {"dur": 0, "tc": 1.05, "tc_alta": 1.4},     # acopio: hasta despacho
    },
    "velocidades": [0.65, 1.0, 1.35],   # lenta, media, rápida (1/3 de las plantas cada una)
    # Temperatura media normal (°C) por mes, valor al día 15 (se interpola a diario).
    # nov–abr: Climatempo 30 años (modelo del supervisor); may–oct: NASA POWER 2001–2025.
    "normales": [25.0, 23.5, 22.0, 18.5, 14.28, 11.28, 10.52, 12.35, 14.45, 17.72, 21.0, 23.0],
    "poda": [
        {"local": "ACOPIO 2A", "plan": "2026_2", "trillo": "TODOS", "semana": 50, "umbral": 30.0, "post": 25.0,
         "nota": "Sobrante 2026-2: poda inmediata de todo lo > 30 cm"},
        {"local": "ACOPIO 1B", "plan": "2026_2", "trillo": "TODOS", "semana": 50, "umbral": 30.0, "post": 25.0,
         "nota": "Sobrante 2026-2 en acopio 1B"},
        {"local": "ACOPIO 1B", "plan": "2027_1", "trillo": "TODOS", "semana": 2, "umbral": 33.0, "post": 25.0,
         "nota": "Trillos con 24–35 cm (7, 41, 42, 46, 48, 49, 50 y otros)"},
        {"local": "ACOPIO 1A", "plan": "2027_1", "trillo": "TODOS", "semana": 2, "umbral": 33.0, "post": 25.0,
         "nota": "Preventiva"},
    ],
}

# Límites de las clases de altura del conteo (igual que la hoja Stock del supervisor)
CLASES = {
    "0 a 10 cm": (0.0, 10.0),
    "11 a 15 cm": (10.5, 15.5),
    "16 a 20 cm": (15.5, 20.5),
    "21 a 23 cm": (20.5, 23.5),
    "24 a 35 cm": (23.5, 35.5),
    "36 a 45 cm": (35.5, 45.5),
}


def limites_clase(texto):
    """'11 a 15 cm' -> (10.5, 15.5). Clases nuevas: ±0,5 cm."""
    t = str(texto).strip()
    if t in CLASES:
        return CLASES[t]
    try:
        a, b = t.lower().replace("cm", "").split(" a ")
        a, b = float(a), float(b)
        return (max(0.0, a - 0.5), b + 0.5)
    except ValueError:
        raise ValueError(f"Clase de altura no reconocida: {texto!r}")


def por_defecto():
    return copy.deepcopy(DEFAULTS)


def validar(p):
    """Revisa rangos razonables. Devuelve lista de errores (vacía si está bien)."""
    err = []
    if not (0 <= p["tb"] < p["tref"] <= 40):
        err.append("Tb tiene que ser menor que Tref (y Tref ≤ 40 °C).")
    if not (0 < p["h_min"] < p["h_max"] <= 200):
        err.append("La altura mínima de despacho tiene que ser menor que la máxima.")
    for k in ("semana_despacho", "semana_atraso", "fert_semana_corte"):
        if not (1 <= int(p[k]) <= 53):
            err.append(f"{k}: semana ISO entre 1 y 53.")
    for e in ETAPAS:
        d = p["etapas"][e]
        if d["tc"] < 0 or d["tc_alta"] < 0 or d["dur"] < 0:
            err.append(f"Etapa {NOMBRES_ETAPA[e]}: valores negativos.")
    if len(p["velocidades"]) != 3 or any(v <= 0 for v in p["velocidades"]):
        err.append("Las tres velocidades tienen que ser mayores que 0.")
    if len(p["normales"]) != 12 or any(not (-10 < v < 40) for v in p["normales"]):
        err.append("Normales mensuales: 12 valores entre −10 y 40 °C.")
    for i, r in enumerate(p["poda"], 1):
        if r["umbral"] <= r["post"]:
            err.append(f"Poda fila {i}: el umbral tiene que ser mayor que la altura post-poda.")
    return err
