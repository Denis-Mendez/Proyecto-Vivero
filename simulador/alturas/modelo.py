"""Proyección semanal de alturas — réplica del modelo del supervisor (Proyeccion_Alturas_2027-1.xlsx).

Para cada grupo del conteo (local × trillo × plan × MG × clase de altura):
  - se divide en 3 alturas dentro de la clase × 3 velocidades (lenta/media/rápida) = 9 sub-grupos de 1/9;
  - la etapa avanza según la duración de cada etapa (a la planta le queda la mitad de su etapa actual);
  - cada semana crece: TC base de la etapa × factor térmico × multiplicador de velocidad,
    con factor térmico = max(0, Tmed − Tb)/(Tref − Tb);
  - poda: en la semana programada, si supera el umbral, baja a la altura post-poda.
"""
import math
from collections import defaultdict

from .parametros import ETAPAS, limites_clase

ESCENARIOS = {"esperado": ("tc", "tmed"), "alto": ("tc_alta", "tmed_alto")}


def factor_termico(tmed, tb, tref):
    return max(0.0, tmed - tb) / (tref - tb)


def _fines_de_etapa(k, p):
    """Semana (índice) en que termina cada etapa restante. k = 1..5 (V..A). 99 = no aplica."""
    if k == 5:
        return [99, 99, 99, 99]
    dur = [p["etapas"][e]["dur"] for e in ETAPAS[:4]]
    fines = [math.ceil(dur[k - 1] / 2)]
    for j in range(1, 4):
        fines.append(99 if k + j > 4 else fines[-1] + dur[k + j - 1])
    return fines


def indice_semana(semanas, iso):
    return next((s["indice"] for s in semanas if s["iso"] == iso), None)


def _programa_poda(p, semanas):
    prog, fuera = {}, []
    for r in p["poda"]:
        if not r.get("local"):
            continue
        idx = indice_semana(semanas, int(r["semana"]))
        if idx is None:
            fuera.append(r)
            continue
        prog[(r["local"].strip().upper(), str(r["plan"]).strip(), str(r["trillo"]).strip().upper())] = (idx, r["umbral"], r["post"])
    return prog, fuera


def proyectar(grupos, p, semanas, escenario="esperado", con_poda=False):
    """Devuelve una lista de sub-grupos con su trayectoria de alturas (una por semana)."""
    clave_tc, clave_t = ESCENARIOS[escenario]
    tasas = [{e: p["etapas"][e][clave_tc] * factor_termico(s[clave_t], p["tb"], p["tref"]) for e in ETAPAS}
             for s in semanas]
    prog, _ = _programa_poda(p, semanas) if con_poda else ({}, [])
    memo = {}                                   # la trayectoria solo depende de etapa, clase y poda
    subs = []
    for g in grupos:
        lo, hi = limites_clase(g["clase"])
        k = ETAPAS.index(g["etapa"]) + 1
        poda = prog.get((g["local"].upper(), g["plan"], str(g["trillo"]).upper())) or \
            prog.get((g["local"].upper(), g["plan"], "TODOS"))
        clave = (k, lo, hi, poda)
        if clave not in memo:
            fines = _fines_de_etapa(k, p)
            etapa_sem = [ETAPAS[min(5, k + sum(f < w for f in fines)) - 1] for w in range(1, len(tasas) + 1)]
            tray = []
            for sub in (1, 2, 3):
                h0 = lo + (hi - lo) * (sub - 0.5) / 3
                for vel, mult in enumerate(p["velocidades"]):
                    h, alturas = h0, []
                    for w, tasa in enumerate(tasas, start=1):
                        h = h + tasa[etapa_sem[w - 1]] * mult
                        if poda and poda[0] == w and h > poda[1]:
                            h = poda[2]
                        alturas.append(h)
                    tray.append((h0, vel, alturas))
            memo[clave] = tray
        for h0, vel, alturas in memo[clave]:
            subs.append({"g": g, "h0": h0, "vel": vel, "plantas": g["plantas"] / 9, "alturas": alturas})
    return subs


def categoria(h, p):
    return "sobre" if h > p["h_max"] else ("bajo" if h < p["h_min"] else "apta")


def totales(subs, idx, p, filtro=None):
    t = {"bajo": 0.0, "apta": 0.0, "sobre": 0.0}
    for s in subs:
        if filtro is None or filtro(s):
            t[categoria(s["alturas"][idx - 1], p)] += s["plantas"]
    return t


