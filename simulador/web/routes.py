import csv
import io

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, Response, url_for

from .. import servicio
from ..alturas import servicio as alt
from ..alturas.conteo import leer_conteo, ErrorConteo
from ..alturas.parametros import por_defecto, NOMBRES_ETAPA, ETAPAS, MESES
from ..providers.base import ErrorProveedor

bp = Blueprint("web", __name__)


def _cfg():
    return current_app.config["SIM"]


def _coords(origen):
    try:
        lat, lon = float(origen.get("lat")), float(origen.get("lon"))
    except (TypeError, ValueError):
        raise ValueError("Latitud y longitud son requeridas y deben ser números")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Coordenadas fuera de rango")
    return lat, lon


def _tabla(lat, lon):
    p = servicio.obtener_pronostico(_cfg(), current_app.config["CACHE"], lat, lon)
    return servicio.calcular_tabla(p, _cfg())


@bp.get("/")
def index():
    return render_template("index.html", ubicacion=_cfg()["ubicacion"], g=_cfg()["grados_dia"])


@bp.post("/api/pronostico")
def api_pronostico():
    try:
        lat, lon = _coords(request.get_json(silent=True) or {})
        return jsonify(_tabla(lat, lon))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except ErrorProveedor as e:
        return jsonify({"error": str(e)}), 502


@bp.get("/exportar.csv")
def exportar_csv():
    try:
        lat, lon = _coords(request.args)
        t = _tabla(lat, lon)
    except (ValueError, ErrorProveedor) as e:
        return Response(str(e), status=400, mimetype="text/plain")
    buf = io.StringIO()
    buf.write(f"# Fuente: {t['fuente']} | punto {t['lat']}, {t['lon']} | elevación {t['elevacion']} m | consultado {t['consultado']}\n")
    w = csv.DictWriter(buf, fieldnames=servicio.COLUMNAS_CSV, extrasaction="ignore", delimiter=";")
    w.writeheader()
    for f in t["filas"]:
        w.writerow({k: ("" if v is None else str(v).replace(".", ",")) if k != "fecha" else v
                    for k, v in f.items()})
    # BOM para que Excel en español abra bien acentos y separador ;
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=pronostico_vivero.csv"})


@bp.get("/grados-dia")
def grados_dia():
    origen = request.args if request.args.get("lat") else _cfg()["ubicacion"]
    try:
        lat, lon = _coords(origen)
        t = _tabla(lat, lon)
    except (ValueError, ErrorProveedor) as e:
        return render_template("error.html", mensaje=str(e)), 400
    return render_template("grados_dia.html", t=t)


def _almacen():
    return current_app.config["ALTURAS"]


@bp.get("/alturas")
def alturas_view():
    msg = request.args.get("msg")
    try:
        res = alt.calcular(_cfg(), current_app.config["CACHE"], _almacen())
    except ValueError as e:
        return render_template("alturas.html", res=None, error=str(e), msg=msg)
    return render_template("alturas.html", res=res, error=None, msg=msg)


@bp.post("/alturas/cargar")
def alturas_cargar():
    f = request.files.get("archivo")
    if not f or not f.filename:
        return redirect(url_for("web.alturas_view", msg="Elegí el archivo del conteo."))
    if not f.filename.lower().endswith((".xlsx", ".xlsm")):
        return redirect(url_for("web.alturas_view", msg="El conteo tiene que ser un Excel (.xlsx)."))
    try:
        conteo = leer_conteo(f.read(), f.filename)
    except ErrorConteo as e:
        return redirect(url_for("web.alturas_view", msg=f"No se pudo leer el conteo: {e}"))
    _almacen().guardar("conteo", conteo)
    return redirect(url_for("web.alturas_view", msg=f"Conteo del {conteo['fecha']} cargado: "
                            f"{conteo['total']:,.0f} plantas con altura.".replace(",", ".")))


@bp.route("/alturas/parametros", methods=["GET", "POST"])
def alturas_parametros():
    errores, guardado = [], False
    if request.method == "POST":
        if request.form.get("accion") == "restaurar":
            _almacen().borrar("parametros")
            return redirect(url_for("web.alturas_parametros", ok="restaurado"))
        try:
            p, errores = alt.guardar_parametros(_almacen(), request.form)
        except (ValueError, TypeError):
            p, errores = alt.parametros(_almacen())[0], ["Hay valores vacíos o que no son números."]
        guardado = not errores
    else:
        p, _ = alt.parametros(_almacen())
    _, cuando = _almacen().leer("parametros")
    return render_template("alturas_parametros.html", p=p, errores=errores, guardado=guardado,
                           ok=request.args.get("ok"), cuando=cuando, defecto=por_defecto(),
                           etapas=ETAPAS, nombres=NOMBRES_ETAPA, meses=MESES)
