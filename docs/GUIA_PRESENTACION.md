# Guía de presentación — Plataforma distribuida de laboratorio clínico

Guía para demostrar el sistema en la defensa: qué hace, cómo recorrer los flujos de cada rol y cómo probar en vivo la distribución, la concurrencia, la replicación y las caídas (API, VM y base de datos). Todos los comandos son para **PowerShell** desde la carpeta del proyecto, salvo los marcados como "dentro de la VM".

---

## 1. Qué es (para abrir la presentación, 1 minuto)

| Pieza | Qué hace |
|---|---|
| **Portal de pacientes** (Flutter Web) — `https://labclinico-uta.duckdns.org` | Registro, reservar consulta o toma de muestras con calendario, pagar con Stripe (modo prueba), ver resultados, recetas, tratamientos y facturas |
| **Sistema del personal** (Angular) — `https://labclinico-uta.duckdns.org/admin/` | Médico, laboratorista y administrador: agenda, consulta médica, resultados, cobro en ventanilla, catálogo, sucursales, descuentos, usuarios, reportes, auditoría |
| **4 APIs Flask en Docker** | `api1` y `api2` en la VM1 (`ad-2026`); `api3` y `api4` en la VM2 (`lab-vm2`) |
| **Nginx** (uno por VM) | Proxy inverso: reparte entre las dos APIs de su VM y reintenta en la otra si una falla |
| **Azure Load Balancer** | Reparte entre las dos VM; sonda `/health` cada 5 s; saca a la VM que no responde |
| **Azure SQL** | Base principal (lectura y escritura); 38 tablas, procedimientos almacenados, Change Tracking |
| **Supabase (PostgreSQL)** | Réplica de solo lectura: si Azure SQL cae, las APIs consultan aquí (modo contingencia) |
| **MongoDB Atlas** | Réplica documental: auditoría, notificaciones, resultados, pagos y PDF de laboratorios externos |
| **Sincronizador** (`sync-vm1`, `sync-vm2`) | Lee los cambios de Azure SQL (Change Tracking) y los aplica en Supabase y MongoDB. Solo uno replica (líder por `sp_getapplock`); si cae, el otro toma el relevo en ~38 s |
| **Servicios externos** | Stripe (pagos, webhook y reembolsos), Mailjet (correos con adjuntos), SRI (autocompletar por cédula), DuckDNS + Let's Encrypt (dominio y HTTPS) |

Flujo de una petición: **navegador → DuckDNS → Load Balancer → Nginx de una VM → una de sus dos APIs → Azure SQL** (o Supabase si Azure SQL no responde).

---

## 2. Antes de presentar (15 minutos antes)

### 2.1 Encender las VM
```powershell
az vm start -g AD-2026_GRUPO -n ad-2026 --no-wait
az vm start -g AD-2026_GRUPO -n lab-vm2 --no-wait
az vm list -d -g AD-2026_GRUPO --query "[].{vm:name, estado:powerState, ip:publicIps}" -o table
```
Esperar a que las dos digan `VM running` (1–2 minutos). Los contenedores arrancan solos.

### 2.2 Despertar Azure SQL (es serverless y se pausa)
Abrir el portal una vez y esperar ~30 s; la primera consulta tarda. Comprobar:
```powershell
1..8 | ForEach-Object { (Invoke-RestMethod https://labclinico-uta.duckdns.org/health -DisableKeepAlive) | ConvertTo-Json -Compress }
```
Deben aparecer `api1`, `api2`, `api3` y `api4` con `"modo":"normal"`.

