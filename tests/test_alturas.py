"""Tests del módulo de alturas (réplica del modelo del área técnica).

Los datos son sintéticos: el conteo real del vivero no se sube al repositorio.
La equivalencia con el Excel del supervisor (Proyeccion_Alturas_2027-1.xlsx) se verificó con los datos
reales del 26-11-2026: esperado sin poda >55 cm = 2.310 / 3.850; alto sin poda = 37.723 / 70.056;
con poda = 0; <23 cm total = 3.027.370; 33 trillos con alerta de poda.
"""
import copy
import datetime as dt
import io
import json
from pathlib import Path

import openpyxl
import pytest

from simulador import create_app
from simulador.config import DEFAULTS
from simulador.alturas import modelo
from simulador.alturas.conteo import leer_conteo, ErrorConteo
from simulador.alturas.parametros import por_defecto, limites_clase, validar
from simulador.alturas.temperatura import normal_diaria, semanas, lunes_inicio
from simulador.providers import openmeteo

FIX = Path(__file__).parent / "fixtures"
COLS = ["CLAVE", "LOCAL", "SECTOR", "TIPO_LOCAL", "TRILLO", "PLAN_SEMESTRE", "MG", "ALTURA_M", "PODA",
        "CANTIDAD_PLANTAS", "FECHA_CONSOLIDACION"]


def excel_conteo(filas, fecha=dt.datetime(2026, 11, 26)):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Consolidado"
    ws.append(COLS)
    for f in filas:
        ws.append([None, *f, fecha])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


FILAS = [
    # LOCAL, SECTOR, TIPO_LOCAL, TRILLO, PLAN, MG, ALTURA, PODA, PLANTAS
    ("ACOPIO", "A", 2, 5, "2026_2", "190", "36 a 45 cm", "NO", 9000),     # sobrante alto -> riesgo de poda
    ("ACOPIO", "A", 2, 5, "2026_2", "190", "24 a 35 cm", "NO", 900),
    ("ACOPIO", "A", 1, 12, "2027_1", "535", "16 a 20 cm", "NO", 1800),    # va bien
    ("CRECIMIENTO", "B", 1, 3, "2027_1", "2602", "0 a 10 cm", "NO", 4500),  # faltante -> fertilizar
    ("VEGETACION", "A", 2, 8, "2027_1", "18", "0 a 10 cm", "NO", 2700),
    ("CRECIMIENTO", "B", 1, 4, "2027_1", "I+D", None, "NO", 300),          # sin altura -> excluida
    ("ACOPIO", "A", 1, 13, "2027_1", "535", "16 a 20 cm", "NO", 0),        # vacía -> se ignora
]


def semanas_fijas(n=16, tmed=24.3, inicio=dt.date(2026, 11, 30)):
    """Semanas con temperatura constante = Tref (factor 1) para poder calcular a mano."""
    out = []
    for i in range(n):
        lunes = inicio + dt.timedelta(weeks=i)
        out.append({"indice": i + 1, "iso": lunes.isocalendar()[1], "inicio": lunes.isoformat(),
                    "tmed": tmed, "tmed_alto": tmed + 1, "dias_pronostico": 0})
    return out


# --- lectura del conteo ---
def test_leer_conteo_agrupa_y_excluye():
    c = leer_conteo(excel_conteo(FILAS), "conteo.xlsx")
    assert c["fecha"] == "2026-11-26" and c["total"] == 18900
    assert c["excluidas"] == {"I+D": 300}
    g = {(x["local"], x["trillo"], x["clase"]): x["plantas"] for x in c["grupos"]}
    assert g[("ACOPIO 2A", "5", "36 a 45 cm")] == 9000
    assert g[("CRECIMIENTO 1B", "3", "0 a 10 cm")] == 4500


def test_conteo_sin_columnas():
    wb = openpyxl.Workbook()
    wb.active.append(["A", "B"])
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ErrorConteo):
        leer_conteo(buf.getvalue())


