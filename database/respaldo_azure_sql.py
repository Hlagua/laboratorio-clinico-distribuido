"""Respaldo y restauración de los DATOS de la base 'laboratorio' de Azure SQL.

La estructura (tablas, procedimientos, Change Tracking, usuarios) se crea con los
scripts database/azure-sql/01..15; este script guarda y vuelve a cargar las filas.

  Exportar (Azure SQL -> archivos, con el token de 'az login'):
    python database/respaldo_azure_sql.py exportar secretos/respaldo/base_laboratorio

  Restaurar (archivos -> base con la estructura ya creada; BORRA las filas que tenga):
    python database/respaldo_azure_sql.py restaurar secretos/respaldo/base_laboratorio
    python database/respaldo_azure_sql.py restaurar CARPETA --cadena "Driver={ODBC Driver 18 for SQL Server};Server=...;Database=...;..."

Sin --cadena se usa Azure SQL (servidor y base de secretos/credenciales.env, token de az login).
Cada tabla queda en <tabla>.json; manifiesto.json guarda el orden, las columnas y las cantidades.
Los datos incluyen información personal de prueba: la carpeta debe quedar FUERA del repositorio.
"""
import base64
import json
import sys
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path

import pyodbc

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ejecutar_azure_sql as az  # noqa: E402

TIPOS_OMITIDOS = ("timestamp", "rowversion")


def _a_json(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, datetime):
        return {"$dt": v.isoformat()}
    if isinstance(v, date):
        return {"$d": v.isoformat()}
    if isinstance(v, time):
        return {"$t": v.isoformat()}
    if isinstance(v, Decimal):
        return {"$dec": str(v)}
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"$b64": base64.b64encode(bytes(v)).decode()}
    if isinstance(v, uuid.UUID):
        return {"$uuid": str(v)}
    raise TypeError(f"Tipo no previsto: {type(v)}")


def _de_json(v):
    if not isinstance(v, dict):
        return v
    (k, x), = v.items()
    return {"$dt": datetime.fromisoformat, "$d": date.fromisoformat, "$t": time.fromisoformat, "$dec": Decimal,
            "$b64": base64.b64decode, "$uuid": uuid.UUID}[k](x)


def _tablas(cn) -> list[str]:
    """Tablas de dbo en orden de dependencias (primero las referenciadas)."""
    nombres = [r[0] for r in cn.execute(
        "SELECT t.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id "
        "WHERE s.name = 'dbo' AND t.is_ms_shipped = 0 ORDER BY t.name")]
    deps = {n: set() for n in nombres}
    for hija, madre in cn.execute(
            "SELECT OBJECT_NAME(parent_object_id), OBJECT_NAME(referenced_object_id) FROM sys.foreign_keys"):
        if hija in deps and madre in deps and hija != madre:
            deps[hija].add(madre)
    orden, hechas = [], set()
    while len(orden) < len(nombres):
        listas = [n for n in nombres if n not in hechas and deps[n] <= hechas]
        if not listas:                                     # ciclo: se agrega el resto tal cual
            listas = [n for n in nombres if n not in hechas]
        for n in listas:
            orden.append(n)
            hechas.add(n)
    return orden


def _columnas(cn, tabla: str) -> list[dict]:
    return [{"nombre": r.name, "tipo": r.tipo, "identidad": bool(r.is_identity)} for r in cn.execute(
        "SELECT c.name, ty.name AS tipo, c.is_identity FROM sys.columns c "
        "JOIN sys.types ty ON ty.user_type_id = c.user_type_id "
        "WHERE c.object_id = OBJECT_ID(?) AND c.is_computed = 0 ORDER BY c.column_id", f"dbo.{tabla}")
        if r.tipo not in TIPOS_OMITIDOS]