### 2.3 Si cambió tu IP pública (scripts que leen la base)
El SSH de las dos VM ya acepta cualquier IP (solo con la llave). Lo siguiente solo hace falta si se quita la regla `SSH` de `lab-vm2-nsg`.
```powershell
$ip = (Invoke-RestMethod https://api.ipify.org)
az network nsg rule show -g AD-2026_GRUPO --nsg-name lab-vm2-nsg -n SSH-solo-equipo --query "sourceAddressPrefixes"
```
Agregar tu IP **conservando las que ya están** (reemplazar `IP_ACTUALES` por la lista que mostró el comando anterior):
```powershell
az network nsg rule update -g AD-2026_GRUPO --nsg-name lab-vm2-nsg -n SSH-solo-equipo --source-address-prefixes IP_ACTUALES "$ip/32"
```
Para Azure SQL (solo si vas a correr los scripts que leen la base directamente):
```powershell
az sql server firewall-rule create -g ad-2026_grupo -s ad-2026-henry -n presentacion --start-ip-address $ip --end-ip-address $ip
```

### 2.4 Conectarse por SSH
```powershell
ssh -i $HOME\.ssh\lab_clinico_vms azureuser@68.211.136.29
```
```powershell
ssh -i $HOME\.ssh\lab_clinico_vms azureuser@68.211.73.83
```
(VM1 y VM2. Dentro: `cd /opt/laboratorio` y `docker ps`.)

---

## 3. Credenciales de prueba

Contraseña de todos: **`Lab2026*`** (datos ficticios).

| Rol | Correo | Para mostrar |
|---|---|---|
| Administrador | `admin@labclinico.test` | Usuarios, catálogo, sucursales, descuentos, pagos y reembolsos, reportes, auditoría |
| Médico | `jvillacis@labclinico.test` | Consulta, receta, control. **También es paciente**: muestra el cambio de rol |
| Médico | `msanchez@labclinico.test` | Segundo médico (no ve las consultas del primero) |
| Laboratorista | `lparedes@labclinico.test` | Agenda de su sucursal, muestras, resultados, cobro en ventanilla |
| Laboratorista | `cmena@labclinico.test` | Otra laboratorista |
| Paciente | `sofia.navarrete@correo.test` | **Alérgica a la penicilina** (sirve para la alerta de alergia) |
| Paciente | `pedro.castillo@correo.test` | Segundo paciente (no ve los datos de Sofía) |

**Tarjeta de prueba de Stripe:** `4242 4242 4242 4242`, cualquier fecha futura, cualquier CVC. Rechazada: `4000 0000 0000 0002`.
**Cédula para el autocompletado del SRI:** una cédula real con RUC (por ejemplo, la tuya).

---

## 4. Guion de la demo por rol

### 4.1 Paciente (portal)
1. Portada: carrusel, servicios, catálogo con buscador y filtro por área.
2. **Registro**: escribir una cédula → se autocompletan nombres desde el SRI. Cambiar la cédula → se borran (no se cruzan datos). Probar un emoji o letras en la cédula → no se aceptan.
3. Ingresar con `sofia.navarrete@correo.test` → entra con su rol más alto, sin elegir.
4. **Reservar consulta**: elegir médico → calendario que solo habilita días con turnos (hasta 3 meses) → hora → motivo → la cita aparece al instante, pendiente de pago (30 minutos para pagar).
5. **Pagar**: pide el **titular de la tarjeta** (solo letras) → página de Stripe → tarjeta `4242…` → vuelve confirmada; llega el correo con la factura (PDF y XML).
6. **Solicitar exámenes**: marcar exámenes → elegir **sucursal** (con "Cómo llegar" en Google Maps), fecha y hora; o **"Otro laboratorio (no está en la lista)"** escribiendo su nombre. Se ven los descuentos.
7. **Reagendar** (calendario) y **cancelar**: si está pagada y faltan 24 h o más, devuelve el 80 %; con menos, solo se reagenda.
8. **Resultados**: pestaña Resultados con el informe en PDF; indicadores ↑ alto / ↓ bajo.
9. **Notificaciones**: campana → tocar un aviso lleva a su solicitud.
10. Laboratorio externo: en una solicitud externa, subir el PDF → el sistema lee los valores.

