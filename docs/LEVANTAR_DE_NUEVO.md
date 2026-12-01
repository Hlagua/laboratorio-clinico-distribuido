# Cómo levantar el proyecto de nuevo

Después de la presentación (diciembre de 2026) se eliminan los recursos de Azure que solo servían a este proyecto, para que dejen de cobrar. Antes de eliminarlos se respaldó todo (01/12/2026). Esta guía explica **qué había, dónde quedó respaldado y cómo volver a crearlo todo**. Los comandos son para PowerShell desde la carpeta del proyecto, con `az login` hecho.

---

## 1. Qué había y qué pasó con cada cosa

| Pieza | Estado | Dónde está lo necesario para recrearla |
|---|---|---|
| Código (API, sincronizador, Angular, Flutter, Nginx, scripts) | En el repositorio | Este repositorio |
| Estructura de Azure SQL (tablas, procedimientos, Change Tracking, usuarios) | En el repositorio | `database/azure-sql/01..15_*.sql` |
| **Datos de Azure SQL** (37 tablas, 4 381 filas al 01/12/2026) | Respaldados | `secretos/respaldo/base_laboratorio/` (fuera del repositorio) |
| **Configuración de Azure** (balanceador, sonda, reglas, NSG, VM2, base) | Exportada en JSON | `secretos/respaldo/azure/` (fuera del repositorio) |
| Credenciales y `.env` de despliegue | Solo en el PC | `secretos/credenciales.env`, `secretos/despliegue/` |
| VM2 `lab-vm2`, su disco, IP, NIC y NSG | **Eliminados** | Sección 3 |
| Balanceador `lab-lb` y su IP `lab-lb-ip` | **Eliminados** | Sección 4 |
| Base `laboratorio` (servidor `ad-2026-henry`) | **Eliminada** | Sección 5 |
| Servidor vacío `lab-sql-chile-henry` | **Eliminado** | No hace falta recrearlo |
| VM1 `ad-2026` | Se conserva, apagada (tiene Apache y WordPress de otra unidad) | `.\infra\vms.ps1 encender ad-2026` |
| Servidor `ad-2026-henry` y `AppDistribuidas_2026_DB` | Se conservan (no son de este proyecto) | — |
| Supabase (esquema `lab`) y MongoDB Atlas (`adMongo` / `laboratorio`) | Se conservan (plan gratuito), con la última copia de los datos | Paneles de Supabase y Atlas |
| DuckDNS, Stripe (prueba), Mailjet | Sin costo, se conservan | Claves en `secretos/credenciales.env` |

> **Importante:** `secretos/` existe solo en este PC. Copie la carpeta completa a un lugar seguro y privado (USB, OneDrive personal). Sin ella no hay credenciales ni datos para restaurar.

---

## 2. Valores que tenía la infraestructura (de los JSON exportados)

| Recurso | Configuración |
|---|---|
| Grupo de recursos / región | `AD-2026_GRUPO` (`ad-2026_grupo`), `chilecentral` |
| Red | `vnet-chilecentral-1` (172.16.0.0/16), subred `snet-chilecentral-1`. VM1 = 172.16.0.4, **VM2 = 172.16.0.5** (fija; la usan los `.env`) |
| VM2 `lab-vm2` | `Standard_B2als_v2`, Ubuntu 24.04 LTS (`Canonical:ubuntu-24_04-lts:server:latest`), zona 1, usuario `azureuser`, solo llave SSH (`~/.ssh/lab_clinico_vms`), disco `lab-vm2-disco` 30 GB Premium SSD, etiqueta `proyecto=laboratorio` |
| NSG `lab-vm2-nsg` | `SSH` (320, TCP 22, origen `*`), `Laboratorio-8080-8443` (330, TCP 8080 y 8443, origen `Internet`) |
| NSG `ad-2026-nsg` (VM1) | Además de HTTP/HTTPS/SSH originales: `Laboratorio-8080-8443` (330, TCP 8080 y 8443, origen `Internet`) |
| Balanceador `lab-lb` | Standard; frontend `lab-frontend` con IP `lab-lb-ip` (Standard, estática, zonas 1-2-3); pool `lab-backend` con las NIC de las dos VM |
| Sonda `sonda-health` | HTTP, puerto 8080, ruta `/health`, cada 5 s, 2 fallas |
| Reglas | `https-443-a-8443` (443 → 8443) y `http-80-a-8080` (80 → 8080); TCP, inactividad 15 min, sin SNAT de salida |
| Base `laboratorio` | Azure SQL serverless `GP_S_Gen5`, 2 vCores máx., 0,5 mín., pausa a los 60 min, 32 GB, respaldo local |

---

## 3. Recrear la VM2