def test_limites_de_clase_como_el_excel():
    assert limites_clase("0 a 10 cm") == (0.0, 10.0)
    assert limites_clase("11 a 15 cm") == (10.5, 15.5)
    assert limites_clase("46 a 55 cm") == (45.5, 55.5)       # clase nueva: ±0,5 cm


# --- temperatura ---
def test_normales_interpoladas():
    n = por_defecto()["normales"]
    assert normal_diaria(dt.date(2027, 1, 15), n) == 25.0
    assert normal_diaria(dt.date(2026, 12, 15), n) == 23.0
    assert normal_diaria(dt.date(2026, 12, 31), n) == pytest.approx(23 + 2 * 16 / 31)
    # coincide con la hoja Temperatura del supervisor (columna normal)
    assert round(normal_diaria(dt.date(2027, 2, 22), n), 2) == 23.12


def test_semanas_desde_el_lunes_siguiente():
    assert lunes_inicio(dt.date(2026, 11, 26)) == dt.date(2026, 11, 30)
    assert lunes_inicio(dt.date(2026, 11, 30)) == dt.date(2026, 11, 30)
    s = semanas(dt.date(2026, 11, 26), 10, {"2026-11-30": 30.0}, por_defecto()["normales"], -0.5, 1.0)
    assert s[0]["iso"] == 49 and s[-1]["iso"] == 10 and len(s) == 15     # sem 49/2026 a 10/2027 (hay sem 53)
    assert s[0]["dias_pronostico"] == 1 and s[0]["tmed_alto"] == pytest.approx(s[0]["tmed"] + 1)


# --- motor de proyección ---
def test_acopio_crece_tasa_por_velocidad():
    p = por_defecto()
    g = [{"local": "ACOPIO 1A", "etapa": "A", "plan": "2027_1", "trillo": "1", "mg": "190", "clase": "24 a 35 cm", "plantas": 900}]
    subs = modelo.proyectar(g, p, semanas_fijas(), "esperado", False)
    assert len(subs) == 9 and all(s["plantas"] == 100 for s in subs)
    rapida = [s for s in subs if s["vel"] == 2 and s["h0"] == pytest.approx(25.5)][0]
    assert rapida["alturas"][9] == pytest.approx(25.5 + 1.05 * 1.35 * 10)


def test_cambio_de_etapa_crecimiento():
    p = por_defecto()
    # crecimiento: le quedan 2 semanas (mitad de 4), luego 3 de rustificación, luego acopio
    assert modelo._fines_de_etapa(3, p) == [2, 5, 99, 99]
    g = [{"local": "CRECIMIENTO 1A", "etapa": "C", "plan": "2027_1", "trillo": "1", "mg": "190", "clase": "0 a 10 cm", "plantas": 9}]
    media = [s for s in modelo.proyectar(g, p, semanas_fijas(), "esperado", False) if s["vel"] == 1][0]
    h0 = media["h0"]
    esperado = h0 + 2 * 1.55 + 3 * 1.15 + 1 * 1.05
    assert media["alturas"][5] == pytest.approx(esperado)


def test_poda_programada():
    p = por_defecto()
    p["poda"] = [{"local": "ACOPIO 2A", "plan": "2026_2", "trillo": "TODOS", "semana": 49, "umbral": 30.0, "post": 25.0}]
    g = [{"local": "ACOPIO 2A", "etapa": "A", "plan": "2026_2", "trillo": "5", "mg": "190", "clase": "36 a 45 cm", "plantas": 9}]
    subs = modelo.proyectar(g, p, semanas_fijas(), "esperado", True)
    assert all(s["alturas"][0] == 25.0 for s in subs)          # todas superaban 30 en la semana 49


def test_factor_termico():
    assert modelo.factor_termico(24.3, 10, 24.3) == 1
    assert modelo.factor_termico(9, 10, 24.3) == 0
    assert modelo.factor_termico(17.15, 10, 24.3) == pytest.approx(0.5)