### 4.2 Médico (sistema del personal)
1. Ingresar con `jvillacis@labclinico.test` → **Inicio** con indicadores → **Agenda del día**.
2. **Mi horario**: generar por días de la semana o por **fechas sueltas** (ej. solo un sábado 3 horas); quitar los turnos libres de un día; paginación de 7 días.
3. **Consulta**: nota (motivo, molestias, examen físico, diagnóstico) → **receta sin exámenes** → intentar recetar **Amoxicilina a Sofía** → sale la **alerta de alergia** (penicilina) y hay que confirmar → ordenar exámenes → agendar **control** (se cobra).
4. Ver "Exámenes de esta consulta" con su PDF y, aparte, los anteriores.
5. **Finalizar consulta** → todo queda de solo lectura.
6. **Cambiar de rol** → paciente (sin volver a ingresar).

### 4.3 Laboratorista
1. Ingresar con `lparedes@labclinico.test` → **Agenda** de su sucursal (Matriz).
2. **Nueva solicitud** de un paciente sin cuenta (autocompletar por cédula) → **cobro en ventanilla** con QR de Stripe.
3. Abrir una solicitud pagada → registrar toma de muestra → **resultados**: probar letras o `999999` en glucosa → rechazado; un valor fuera de rango → ↑ alto → el médico recibe el aviso.
4. Resultado externo: revisar el PDF subido por el paciente y registrar los valores leídos.

### 4.4 Administrador
1. Ingresar con `admin@labclinico.test` → menú con **submenús**.
2. **Usuarios y roles**: crear usuario (modal), agregar rol, asignar **sucursal** a un laboratorista, restablecer clave.
3. **Catálogo y sucursales**: exámenes, sucursales con ubicación, turnos de toma de muestras, **descuentos** (por sucursal, examen y fechas).
4. **Base de conocimientos**: reglas (incluida la de hipoglucemia), diagnósticos y medicamentos.
5. **Pagos y reembolsos**: reembolso parcial con tope en el saldo disponible.
6. **Reportes** (PDF) y **Auditoría y correos** (bitácora de acciones y estado de los correos de Mailjet).

---

## 5. Probar la distribución (balanceo de carga)

### 5.1 Ver qué API atiende cada petición
```powershell
1..12 | ForEach-Object { (Invoke-RestMethod https://labclinico-uta.duckdns.org/health -DisableKeepAlive).instancia }
```
Salen las 4 instancias mezcladas. Cada respuesta trae además las cabeceras `X-Instancia` y `X-VM`:
```powershell
(Invoke-WebRequest https://labclinico-uta.duckdns.org/api/examenes/catalogo).Headers["X-Instancia"]
```
En el sistema del personal, abajo del menú se ve "Atendido por apiN · vmN".

### 5.2 Monitor en vivo (para las pruebas de caída)
```powershell
powershell -ExecutionPolicy Bypass -File pruebas\monitor_balanceo.ps1 -Segundos 180
```
Imprime una línea cada medio segundo con la API, la VM (celeste = VM1, amarillo = VM2), el modo y el tiempo; las fallas salen en rojo y al final da el resumen. Abre una conexión nueva por petición: con la misma conexión el balanceador siempre responde desde la misma VM, porque reparte por conexión.

Pruebas equivalentes a las de keepalived (dejar el monitor corriendo en una ventana y, en otra, hacer la caída):

| Prueba | Comando | Qué se ve en el monitor |
|---|---|---|
| Cae una API | VM1: `docker stop api1` | Desaparece `api1`; sin fallas (Nginx reintenta en `api2`) |
| Cae el Nginx de una VM | VM1: `docker stop nginx-vm1` | Tras 1–2 fallas, todo sale amarillo (VM2) en ~10 s |
| Caen las dos APIs de una VM | VM1: `docker stop api1 api2` | Igual: todo pasa a la VM2 |
| Cae la VM completa | `az vm stop -g AD-2026_GRUPO -n lab-vm2 --no-wait` | Todo sale celeste (VM1) |
| Recuperación | `docker start nginx-vm1 api1 api2` o `az vm start ...` | En ~10 s vuelven a alternar las dos VM |

En el portal de Azure: `lab-lb` → Monitoring → Metrics → **Health Probe Status** baja al 50 % mientras una VM está caída y vuelve al 100 %.

