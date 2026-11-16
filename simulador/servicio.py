"""Capa de servicio: une proveedor + caché + cálculos.

Las rutas de Flask llaman a estas funciones; así la lógica se puede probar sin interfaz.
"""
import datetime as dt
import logging
import time

from .core import et0 as fao
from .core import gdd
from .providers import openmeteo, meteoblue
from .providers.base import Pronostico, ErrorProveedor

log = logging.getLogger("simulador")

# Cambiar la versión invalida la caché cuando cambia el formato de los datos guardados
VERSION_CACHE = "v2"
ZONA_POR_DEFECTO = "America/Montevideo"


def hoy_local(zona: str = ZONA_POR_DEFECTO) -> str:
    """Fecha de hoy (AAAA-MM-DD) en la zona horaria del punto. Los tests la reemplazan."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo(zona)).date().isoformat()
    except Exception:                                     # sin base de zonas: Uruguay es UTC-3 fijo
        return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).date().isoformat()


def _proxies(cfg):
    p = cfg["red"].get("proxy")
    return {"http": p, "https": p} if p else None


def _consultar_api(cfg, lat, lon) -> Pronostico:
    if cfg["proveedor"] == "meteoblue":
        return meteoblue.obtener(lat, lon, cfg["meteoblue"]["api_key"], cfg["red"]["timeout_s"], _proxies(cfg))
    om = cfg["open_meteo"]
    return openmeteo.obtener(lat, lon, om["dias"], om["api_key"], cfg["red"]["timeout_s"],
                             _proxies(cfg), om.get("dias_pasados", 0))


def obtener_pronostico(cfg, cache, lat, lon) -> Pronostico:
    """Devuelve el pronóstico.

    1. Si hay una consulta guardada de las últimas horas y es del mismo día, la reutiliza.
    2. Si no, consulta la API (con un reintento).
    3. Si la API falla, devuelve la última consulta guardada marcada con el error,
       para que la pantalla avise que los datos no están actualizados.
    """
    clave = f"{cfg['proveedor']}|{VERSION_CACHE}"
    vigente = cache.ultima(clave, lat, lon, cfg["cache"]["vigencia_horas"])
    if vigente:
        p = Pronostico.from_dict(vigente[1])
        if p.hoy and p.hoy >= hoy_local(p.zona):         # cambió el día: hay que actualizar
            p.consultado, p.desde_cache = vigente[0], True
            return p
    error = None
    for intento in range(2):
        try:
            p = _consultar_api(cfg, lat, lon)
            p.consultado = cache.guardar(clave, lat, lon, p.to_dict())
            return p
        except ErrorProveedor as e:
            error = e
            log.warning("Fallo la consulta a %s (intento %d): %s", cfg["proveedor"], intento + 1, e)
            if intento == 0:
                time.sleep(1.5)
    vieja = cache.ultima(clave, lat, lon)                 # sin límite de antigüedad
    if not vieja:
        raise error
    p = Pronostico.from_dict(vieja[1])
    p.consultado, p.desde_cache, p.error = vieja[0], True, str(error)
    return p


def _r(x, n=2):
    return None if x is None else round(x, n)


def _calcular_dia(d, lat, z, g):
    J = dt.date.fromisoformat(d.fecha).timetuple().tm_yday
    u2 = fao.u2_desde_uz(d.viento10) if d.viento10 is not None else None
    pm = hs = None
    if None not in (d.tmax, d.tmin, d.hr_max, d.hr_min, u2, d.rs):
        pm = fao.et0_penman_monteith(d.tmax, d.tmin, d.hr_max, d.hr_min, u2, d.rs, lat, J, z)
    if None not in (d.tmax, d.tmin):
        hs = fao.et0_hargreaves(d.tmax, d.tmin, lat, J)
    return {
        "fecha": d.fecha, "tmax": d.tmax, "tmin": d.tmin, "tmedia": d.tmedia,
        "hr_max": d.hr_max, "hr_min": d.hr_min, "viento10": d.viento10, "u2": _r(u2),
        "rs": d.rs, "precip": d.precip,
        "et0_pm": _r(pm), "et0_hs": _r(hs), "et0_ref": d.et0_ref,
        "gd": _r(gdd.gd_diario(d.tmax, d.tmin, g["tb"], g["tsup"])),
    }


def calcular_tabla(p: Pronostico, cfg) -> dict:
    """ET0 (PM y Hargreaves), grados día y alerta semanal (suma móvil de 7 días) por día.

    Los días anteriores a `hoy` solo se usan para completar la suma de 7 días;
    la tabla, los indicadores y el CSV muestran desde hoy en adelante.
    """
    g = cfg["grados_dia"]
    z = p.elevacion if p.elevacion is not None else 0.0
    todos = [_calcular_dia(d, p.lat, z, g) for d in p.dias]

    # Suma móvil sobre toda la serie (incluye días pasados) con los GD sin redondear
    gd_crudos = [gdd.gd_diario(d.tmax, d.tmin, g["tb"], g["tsup"]) for d in p.dias]
    semana = gdd.suma_movil(gd_crudos, g["ventana_dias"])
    for f, s in zip(todos, semana):
        f["gd_semana"] = _r(s, 1)
        f["nivel"] = gdd.nivel_alerta(s, g["umbral_alta_tasa"], g["umbral_todos"])

    # Se muestra desde HOY (fecha real en la zona del punto), aunque los datos sean de una consulta vieja
    hoy_real = hoy_local(p.zona)
    corte = max(p.hoy, hoy_real) if p.hoy else hoy_real
    filas = [f for f in todos if f["fecha"] >= corte]
    pasados = [f for f in todos if f["fecha"] < corte]
    desactualizado = bool(p.error) or bool(p.hoy and p.hoy < hoy_real)

    con_dato = [f for f in filas if f["nivel"] is not None]
    hoy = filas[0] if filas else None
    pico = max(con_dato, key=lambda f: f["gd_semana"]) if con_dato else None
    primer = {n: next((f["fecha"] for f in con_dato if f["nivel"] >= n), None) for n in (1, 2)}
    alerta = {
        "hoy": hoy and {"fecha": hoy["fecha"], "gd_semana": hoy["gd_semana"], "nivel": hoy["nivel"],
                        "texto": gdd.NIVELES.get(hoy["nivel"], "Sin dato")},
        "pico": pico and {"fecha": pico["fecha"], "gd_semana": pico["gd_semana"], "nivel": pico["nivel"],
                          "texto": gdd.NIVELES[pico["nivel"]]},
        "primer_alta_tasa": primer[1],
        "primer_todos": primer[2],
        "nivel_max": max((f["nivel"] for f in con_dato), default=None),
        "dias_con_dato": len(con_dato),
    }
    return {
        "fuente": p.fuente, "lat": p.lat, "lon": p.lon, "elevacion": p.elevacion,
        "consultado": p.consultado, "desde_cache": p.desde_cache, "hoy": corte,
        "desactualizado": desactualizado, "error": p.error,
        "hay_radiacion": any(f["rs"] is not None for f in filas),
        "filas": filas,
        "pasados": pasados,
        "gd_pronosticado": _r(sum(f["gd"] for f in filas if f["gd"] is not None), 1),
        "alerta": alerta,
        "niveles": gdd.NIVELES,
        "parametros_gd": g,
    }


COLUMNAS_CSV = ["fecha", "tmax", "tmin", "tmedia", "hr_max", "hr_min", "viento10", "u2", "rs",
                "precip", "et0_pm", "et0_hs", "et0_ref", "gd", "gd_semana", "nivel"]