def test_analizar_alertas():
    p = por_defecto()
    p["poda"] = []
    c = leer_conteo(excel_conteo(FILAS))
    r = modelo.analizar(c, p, semanas_fijas(), "2026-12-01")
    assert r["desp"]["iso"] == 8 and r["atr"]["iso"] == 10
    locales = {(a["local"], a["trillo"]) for a in r["alertas_poda"]}
    assert ("ACOPIO 2A", "5") in locales and ("ACOPIO 1A", "12") not in locales
    a = [x for x in r["alertas_poda"] if x["trillo"] == "5"][0]
    assert not a["en_programa"] and a["nivel"] == 2
    fert = {(f["local"], f["mg"]) for f in r["alertas_fert"]}
    assert ("CRECIMIENTO 1B", "2602") in fert and r["fert_vigente"]
    assert all(f["etapa"] in "CRA" for f in r["alertas_fert"])
    clones = {c["mg"]: c for c in r["resumen_clon"]}
    assert clones["18"]["vs"] == 2700 and clones["18"]["cra"] == 0


def test_validar_parametros():
    p = por_defecto()
    assert validar(p) == []
    p["tb"] = 30
    p["poda"][0]["umbral"] = 20
    assert len(validar(p)) == 2


# --- pantallas ---
@pytest.fixture
def cliente(tmp_path, monkeypatch):
    datos = json.loads((FIX / "om_pasado.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(openmeteo, "obtener", lambda *a, **k: openmeteo.interpretar(datos, 6))
    app = create_app(copy.deepcopy(DEFAULTS), ruta_db=tmp_path / "t.db")
    app.testing = True
    return app.test_client()


def test_pagina_sin_conteo(cliente):
    html = cliente.get("/alturas").data.decode()
    assert "Todavía no hay un conteo cargado" in html


def test_cargar_conteo_y_ver_alertas(cliente):
    r = cliente.post("/alturas/cargar", data={"archivo": (io.BytesIO(excel_conteo(FILAS)), "Conteo.xlsx")},
                     content_type="multipart/form-data", follow_redirects=True)
    html = r.data.decode()
    assert r.status_code == 200 and "Conteo del 2026-11-26 cargado" in html
    assert "ACOPIO 2A · T5" in html and "Fertilizar" in html and "2602" in html


def test_cargar_archivo_invalido(cliente):
    r = cliente.post("/alturas/cargar", data={"archivo": (io.BytesIO(b"hola"), "x.xlsx")},
                     content_type="multipart/form-data", follow_redirects=True)
    assert "No se pudo leer el conteo" in r.data.decode()


def test_parametros_guardar_y_restaurar(cliente):
    html = cliente.get("/alturas/parametros").data.decode()
    assert 'name="tb" value="10.0"' in html
    form = {k: v for k, v in _form_por_defecto().items()}
    form["tb"] = "11"
    r = cliente.post("/alturas/parametros", data=form).data.decode()
    assert "Parámetros guardados" in r and 'name="tb" value="11.0"' in r
    form["h_min"] = "60"
    r = cliente.post("/alturas/parametros", data=form).data.decode()
    assert "No se guardó" in r
    cliente.post("/alturas/parametros", data={"accion": "restaurar"})
    assert 'name="tb" value="10.0"' in cliente.get("/alturas/parametros").data.decode()


def _form_por_defecto():
    p = por_defecto()
    f = {k: str(p[k]) for k in ("tb", "tref", "anomalia", "desvio_alto", "h_min", "h_max", "fert_umbral",
                                "semana_despacho", "semana_atraso", "fert_semana_corte")}
    for e, d in p["etapas"].items():
        f[f"dur_{e}"], f[f"tc_{e}"], f[f"tcalta_{e}"] = str(d["dur"]), str(d["tc"]), str(d["tc_alta"])
    for i, v in enumerate(p["velocidades"]):
        f[f"vel_{i}"] = str(v)
    for i, v in enumerate(p["normales"]):
        f[f"normal_{i}"] = str(v)
    for i, r in enumerate(p["poda"]):
        for c in ("local", "plan", "trillo", "semana", "umbral", "post", "nota"):
            f[f"poda_{c}_{i}"] = str(r[c])
    f["accion"] = "guardar"
    return f