### 5.3 Cambio de VM y pantalla de mantenimiento, con la página abierta
Preparación: ingresar al sistema, abrir una pantalla y escribir algo en un formulario **sin guardar**. Ver a qué VM está conectada (sistema del personal: «Atendido por …» bajo el menú).

**A. Caen las APIs de la VM conectada** (p. ej. VM1: `docker stop api1 api2`):
- La siguiente petición recibe 503 y Nginx **cierra la conexión**; el navegador abre otra y el balanceador la manda a la VM2. Sin recargar, sin volver a ingresar (el token sirve en las 4 APIs) y con lo escrito intacto.
- Si se cae en los primeros ~10 s (antes de que la sonda saque a la VM1), puede aparecer unos segundos la pantalla de mantenimiento y quitarse sola.

**B. Se cae todo** (`docker stop api1 api2` en VM1 y `docker stop api3 api4` en VM2):
- Sin tocar nada, en ≤ 25 s aparece **«Sistema en mantenimiento»** (latido a `/health` cada 10 s) y bloquea el sistema.
- `docker start ...` en las dos VM: en ≤ 15 s la pantalla se quita sola, **sin recargar**, en la misma página y con lo escrito intacto.

Quien entra de cero con las 4 APIs caídas también ve la pantalla de mantenimiento: una VM sin APIs solo sale del balanceador si la otra sí atiende; si ninguna atiende, las dos se quedan para entregar la página. Para verlo en la sonda (dentro de una VM): `curl -s http://localhost:8080/health` → «sin APIs en ninguna VM: muestra mantenimiento» (200) o «sin APIs; atiende la otra VM» (503). Con Azure SQL caída no aparece esta pantalla sino la franja ámbar de contingencia.

### 5.4 Prueba de carga: 1 API frente a 4 (Locust)
```powershell
pip install locust
locust -f pruebas/locustfile.py --host https://labclinico-uta.duckdns.org --headless -u 40 -r 10 -t 60s
```
Resultado de referencia (informe): **4 APIs = 19,7 req/s y mediana 0,55 s**; **1 API = 8,1 req/s y 3,5 s**; 0 errores. Para el caso de 1 API, detener primero las otras tres (sección 6.1).

---

## 6. Probar caídas (tolerancia a fallos)

### 6.1 Apagar una o varias APIs (dentro de la VM)
En la VM1 (`ssh ... azureuser@68.211.136.29`):
```powershell
docker stop api1
```
- El sistema sigue funcionando: Nginx reintenta en `api2` y el balanceador sigue mandando a la VM2. Mostrarlo con el bucle de la sección 5.1 (ya no sale `api1`).
- Apagar las dos APIs de una VM: `docker stop api1 api2` → el balanceador ve que `/health` falla en esa VM y manda todo a la VM2 en ~10 s.

Volver a encender:
```powershell
docker start api1 api2
```
Ver estado y registros:
```powershell
docker ps
docker logs --tail 30 api1
```

### 6.2 Apagar una máquina virtual completa
```powershell
az vm stop -g AD-2026_GRUPO -n lab-vm2 --no-wait
```
Mientras tanto, en otra ventana, el bucle de la sección 5.1: falla solo la petición en curso y luego todo responde desde la VM1. Encender de nuevo:
```powershell
az vm start -g AD-2026_GRUPO -n lab-vm2
```
El balanceador la reincorpora sola en ~10 s. (Referencia del informe: 131/133 peticiones correctas.)

