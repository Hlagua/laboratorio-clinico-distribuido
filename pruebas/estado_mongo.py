"""Estado de MongoDB Atlas visto desde una VM (Atlas no permite la IP del PC).

Se ejecuta DENTRO del contenedor de una API, que ya tiene las credenciales en sus
variables de entorno (no se imprimen). Desde el PC (PowerShell, en la carpeta del proyecto):

  $utf8 = New-Object System.Text.UTF8Encoding $false; [Console]::OutputEncoding = $utf8; $OutputEncoding = $utf8
  Get-Content pruebas\\estado_mongo.py -Raw | ssh -i $HOME\\.ssh\\lab_clinico_vms azureuser@68.211.136.29 "docker exec -i -e PYTHONIOENCODING=utf-8 api1 python -"

(para la VM2: azureuser@68.211.73.83 y api3)

Muestra: conexión, documentos por colección, hasta qué versión de Azure SQL se
replicó, el último lote del sincronizador y las últimas acciones de auditoría.
Si Azure SQL responde, compara cantidades (Azure SQL vs Mongo).
"""
import os
from datetime import datetime, timezone

import pyodbc
from pymongo import MongoClient

try:
    m = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=5000)[os.environ.get("MONGO_DB", "laboratorio")]
    m.command("ping")
    print("MongoDB Atlas: CONECTADO")
except Exception as e:                                   # noqa: BLE001
    print("MongoDB Atlas: NO RESPONDE ->", type(e).__name__)
    raise SystemExit(1)

print("\nDocumentos por colección:")
for c in sorted(m.list_collection_names()):
    print(f"  {c:<20} {m[c].estimated_document_count():>6}")

estado = m.sync_estado.find_one({"_id": "mongodb"}) or {}
lote = m.sync_log.find_one(sort=[("_id", -1)]) or {}
ahora = datetime.now(timezone.utc).replace(tzinfo=None)
print(f"\nVersión de Azure SQL ya copiada a Mongo: {estado.get('ultima_version')}")
if lote:
    hace = (ahora - lote["fin"]).total_seconds()
    print(f"Último lote del sincronizador: {lote.get('instancia')}, versión {lote.get('desde_version')} -> "
          f"{lote.get('hasta_version')}, {lote.get('upserts')} cambios {lote.get('detalle')}, hace {hace:.0f} s")

print("\nÚltimas 3 acciones de auditoría (copiadas desde Azure SQL):")
for a in m.auditoria.find(sort=[("_id", -1)], limit=3):
    print(f"  #{a['_id']} {a.get('accion')} {a.get('entidad')} {a.get('entidad_id')} usuario={a.get('usuario_id')}")

try:
    az = pyodbc.connect(os.environ["AZURE_SQL_CONN"], timeout=15).cursor()
    version = az.execute("SELECT CHANGE_TRACKING_CURRENT_VERSION()").fetchval()
    print(f"\nComparación con Azure SQL (versión actual {version}; pendientes de copiar: {version - (estado.get('ultima_version') or 0)}):")
    for tabla, col in [("auditoria", "auditoria"), ("notificacion", "notificaciones"), ("pago", "pagos"), ("resultado", "resultados")]:
        n_az = az.execute(f"SELECT COUNT(*) FROM dbo.{tabla}").fetchval()
        n_mg = m[col].count_documents({})
        print(f"  {tabla:<13} Azure SQL {n_az:>6} | Mongo {n_mg:>6}  {'OK' if n_az == n_mg else 'DIFERENTE (pendiente de copiar)'}")
except pyodbc.Error:
    print("\nAzure SQL no responde: no se puede comparar (Mongo conserva lo copiado hasta la versión indicada).")