def analizar(conteo, p, semanas, hoy_iso_fecha):
    """Arma todo lo que muestra la página: indicadores, alertas de poda y de fertilización, resumen por clon."""
    grupos = conteo["grupos"]
    i_desp = indice_semana(semanas, int(p["semana_despacho"]))
    i_atr = indice_semana(semanas, int(p["semana_atraso"]))
    if i_desp is None or i_atr is None:
        raise ValueError("Las semanas de despacho no están dentro del período proyectado. Revisá los parámetros.")
    _, poda_fuera = _programa_poda(p, semanas)

    esc = {
        ("esperado", False): proyectar(grupos, p, semanas, "esperado", False),
        ("esperado", True): proyectar(grupos, p, semanas, "esperado", True),
        ("alto", False): proyectar(grupos, p, semanas, "alto", False),
        ("alto", True): proyectar(grupos, p, semanas, "alto", True),
    }
    cra = lambda s: s["g"]["etapa"] in ("C", "R", "A")
    kpi = {}
    for (e, cp), subs in esc.items():
        clave = f"{e}_{'poda' if cp else 'sin_poda'}"
        kpi[clave] = {"desp": totales(subs, i_desp, p), "atr": totales(subs, i_atr, p),
                      "desp_cra": totales(subs, i_desp, p, cra), "atr_cra": totales(subs, i_atr, p, cra)}

    # --- Alerta de poda: por local / plan / trillo ---
    prog_keys = {(r["local"].strip().upper(), str(r["plan"]).strip(), str(r["trillo"]).strip().upper()): r
                 for r in p["poda"] if r.get("local")}
    poda = defaultdict(lambda: {"esp_desp": 0.0, "esp_atr": 0.0, "alto_desp": 0.0, "alto_atr": 0.0,
                                "resid_desp": 0.0, "resid_atr": 0.0, "mgs": set(), "plantas": 0.0,
                                "max_clase": 0.0, "primera_semana": None})
    for nombre, (e, cp) in (("esp", ("esperado", False)), ("alto", ("alto", False)), ("resid", ("alto", True))):
        for s in esc[(e, cp)]:
            g = s["g"]
            k = (g["local"], g["plan"], g["trillo"])
            d = poda[k]
            if s["alturas"][i_desp - 1] > p["h_max"]:
                d[f"{nombre}_desp"] += s["plantas"]
            if s["alturas"][i_atr - 1] > p["h_max"]:
                d[f"{nombre}_atr"] += s["plantas"]
            if nombre == "alto":
                w = next((i for i, h in enumerate(s["alturas"][:i_atr], 1) if h > p["h_max"]), None)
                if w and (d["primera_semana"] is None or w < d["primera_semana"]):
                    d["primera_semana"] = w
    for g in grupos:
        d = poda.get((g["local"], g["plan"], g["trillo"]))
        if d is not None:
            d["mgs"].add(g["mg"])
            d["plantas"] += g["plantas"]
            d["max_clase"] = max(d["max_clase"], limites_clase(g["clase"])[1])
    alertas_poda = []
    for (local, plan, trillo), d in poda.items():
        if d["alto_atr"] < 1 and d["esp_atr"] < 1:
            continue
        r = prog_keys.get((local.upper(), plan, str(trillo).upper())) or prog_keys.get((local.upper(), plan, "TODOS"))
        ps = d["primera_semana"]
        alertas_poda.append({
            "local": local, "plan": plan, "trillo": trillo, "mgs": sorted(d["mgs"]), "plantas": d["plantas"],
            "max_clase": d["max_clase"],
            "esp_desp": d["esp_desp"], "esp_atr": d["esp_atr"], "alto_desp": d["alto_desp"], "alto_atr": d["alto_atr"],
            "resid_desp": d["resid_desp"], "resid_atr": d["resid_atr"],
            "en_programa": r is not None, "programa": r,
            "primera_semana": semanas[ps - 1] if ps else None,
            "nivel": 2 if d["esp_desp"] >= 1 or d["alto_desp"] >= 1 else 1,   # 2: en fecha; 1: solo con atraso
        })
    alertas_poda.sort(key=lambda a: (-(a["alto_atr"] + a["esp_atr"]), a["local"], a["trillo"]))

    # --- Alerta de fertilización (regla del resumen del supervisor) ---
    trillos_altos = {(g["local"], g["plan"], g["trillo"]) for g in grupos
                     if limites_clase(g["clase"])[0] >= p["h_min"]}
    fert = defaultdict(float)
    for s in esc[("esperado", True)]:
        g = s["g"]
        if g["etapa"] not in ("C", "R", "A") or s["h0"] >= p["fert_umbral"]:
            continue
        if (g["local"], g["plan"], g["trillo"]) in trillos_altos:
            continue
        if s["alturas"][i_desp - 1] < p["h_min"]:
            fert[(g["local"], g["etapa"], g["plan"], g["trillo"], g["mg"])] += s["plantas"]
    alertas_fert = [{"local": k[0], "etapa": k[1], "plan": k[2], "trillo": k[3], "mg": k[4], "plantas": v}
                    for k, v in fert.items() if v >= 1]
    alertas_fert.sort(key=lambda a: (-a["plantas"]))
    i_corte = indice_semana(semanas, int(p["fert_semana_corte"]))
    corte = semanas[i_corte - 1] if i_corte else None
    fert_vigente = corte is not None and hoy_iso_fecha <= _domingo(corte["inicio"])

    # --- Resumen por clon (esperado con poda) ---
    clon = defaultdict(lambda: {"cra": 0.0, "vs": 0.0, "desp": {"bajo": 0.0, "apta": 0.0, "sobre": 0.0},
                                "atr": {"bajo": 0.0, "apta": 0.0, "sobre": 0.0}})
    for s in esc[("esperado", True)]:
        g = s["g"]
        c = clon[g["mg"]]
        if g["etapa"] in ("V", "S"):
            c["vs"] += s["plantas"]
            continue
        c["cra"] += s["plantas"]
        c["desp"][categoria(s["alturas"][i_desp - 1], p)] += s["plantas"]
        c["atr"][categoria(s["alturas"][i_atr - 1], p)] += s["plantas"]
    resumen_clon = sorted(({"mg": k, **v} for k, v in clon.items()), key=lambda r: -r["desp"]["bajo"])

    stock_etapa = defaultdict(float)
    for g in grupos:
        stock_etapa[g["etapa"]] += g["plantas"]

    return {
        "semanas": semanas, "i_desp": i_desp, "i_atr": i_atr,
        "desp": semanas[i_desp - 1], "atr": semanas[i_atr - 1],
        "kpi": kpi, "stock_etapa": dict(stock_etapa),
        "alertas_poda": alertas_poda, "alertas_fert": alertas_fert,
        "fert_corte": corte, "fert_vigente": fert_vigente,
        "resumen_clon": resumen_clon, "poda_fuera_de_periodo": poda_fuera,
    }


def _domingo(lunes_iso):
    import datetime as dt
    return (dt.date.fromisoformat(lunes_iso) + dt.timedelta(days=6)).isoformat()