### 6.3 "Desconectar" Azure SQL (contingencia en Supabase)
Automático (corta el tráfico de las dos VM hacia Azure SQL durante 60 s, verifica y restaura):
```powershell
python pruebas/caida_azure_sql.py 60
```
Manual, para mostrarlo paso a paso. **Cortar** en las dos VM:
```powershell
az network nsg rule create -g AD-2026_GRUPO --nsg-name ad-2026-nsg -n Prueba-caida-azure-sql --priority 100 --direction Outbound --access Deny --protocol Tcp --destination-address-prefixes Sql --destination-port-ranges 1433 11000-11999
az network nsg rule create -g AD-2026_GRUPO --nsg-name lab-vm2-nsg -n Prueba-caida-azure-sql --priority 100 --direction Outbound --access Deny --protocol Tcp --destination-address-prefixes Sql --destination-port-ranges 1433 11000-11999
```
Mostrar:
```powershell
1..4 | ForEach-Object { (Invoke-WebRequest https://labclinico-uta.duckdns.org/api/examenes/catalogo).Headers["X-Origen-Datos"] }
```
- Dice `supabase`; `/health` dice `"modo":"contingencia"`.
- El portal muestra el aviso de contingencia; se puede **ingresar y consultar resultados**.
- Reservar o pagar responde **503 MODO_CONTINGENCIA** (solo lectura).

**Restaurar**:
```powershell
az network nsg rule delete -g AD-2026_GRUPO --nsg-name ad-2026-nsg -n Prueba-caida-azure-sql
az network nsg rule delete -g AD-2026_GRUPO --nsg-name lab-vm2-nsg -n Prueba-caida-azure-sql
```
En ~10 s vuelve a decir `azure`.

### 6.3.1 Bloquear una base desde la VM (iptables) y verla en `/health`
`/health` muestra la VM, el modo y el estado de las 3 bases (se revisan cada 5 s):
```json
{"estado":"ok","instancia":"api1","vm":"vm1","modo":"normal","lee_desde":"azure_sql",
 "azure_sql":true,"supabase":true,"mongo":true,
 "bases":{"azure_sql":"conectada","supabase":"conectada","mongo":"conectada"},"revisado_hace_s":2.6}
```
Las APIs están en Docker: su tráfico pasa por la cadena **`DOCKER-USER`**, no por `OUTPUT` (una regla en `OUTPUT` no corta nada). `REJECT` corta al instante; `DROP` deja las conexiones colgadas hasta que vencen. Hacerlo **en las dos VM** si se quiere ver el sistema entero en ese estado; en una sola VM, solo sus APIs lo ven. Dentro de la VM:

| Base | Bloquear | Restaurar |
|---|---|---|
| Azure SQL | `sudo iptables -I DOCKER-USER -p tcp -m multiport --dports 1433,11000:11999 -j REJECT --reject-with tcp-reset` | `sudo iptables -D DOCKER-USER -p tcp -m multiport --dports 1433,11000:11999 -j REJECT --reject-with tcp-reset` |
| Supabase | `sudo iptables -I DOCKER-USER -p tcp --dport 5432 -j REJECT --reject-with tcp-reset` | `sudo iptables -D DOCKER-USER -p tcp --dport 5432 -j REJECT --reject-with tcp-reset` |
| MongoDB | `sudo iptables -I DOCKER-USER -p tcp --dport 27017 -j REJECT --reject-with tcp-reset` | `sudo iptables -D DOCKER-USER -p tcp --dport 27017 -j REJECT --reject-with tcp-reset` |

Azure SQL usa el 1433 para entrar y luego los puertos 11000–11999 (redirección dentro de Azure): hay que bloquear ambos. Ver el efecto desde la misma VM (sus 2 APIs) o desde el PC:
```bash
watch -n 2 'curl -s http://localhost:8080/health'
```
```powershell
powershell -ExecutionPolicy Bypass -File pruebas\monitor_balanceo.ps1 -Segundos 180
```
Qué debe verse (en ≤ 15 s): Azure SQL bloqueada → `modo: contingencia`, `lee_desde: supabase` y escrituras 503; Supabase bloqueada → `supabase: caída` y todo sigue normal; MongoDB bloqueada → `mongo: caída` y todo sigue normal (la réplica se pone al día al restaurar). Al terminar: `sudo iptables -S DOCKER-USER` debe mostrar solo `-N DOCKER-USER`.