def exportar(carpeta: Path):
    cn = az.conectar(az.credenciales())
    carpeta.mkdir(parents=True, exist_ok=True)
    manifiesto = {"origen": "Azure SQL / laboratorio", "exportado": datetime.now(timezone.utc).isoformat(), "tablas": []}
    for tabla in _tablas(cn):
        cols = _columnas(cn, tabla)
        lista = ", ".join(f"[{c['nombre']}]" for c in cols)
        filas = [[_a_json(v) for v in f] for f in cn.execute(f"SELECT {lista} FROM dbo.[{tabla}]")]
        (carpeta / f"{tabla}.json").write_text(json.dumps(filas, ensure_ascii=False), encoding="utf-8")
        manifiesto["tablas"].append({"tabla": tabla, "columnas": cols, "filas": len(filas)})
        print(f"  {tabla:<32} {len(filas):>6} filas")
    # Definiciones de procedimientos, vistas, funciones y disparadores, como referencia.
    modulos = {r[0]: r[1] for r in cn.execute(
        "SELECT OBJECT_SCHEMA_NAME(m.object_id) + '.' + OBJECT_NAME(m.object_id), m.definition FROM sys.sql_modules m")}
    (carpeta / "_definiciones.json").write_text(json.dumps(modulos, ensure_ascii=False, indent=1), encoding="utf-8")
    (carpeta / "manifiesto.json").write_text(json.dumps(manifiesto, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(t["filas"] for t in manifiesto["tablas"])
    print(f"Listo: {len(manifiesto['tablas'])} tablas, {total} filas y {len(modulos)} objetos en {carpeta}")


def restaurar(carpeta: Path, cadena: str | None):
    manifiesto = json.loads((carpeta / "manifiesto.json").read_text(encoding="utf-8"))
    cn = pyodbc.connect(cadena, autocommit=False) if cadena else az.conectar(az.credenciales())
    cn.autocommit = False
    cur = cn.cursor()
    existentes = set(_tablas(cn))
    faltan = [t["tabla"] for t in manifiesto["tablas"] if t["tabla"] not in existentes]
    if faltan:
        sys.exit(f"Faltan tablas en la base destino (ejecute antes los scripts 01..15): {faltan}")
    tablas = [t for t in manifiesto["tablas"]]
    for t in tablas:                                       # sin claves foráneas ni disparadores mientras se carga
        cur.execute(f"ALTER TABLE dbo.[{t['tabla']}] NOCHECK CONSTRAINT ALL")
        cur.execute(f"DISABLE TRIGGER ALL ON dbo.[{t['tabla']}]")
    for t in reversed(tablas):
        cur.execute(f"DELETE FROM dbo.[{t['tabla']}]")
    for t in tablas:
        destino = {c["nombre"] for c in _columnas(cn, t["tabla"])}
        cols = [c for c in t["columnas"] if c["nombre"] in destino]
        indices = [i for i, c in enumerate(t["columnas"]) if c["nombre"] in destino]
        filas = json.loads((carpeta / f"{t['tabla']}.json").read_text(encoding="utf-8"))
        identidad = any(c["identidad"] for c in cols)
        if identidad:
            cur.execute(f"SET IDENTITY_INSERT dbo.[{t['tabla']}] ON")
        if filas:
            sql = (f"INSERT INTO dbo.[{t['tabla']}] ({', '.join(f'[{c['nombre']}]' for c in cols)}) "
                   f"VALUES ({', '.join('?' for _ in cols)})")
            cur.fast_executemany = False
            cur.executemany(sql, [[_de_json(f[i]) for i in indices] for f in filas])
        if identidad:
            cur.execute(f"SET IDENTITY_INSERT dbo.[{t['tabla']}] OFF")
        print(f"  {t['tabla']:<32} {len(filas):>6} filas")
    for t in tablas:
        cur.execute(f"ALTER TABLE dbo.[{t['tabla']}] WITH CHECK CHECK CONSTRAINT ALL")
        cur.execute(f"ENABLE TRIGGER ALL ON dbo.[{t['tabla']}]")
    cn.commit()
    malas = [(t["tabla"], cur.execute(f"SELECT COUNT(*) FROM dbo.[{t['tabla']}]").fetchval(), t["filas"]) for t in tablas]
    malas = [m for m in malas if m[1] != m[2]]
    print("Restauración completa: cantidades iguales al respaldo." if not malas else f"Diferencias: {malas}")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("exportar", "restaurar"):
        sys.exit(__doc__)
    destino = Path(sys.argv[2])
    if sys.argv[1] == "exportar":
        exportar(destino)
    else:
        restaurar(destino, sys.argv[sys.argv.index("--cadena") + 1] if "--cadena" in sys.argv else None)