```powershell
$g = "AD-2026_GRUPO"
az network nsg create -g $g -n lab-vm2-nsg -l chilecentral
az network nsg rule create -g $g --nsg-name lab-vm2-nsg -n SSH --priority 320 --direction Inbound --access Allow --protocol Tcp --source-address-prefixes "*" --destination-port-ranges 22
az network nsg rule create -g $g --nsg-name lab-vm2-nsg -n Laboratorio-8080-8443 --priority 330 --direction Inbound --access Allow --protocol Tcp --source-address-prefixes Internet --destination-port-ranges 8080 8443
az network public-ip create -g $g -n lab-vm2-ip --sku Standard --allocation-method Static --zone 1
az network nic create -g $g -n lab-vm2VMNic --vnet-name vnet-chilecentral-1 --subnet snet-chilecentral-1 --private-ip-address 172.16.0.5 --public-ip-address lab-vm2-ip --network-security-group lab-vm2-nsg
az vm create -g $g -n lab-vm2 --nics lab-vm2VMNic --image Canonical:ubuntu-24_04-lts:server:latest --size Standard_B2als_v2 --zone 1 --admin-username azureuser --ssh-key-values "$HOME\.ssh\lab_clinico_vms.pub" --os-disk-name lab-vm2-disco --os-disk-size-gb 30 --storage-sku Premium_LRS --tags proyecto=laboratorio
```
Si `chilecentral` no tiene capacidad para ese tamaño, use otro de la serie B (por ejemplo `Standard_B2s`).

Docker y la carpeta del proyecto en la VM2 (la nueva IP pública la muestra `az vm list -d -g $g -o table`):
```powershell
ssh -i $HOME\.ssh\lab_clinico_vms azureuser@<IP_VM2> "curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker azureuser && sudo mkdir -p /opt/laboratorio && sudo chown azureuser: /opt/laboratorio"
```

---

## 4. Recrear el balanceador

```powershell
$g = "AD-2026_GRUPO"
az network public-ip create -g $g -n lab-lb-ip --sku Standard --allocation-method Static --zone 1 2 3
az network lb create -g $g -n lab-lb --sku Standard --public-ip-address lab-lb-ip --frontend-ip-name lab-frontend --backend-pool-name lab-backend
az network lb probe create -g $g --lb-name lab-lb -n sonda-health --protocol Http --port 8080 --path /health --interval 5 --probe-threshold 2
az network lb rule create -g $g --lb-name lab-lb -n https-443-a-8443 --protocol Tcp --frontend-port 443 --backend-port 8443 --frontend-ip-name lab-frontend --backend-pool-name lab-backend --probe-name sonda-health --idle-timeout 15 --disable-outbound-snat true
az network lb rule create -g $g --lb-name lab-lb -n http-80-a-8080 --protocol Tcp --frontend-port 80 --backend-port 8080 --frontend-ip-name lab-frontend --backend-pool-name lab-backend --probe-name sonda-health --idle-timeout 15 --disable-outbound-snat true
az network nic ip-config address-pool add -g $g --nic-name ad-2026995 --ip-config-name ipconfig1 --lb-name lab-lb --address-pool lab-backend
az network nic ip-config address-pool add -g $g --nic-name lab-vm2VMNic --ip-config-name ipconfig1 --lb-name lab-lb --address-pool lab-backend
az network public-ip show -g $g -n lab-lb-ip --query ipAddress -o tsv
```
Si se quitó la regla `Laboratorio-8080-8443` del NSG de la VM1, volver a crearla igual que en la VM2 (`--nsg-name ad-2026-nsg`).

**DuckDNS:** apuntar el dominio a la **nueva IP del balanceador** (subdominio y token en `secretos/credenciales.env`, claves `DUCKDNS_SUBDOMINIO` y `DUCKDNS_TOKEN`):
```powershell
Invoke-RestMethod "https://www.duckdns.org/update?domains=<DUCKDNS_SUBDOMINIO>&token=<DUCKDNS_TOKEN>&ip=<IP_DEL_BALANCEADOR>"
```
Debe responder `OK`.

---

## 5. Recrear la base de Azure SQL con sus datos

1. Crear la base (el servidor `ad-2026-henry` se conserva):
   ```powershell
   az sql db create -g ad-2026_grupo -s ad-2026-henry -n laboratorio --edition GeneralPurpose --compute-model Serverless --family Gen5 --capacity 2 --min-capacity 0.5 --auto-pause-delay 60 --max-size 32GB --backup-storage-redundancy Local
   ```