### 6.3.2 Verificar MongoDB Atlas
MongoDB no es la base de contingencia (esa es Supabase): guarda la auditoría, las notificaciones, los documentos de resultados y pagos, y los PDF de laboratorios externos, copiados desde Azure SQL por el sincronizador. Atlas no permite la IP del PC, así que se revisa desde una VM:
```powershell
$utf8 = New-Object System.Text.UTF8Encoding $false; [Console]::OutputEncoding = $utf8; $OutputEncoding = $utf8
Get-Content pruebas\estado_mongo.py -Raw | ssh -i $HOME\.ssh\lab_clinico_vms azureuser@68.211.136.29 "docker exec -i -e PYTHONIOENCODING=utf-8 api1 python -"
```
Muestra la conexión, los documentos por colección, hasta qué versión de Azure SQL se copió, el último lote del sincronizador, las últimas acciones de auditoría y, si Azure SQL responde, la comparación Azure SQL vs Mongo (auditoría, notificaciones, pagos y resultados). Demo: ingresar al sistema y volver a correrlo: en segundos aparece un `LOGIN` nuevo copiado a Mongo. También en Atlas: Database → Browse Collections → base `laboratorio`.

### 6.4 Apagar el sincronizador (dentro de la VM)
```powershell
docker stop sync-vm1
```
- El de la otra VM toma el liderazgo en ~38 s: `docker logs --tail 5 sync-vm2` muestra `"evento": "lider"`.
- Con los dos apagados, el sistema sigue funcionando sobre Azure SQL; los cambios se acumulan y, al encenderlos (`docker start sync-vm1`), se replican todos desde la última versión aplicada (no se pierde nada; Change Tracking guarda 14 días).

### 6.5 Supabase o MongoDB caídos
- Si **Supabase** no responde, el sistema sigue normal (Azure SQL es la principal); solo se perdería la contingencia mientras dure.
- Si **MongoDB** no responde, el sistema sigue; el sincronizador reintenta y pone al día los documentos cuando vuelve.
- En ambos casos la réplica se pone al día sola desde la última versión de Change Tracking aplicada en cada destino.

---

## 7. Probar la concurrencia

### 7.1 Reserva simultánea del mismo turno (con y sin protección)
```powershell
python pruebas/concurrencia.py 6 800
```
6 pacientes reservan a la vez una franja de 3 cupos:
- **Sin protección**: 6 reservas en 3 cupos y el contador queda mal (sobre-reserva y actualización perdida).
- **Con protección** (`UPDLOCK, HOLDLOCK` en el procedimiento): 3 aceptadas y 3 rechazadas con "La franja ya no tiene cupos disponibles".

Al final borra sus citas de prueba. Necesita `az login` y tu IP en el firewall de Azure SQL (sección 2.3).

### 7.2 Concurrencia en vivo desde el navegador
Dos personas (o dos pestañas en modo incógnito con Sofía y Pedro) eligen **el mismo último cupo** y presionan "Reservar" a la vez: una lo obtiene y la otra recibe "La franja ya no tiene cupos disponibles".

### 7.3 Concurrencia completa en la nube
```powershell
python pruebas/concurrencia_real.py
```
Varios usuarios a la vez: reservas, cobros, reembolsos, resultados, receta y SOAP, y al final verifica la réplica.

---

## 8. Replicación y servicios

### 8.1 Verificar la réplica
```powershell
python pruebas/verificar_replicacion.py
```
Compara tabla por tabla Azure SQL con Supabase (34 tablas) y las colecciones de MongoDB. **Desde tu PC, MongoDB Atlas rechaza la conexión** porque tu IP no está en su lista; esa parte se ve desde la VM o en el panel de Atlas.

Demo visual: crear algo en el sistema (por ejemplo, un descuento) → en unos segundos aparece en Supabase (Table Editor, esquema `lab`) y la acción en MongoDB (`auditoria`).

### 8.2 Servicio SOAP desde un cliente independiente
```powershell
pip install zeep
python clientes/soap_cliente.py https://labclinico-uta.duckdns.org/soap?wsdl CLAVE_SOAP SOL-2026-000001
```
`CLAVE_SOAP` es `SOAP_API_KEY` de `secretos/credenciales.env`. El WSDL se ve en `https://labclinico-uta.duckdns.org/soap?wsdl` (3 operaciones: ConsultarResultados, ConsultarEstadoSolicitud, ListarExamenes).

