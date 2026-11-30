"""Fábrica de la aplicación Flask (una por contenedor: api1..api4)."""
import json
import logging
import sys
import time
from datetime import date, datetime, time as hora, timezone
from decimal import Decimal

from flask import Flask, g, jsonify, request
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException

from . import config, db, monitor
from .errores import ApiError


class ProveedorJSON(DefaultJSONProvider):
    ensure_ascii = False
    sort_keys = False

    @staticmethod
    def default(o):
        if isinstance(o, (datetime, date, hora)):
            return o.isoformat()
        if isinstance(o, Decimal):
            return float(o)
        return DefaultJSONProvider.default(o)


def create_app() -> Flask:
    config.validar()
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    log = logging.getLogger("api")

    app = Flask(__name__)
    app.json = ProveedorJSON(app)
    app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

    if config.CORS_ORIGENES:
        from flask_cors import CORS
        CORS(app, origins=config.CORS_ORIGENES, expose_headers=["X-Instancia", "X-Origen-Datos"])

    from .servicios import (auth, citas, conocimiento, examenes, laboratorios, notificaciones, pagos, recetas, soap,
                            tratamientos, usuarios)
    for modulo in (auth, citas, examenes, pagos, tratamientos, notificaciones, usuarios, conocimiento, recetas, laboratorios, soap):
        app.register_blueprint(modulo.bp)

    @app.before_request
    def _inicio():
        g.t0 = time.perf_counter()
        g.origen_datos = None

    @app.after_request
    def _cabeceras(resp):
        resp.headers["X-Instancia"] = config.INSTANCIA
        if config.VM:
            resp.headers["X-VM-API"] = config.VM
        if g.get("origen_datos"):
            resp.headers["X-Origen-Datos"] = g.origen_datos
        if request.path != "/health":
            log.info(json.dumps({
                "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "instancia": config.INSTANCIA,
                "metodo": request.method, "ruta": request.path, "estado": resp.status_code,
                "ms": round((time.perf_counter() - g.t0) * 1000, 1), "origen_datos": g.get("origen_datos"),
                "usuario": (g.get("usuario") or {}).get("usuario_id"), "rol": g.get("rol"),
                "ip": request.headers.get("X-Real-IP", request.remote_addr),
            }, ensure_ascii=False))
        return resp

    app.teardown_appcontext(db.cerrar_conexiones)

    @app.errorhandler(ApiError)
    def _api_error(e: ApiError):
        return jsonify(error=e.mensaje, codigo=e.codigo, instancia=config.INSTANCIA), e.estado

    @app.errorhandler(HTTPException)
    def _http_error(e: HTTPException):
        return jsonify(error=e.description, codigo=e.name.upper().replace(" ", "_"), instancia=config.INSTANCIA), e.code

    @app.errorhandler(OverflowError)
    def _desbordado(e: OverflowError):
        # Un número que no cabe en la base (por ejemplo, un id de 25 dígitos en la URL).
        return jsonify(error="Algún número está fuera de rango.", codigo="DATO_INVALIDO", instancia=config.INSTANCIA), 422

    @app.errorhandler(Exception)
    def _error_interno(e: Exception):
        log.exception("error no controlado en %s %s", request.method, request.path)
        return jsonify(error="Error interno del servidor.", codigo="ERROR_INTERNO", instancia=config.INSTANCIA), 500

    @app.get("/health")
    def health():
        """Sonda del balanceador: responde 200 mientras la API esté viva,
        aunque alguna base esté caída (Azure SQL caída = contingencia).
        Muestra la VM y el estado de Azure SQL, Supabase y MongoDB."""
        return jsonify(estado="ok", **monitor.estado())

    @app.get("/sonda/otra-vm")
    def sonda_otra_vm():
        """Lo pide el Nginx de la OTRA VM cuando sus APIs no responden: un 409 le dice que
        esta VM sí atiende, y entonces aquella sale del balanceador. No toca ninguna base."""
        return jsonify(instancia=config.INSTANCIA, vm=config.VM or None, atiende=True), 409

    @app.get("/api/estado")
    def estado():
        return jsonify(monitor.estado())

    if config.NOTIFICADOR_ACTIVO:
        notificaciones.iniciar_notificador(app)

    return app
