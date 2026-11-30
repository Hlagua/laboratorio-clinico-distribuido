"""Estado de las tres bases para /health y /api/estado.

La revisión corre en segundo plano (como mucho una cada INTERVALO segundos por
proceso) y /health solo lee el último resultado: así la sonda del balanceador
responde al instante aunque una base esté bloqueada y su conexión se cuelgue.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg

from . import config, db

log = logging.getLogger("api")

INTERVALO = 5          # s entre revisiones
TIMEOUT = 3            # s máximos por base (Supabase y MongoDB)

_estado: dict = {"azure_sql": None, "supabase": None, "mongo": None}
_revisado = 0.0
_en_curso = threading.Lock()
_ejecutor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="monitor")
_mongo = None


def _ping_supabase() -> bool:
    # Conexión nueva cada vez: una ya abierta se colgaría si cortan la red.
    try:
        with psycopg.connect(config.SUPABASE_DSN, connect_timeout=TIMEOUT, autocommit=True) as cn:
            cn.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False


def _ping_mongo() -> bool | None:
    global _mongo
    if not config.MONGO_URI:
        return None
    try:
        if _mongo is None:
            from pymongo import MongoClient
            _mongo = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=TIMEOUT * 1000,
                                 connectTimeoutMS=TIMEOUT * 1000, socketTimeoutMS=TIMEOUT * 1000)
        _mongo.admin.command("ping")
        return True
    except Exception:
        return False


def _revisar():
    global _revisado
    try:
        tareas = {"azure_sql": _ejecutor.submit(db.ping_azure), "supabase": _ejecutor.submit(_ping_supabase),
                  "mongo": _ejecutor.submit(_ping_mongo)}
        nuevo = {}
        for nombre, f in tareas.items():
            try:
                nuevo[nombre] = f.result(timeout=config.CB_TIMEOUT_CONEXION + config.CB_TIMEOUT_CONSULTA + 2)
            except Exception:
                nuevo[nombre] = False
        cambios = {k: v for k, v in nuevo.items() if _estado.get(k) is not None and _estado[k] != v}
        if cambios:
            log.warning('{"evento":"estado_bases","instancia":"%s","cambios":"%s"}', config.INSTANCIA, cambios)
        _estado.update(nuevo)
        _revisado = time.monotonic()
    finally:
        _en_curso.release()


def estado() -> dict:
    """Último estado conocido; si está viejo, pide una revisión en segundo plano."""
    if time.monotonic() - _revisado >= INTERVALO and _en_curso.acquire(blocking=False):
        threading.Thread(target=_revisar, daemon=True, name="monitor-bases").start()
    texto = {True: "conectada", False: "caída", None: "verificando"}
    modo = "normal" if db.azure_disponible() else "contingencia"
    return {
        "instancia": config.INSTANCIA,
        "vm": config.VM or None,
        "modo": modo,
        "lee_desde": "azure_sql" if modo == "normal" else ("supabase" if _estado["supabase"] is not False else "ninguna"),
        "azure_sql": _estado["azure_sql"],
        "supabase": _estado["supabase"],
        "mongo": _estado["mongo"],
        "bases": {k: ("no configurada" if k == "mongo" and not config.MONGO_URI else texto[v]) for k, v in _estado.items()},
        "revisado_hace_s": round(time.monotonic() - _revisado, 1) if _revisado else None,
    }