### 8.3 Pagos y correos
- Pago aprobado, rechazado (`4000 0000 0000 0002`) y reembolso: en el panel de Stripe (modo prueba) se ven el pago y el reembolso.
- Correos: en **Auditoría y correos** del administrador se ve cada correo con su estado (enviado, pendiente o fallido) y el ID de Mailjet.

---

## 9. Seguridad (para mostrar o explicar)
- HTTPS con Let's Encrypt; dominio DuckDNS.
- JWT con rol activo: un paciente no ve lo de otro (403); el laboratorio no ve recetas ni notas clínicas.
- Contraseñas con hash; bloqueo tras intentos fallidos; Nginx limita el login a 10 por minuto por IP.
- Secretos solo en `.env` fuera del repositorio; usuarios de base de datos con mínimo privilegio (las APIs escriben solo por procedimientos).
- SSH de la VM2 solo desde las IP del equipo; Supabase con RLS de solo lectura.
- Validación en la API de todo dato: sin emojis, cédula con dígito verificador, rangos de fechas, valores de resultados posibles, alergias al recetar.

Prueba automática:
```powershell
python pruebas/seguridad.py
```

---

## 10. Pruebas automáticas (evidencia rápida)
```powershell
pip install requests reportlab pyodbc "psycopg[binary]" pymongo
python pruebas/exploratoria_roles.py
python pruebas/flujo_revision_2011.py
python pruebas/flujo_laboratorio_externo.py
python pruebas/flujo_consulta.py
python pruebas/base_conocimiento.py
```
| Prueba | Qué demuestra | Último resultado |
|---|---|---|
| `exploratoria_roles.py` | Permisos de 72 endpoints por rol, datos ajenos, ~450 entradas inválidas, 34 casos límite | 63/63 |
| `flujo_revision_2011.py` | Sucursales, descuentos, consulta, control, cancelación con devolución, horario, notificaciones | 26/26 |
| `flujo_laboratorio_externo.py` | Laboratorio no registrado y lectura de PDF en distintos formatos | 20/20 |
| `flujo_consulta.py` | Consulta médica, control, ventanilla, correos | 25/25 |
| `seguridad.py` | Acceso y roles | 17/17 |
| `base_conocimiento.py` | Reglas diagnósticas y su réplica | 18/18 |

---

## 11. Al terminar: apagar todo
```powershell
az vm deallocate -g AD-2026_GRUPO -n ad-2026 --no-wait
az vm deallocate -g AD-2026_GRUPO -n lab-vm2 --no-wait
az vm list -d -g AD-2026_GRUPO --query "[].{vm:name, estado:powerState}" -o table
```
Deben quedar en `VM deallocated` (sin costo de cómputo). Si quedaron reglas de prueba de caída:
```powershell
az network nsg rule delete -g AD-2026_GRUPO --nsg-name ad-2026-nsg -n Prueba-caida-azure-sql
az network nsg rule delete -g AD-2026_GRUPO --nsg-name lab-vm2-nsg -n Prueba-caida-azure-sql
```

---

## 12. Si algo falla durante la presentación
| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| La primera carga tarda o da error de conexión | Azure SQL serverless se estaba despertando | Esperar 30 s y recargar |
| `/health` no responde | Las VM están apagadas o arrancando | `az vm list -d ...` y esperar `VM running` |
| SSH a la VM2 "Connection timed out" | Cambió tu IP | Sección 2.3 |
| Un script dice "Client with IP address … is not allowed" | Tu IP no está en el firewall de Azure SQL | Sección 2.3 |
| MongoDB "SSL handshake failed" desde la PC | Atlas no permite tu IP | Mostrar la réplica desde la VM o el panel de Atlas |
| El navegador muestra una versión vieja | Caché | Ctrl + F5 |
| Login responde 429 | Límite de 10 intentos por minuto (protección) | Esperar un minuto |