2. Firewall: permitir la IP del PC y las IP públicas **nuevas** de las VM (reemplazar las reglas `lab-vm1` / `lab-vm2` si cambiaron):
   ```powershell
   $ip = Invoke-RestMethod https://api.ipify.org
   az sql server firewall-rule create -g ad-2026_grupo -s ad-2026-henry -n pc-actual --start-ip-address $ip --end-ip-address $ip
   az sql server firewall-rule create -g ad-2026_grupo -s ad-2026-henry -n lab-vm2 --start-ip-address <IP_VM2> --end-ip-address <IP_VM2>
   ```
3. Estructura (tablas, procedimientos, Change Tracking, usuarios `app_api` / `app_sync`):
   ```powershell
   python database\ejecutar_azure_sql.py 01_esquema.sql 02_change_tracking.sql 03_procedimientos.sql 04_datos_prueba.sql 05_consultas.sql 06_seguridad.sql 07_base_conocimiento.sql 08_recetas.sql 09_consultas.sql 10_control_gratis.sql 11_receta_simple.sql 12_laboratorios.sql 13_revision_2011.sql 14_otro_laboratorio.sql 15_ajustes_qa.sql
   ```
4. Datos (borra los datos de prueba del paso 3 y carga el respaldo; termina con «cantidades iguales al respaldo»):
   ```powershell
   python database\respaldo_azure_sql.py restaurar secretos\respaldo\base_laboratorio
   ```
   Probado el 01/12/2026 en una base local: 37 tablas restauradas con las mismas cantidades y claves foráneas válidas.
5. (Opcional) Usuario `sa` para SSMS, en la base `laboratorio` (contraseña en `AZURE_SQL_SA_PASSWORD`):
   ```sql
   CREATE USER [sa] WITH PASSWORD = '<AZURE_SQL_SA_PASSWORD>';
   ALTER ROLE db_owner ADD MEMBER [sa];
   ```
6. **Reiniciar el estado del sincronizador.** La base nueva empieza con versiones de Change Tracking bajas, pero Supabase y Mongo recuerdan la versión 3439; sin este paso no se copiaría nada nuevo. Así harán una carga completa:
   - Supabase → SQL Editor: `DELETE FROM lab.sync_estado;`
   - MongoDB Atlas → base `laboratorio` → colección `sync_estado` → borrar el documento `mongodb`.

---

## 6. Desplegar en las dos VM

1. Encender la VM1: `.\infra\vms.ps1 encender ad-2026`.
2. Generar los `.env` (solo si cambió algo en `secretos/credenciales.env`): `python infra\generar_env.py`.
3. Compilar los front-ends: `cd web-admin; npx ng build; cd ..` y `cd portal-pacientes; flutter build web --release; cd ..`.
4. Empaquetar y desplegar en cada VM (Git Bash, desde la raíz; `T` es una carpeta temporal):
   ```bash
   T=/tmp/despliegue; mkdir -p $T
   git ls-files --cached --others --exclude-standard -z | grep -zv '^docs/capturas/\|^pruebas/resultados/\|^docs/Informe' | tar --null -czf $T/laboratorio.tgz -T -
   tar -czf $T/admin.tgz -C web-admin/dist/web-admin/browser .
   tar -czf $T/portal.tgz -C portal-pacientes/build/web .
   O="-i $HOME/.ssh/lab_clinico_vms -o IdentitiesOnly=yes"
   for par in "<IP_VM1> vm1" "<IP_VM2> vm2"; do set -- $par
     scp $O $T/*.tgz secretos/despliegue/api.env secretos/despliegue/sync.env azureuser@$1:/tmp/
     scp $O secretos/despliegue/$2.env azureuser@$1:/tmp/infra.env
     ssh $O azureuser@$1 'bash -s' < infra/desplegar.sh
   done
   ```
5. **Certificado HTTPS:** la VM1 conserva el suyo en `/opt/laboratorio/infra/letsencrypt`; copiarlo a la VM2 (misma ruta) y reiniciar Nginx (`docker restart nginx-vm2`). Si venció o cambió el dominio: `infra/certificado.sh <CORREO_LETSENCRYPT> <dominio>` en la VM1 y luego copiarlo (ver el comentario del script).
6. Verificar:
   ```powershell
   1..8 | ForEach-Object { (Invoke-RestMethod https://labclinico-uta.duckdns.org/health -DisableKeepAlive) | ConvertTo-Json -Compress }
   python pruebas\exploratoria_roles.py
   python pruebas\validacion_campos.py
   ```
   Deben aparecer api1–api4 con `modo: normal` y las tres bases `conectada`.

---

## 7. Costo mientras está levantado

Con las dos VM encendidas cobran el cómputo, los discos, las tres IP públicas, el balanceador (por hora) y Azure SQL (vCores mientras no está pausada, más el almacenamiento). Al terminar: `.\infra\vms.ps1 apagar`, y si ya no se usará, eliminar de nuevo los recursos de la sección 1 marcados como «Eliminados».
