"""Une conteo guardado + parámetros + temperatura y calcula las alertas de alturas."""
import datetime as dt
import json
import sqlite3

from .. import servicio as clima
from ..providers.base import ErrorProveedor
from . import modelo
from .parametros import por_defecto, validar, DEFAULTS
from .temperatura import semanas as armar_semanas

ESQUEMA = """CREATE TABLE IF NOT EXISTS alturas (
    clave TEXT PRIMARY KEY, datos TEXT NOT NULL, actualizado TEXT NOT NULL)"""


class Almacen:
    """Guarda el último conteo y los parámetros en la misma base SQLite de la app."""

    def __init__(self, ruta):
        self.ruta = ruta
        with sqlite3.connect(self.ruta) as c:
            c.execute(ESQUEMA)

    def leer(self, clave):
        with sqlite3.connect(self.ruta) as c:
            f = c.execute("SELECT datos, actualizado FROM alturas WHERE clave=?", (clave,)).fetchone()
        return (json.loads(f[0]), f[1]) if f else (None, None)

    def guardar(self, clave, datos):
        ahora = dt.datetime.now().isoformat(timespec="seconds")
        with sqlite3.connect(self.ruta) as c:
            c.execute("INSERT INTO alturas (clave, datos, actualizado) VALUES (?,?,?) "
                      "ON CONFLICT(clave) DO UPDATE SET datos=excluded.datos, actualizado=excluded.actualizado",
                      (clave, json.dumps(datos), ahora))
        return ahora

    def borrar(self, clave):
        with sqlite3.connect(self.ruta) as c:
            c.execute("DELETE FROM alturas WHERE clave=?", (clave,))


def parametros(almacen):
    """Parámetros guardados (completados con los valores por defecto si falta alguno)."""
    p, cuando = almacen.leer("parametros")
    base = por_defecto()
    if p:
        for k, v in p.items():
            if k in base:
                base[k] = v
    return base, cuando


def _pronostico_diario(cfg, cache):
    """{fecha: Tmed} del pronóstico del vivero (incluye los días pasados que trae la consulta)."""
    u = cfg["ubicacion"]
    p = clima.obtener_pronostico(cfg, cache, u["lat"], u["lon"])
    datos = {d.fecha: (d.tmax + d.tmin) / 2 for d in p.dias if d.tmax is not None and d.tmin is not None}
    return datos, p


def calcular(cfg, cache, almacen):
    conteo, cargado = almacen.leer("conteo")
    if not conteo:
        return None
    p, _ = parametros(almacen)
    avisos = list(conteo.get("avisos", []))
    hoy = clima.hoy_local()
    try:
        diario, pron = _pronostico_diario(cfg, cache)
        fuente_t = f"{pron.fuente} (consulta {pron.consultado[:16].replace('T', ' ')})"
        if getattr(pron, "error", ""):
            avisos.append("No se pudo actualizar el pronóstico: se usan los datos guardados.")
    except ErrorProveedor as e:
        diario, fuente_t = {}, "solo normales climatológicas"
        avisos.append(f"Sin pronóstico ({e}). La temperatura de todas las semanas es la normal climatológica.")
    fecha_conteo = dt.date.fromisoformat(conteo["fecha"])
    dias = (dt.date.fromisoformat(hoy) - fecha_conteo).days
    if dias > 10:
        avisos.append(f"El conteo es de hace {dias} días. Cargá el conteo más reciente para que las alertas estén al día.")
    sem = armar_semanas(fecha_conteo, int(p["semana_atraso"]), diario, p["normales"], p["anomalia"], p["desvio_alto"])
    res = modelo.analizar(conteo, p, sem, hoy)
    if res["poda_fuera_de_periodo"]:
        avisos.append("Hay podas programadas en semanas que ya no están dentro del período proyectado: "
                      + ", ".join(f"{r['local']} {r['plan']} (sem {r['semana']})" for r in res["poda_fuera_de_periodo"])
                      + ". Actualizá el programa de poda en Parámetros.")
    res.update({"conteo": conteo, "cargado": cargado, "parametros": p, "avisos": avisos,
                "fuente_temperatura": fuente_t, "hoy": hoy})
    return res


def guardar_parametros(almacen, form):
    """Convierte el formulario de la pantalla de parámetros y lo guarda si es válido."""
    num = lambda k: float(str(form.get(k, "")).replace(",", "."))
    p = por_defecto()
    for k in ("tb", "tref", "anomalia", "desvio_alto", "h_min", "h_max", "fert_umbral"):
        p[k] = num(k)
    for k in ("semana_despacho", "semana_atraso", "fert_semana_corte"):
        p[k] = int(num(k))
    for e in p["etapas"]:
        p["etapas"][e] = {"dur": int(num(f"dur_{e}")), "tc": num(f"tc_{e}"), "tc_alta": num(f"tcalta_{e}")}
    p["velocidades"] = [num(f"vel_{i}") for i in range(3)]
    p["normales"] = [num(f"normal_{i}") for i in range(12)]
    poda = []
    i = 0
    while f"poda_local_{i}" in form:
        local = form.get(f"poda_local_{i}", "").strip().upper()
        if local:
            poda.append({"local": local, "plan": form.get(f"poda_plan_{i}", "").strip(),
                         "trillo": (form.get(f"poda_trillo_{i}", "").strip() or "TODOS").upper(),
                         "semana": int(num(f"poda_semana_{i}")), "umbral": num(f"poda_umbral_{i}"),
                         "post": num(f"poda_post_{i}"), "nota": form.get(f"poda_nota_{i}", "").strip()})
        i += 1
    p["poda"] = poda
    errores = validar(p)
    if not errores:
        almacen.guardar("parametros", p)
    return p, errores
