"""Lectura del conteo semanal de plantines (Excel con hoja 'Consolidado').

Es el formato que genera la consolidación de los STOCK_*.xlsx: una fila por bandeja/mesa con
LOCAL, SECTOR, TIPO_LOCAL, TRILLO, PLAN_SEMESTRE, MG, ALTURA_M y CANTIDAD_PLANTAS.
Se agrupa por local × trillo × plan × MG × clase de altura.
"""
import datetime as dt
import io
from collections import defaultdict

from .parametros import LOCAL_A_ETAPA, limites_clase

REQUERIDAS = {"LOCAL", "SECTOR", "TIPO_LOCAL", "TRILLO", "PLAN_SEMESTRE", "MG", "ALTURA_M", "CANTIDAD_PLANTAS"}


class ErrorConteo(ValueError):
    pass


def _texto(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _fecha(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return None


def leer_conteo(contenido: bytes, nombre_archivo: str = "") -> dict:
    """Devuelve {'fecha', 'archivo', 'grupos': [...], 'excluidas': {...}, 'total', 'avisos': [...]}."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception as e:
        raise ErrorConteo(f"No se pudo abrir el Excel: {e}") from e

    hoja = None
    for ws in ([wb["Consolidado"]] if "Consolidado" in wb.sheetnames else []) + list(wb.worksheets):
        enc = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
        if REQUERIDAS <= {_texto(c).upper() for c in enc if c is not None}:
            hoja, encabezado = ws, [_texto(c).upper() for c in enc]
            break
    if hoja is None:
        raise ErrorConteo("No se encontró una hoja con las columnas del conteo "
                          f"({', '.join(sorted(REQUERIDAS))}). ¿Es el archivo consolidado?")

    idx = {c: i for i, c in enumerate(encabezado)}
    g = lambda fila, col: fila[idx[col]] if col in idx and idx[col] < len(fila) else None

    grupos = defaultdict(float)
    poda_hecha = defaultdict(float)
    excluidas = defaultdict(float)
    fechas, avisos, locales_desconocidos = [], [], set()
    for fila in hoja.iter_rows(min_row=2, values_only=True):
        try:
            n = float(g(fila, "CANTIDAD_PLANTAS") or 0)
        except (TypeError, ValueError):
            continue
        if n <= 0:
            continue
        for col in ("FECHA_CONSOLIDACION", "FECHA"):
            f = _fecha(g(fila, col))
            if f:
                fechas.append(f)
        tipo = _texto(g(fila, "LOCAL")).upper()
        etapa = LOCAL_A_ETAPA.get(tipo)
        mg = _texto(g(fila, "MG")) or "s/d"
        clase = _texto(g(fila, "ALTURA_M"))
        if etapa is None:
            locales_desconocidos.add(tipo)
            excluidas[f"local {tipo}"] += n
            continue
        if not clase:
            excluidas[mg] += n
            continue
        limites_clase(clase)                       # valida la clase
        local = f"{tipo} {_texto(g(fila, 'TIPO_LOCAL'))}{_texto(g(fila, 'SECTOR'))}"
        clave = (local, etapa, _texto(g(fila, "PLAN_SEMESTRE")), _texto(g(fila, "TRILLO")), mg, clase)
        grupos[clave] += n
        if _texto(g(fila, "PODA")).upper() == "SI":
            poda_hecha[clave] += n

    if not grupos:
        raise ErrorConteo("El archivo no tiene plantas con altura registrada.")
    if locales_desconocidos:
        avisos.append(f"Locales no reconocidos (excluidos): {', '.join(sorted(locales_desconocidos))}.")
    lista = [{"local": k[0], "etapa": k[1], "plan": k[2], "trillo": k[3], "mg": k[4], "clase": k[5],
              "plantas": v, "podadas": poda_hecha.get(k, 0.0)} for k, v in sorted(grupos.items())]
    return {
        "fecha": (max(fechas) if fechas else dt.date.today()).isoformat(),
        "archivo": nombre_archivo,
        "grupos": lista,
        "excluidas": dict(excluidas),
        "total": sum(grupos.values()),
        "avisos": avisos,
    }
