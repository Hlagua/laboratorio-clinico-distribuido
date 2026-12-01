# Bitácora del proyecto — Plataforma distribuida de laboratorio clínico

Memoria viva del proyecto: qué se hizo, qué falta, qué se cambió (en el código, en las VM y en la nube) y **por qué** se tomó cada decisión. Se actualiza al cerrar cada bloque de trabajo. La entrada más reciente va al final de la sección 5.

---

## 1. Estado actual (resumen)

| Fase del enunciado | Estado | Dónde |
|---|---|---|
| I. Análisis de requerimientos | ✅ Documento listo | `docs/01-analisis-requerimientos.md` |
| II. Base de datos (Azure SQL) | ✅ Desplegada en Azure SQL (`laboratorio`) | `database/azure-sql/` |
| III. Replicación (Supabase + MongoDB) | ✅ Corriendo en las 2 VM con líder y relevo automático (unos 38 s) | `sync-worker/`, `database/supabase/`, `database/mongodb/` |
| IV. Aplicaciones cliente (Flutter, Angular) | ✅ Publicadas: portal en `/` y sistema transaccional en `/admin/` | `web-admin/`, `portal-pacientes/` |
| V. APIs Flask y arquitectura distribuida | ✅ Desplegadas en la nube (api1–api4) | `api/`, `infra/` |
| VI. Control de concurrencia | ✅ Probado en BD y vía API | `sp_reservar_cita`, `docs/02` |
| VII. Servicios SOA, REST y SOAP | ✅ Listo, con cliente SOAP | `api/app/servicios/`, `clientes/` |
| VIII. Servicios externos (Mailjet, Stripe) | ✅ Correo real enviado · ✅ webhook de Stripe registrado · ⏳ falta un pago completo desde Checkout | `notificaciones.py`, `pagos.py` |
| IX. Seguridad y despliegue | ✅ DuckDNS + HTTPS real + Load Balancer + roles + limitador | `infra/` |
| X. Pruebas experimentales | ✅ Las 10 pruebas en la nube con evidencias | `docs/05-pruebas-experimentales.md`, `pruebas/` |
| Extra: base de conocimientos para diagnósticos | ✅ Desplegada en la nube; 18/18 pruebas | `docs/06-base-conocimiento.md`, `07_base_conocimiento.sql`, `conocimiento.py` |

## 2. Infraestructura

| Recurso | Dato | Notas |
|---|---|---|
| VM1 | `azureuser@68.211.136.29` (hostname `ad-2026`, IP privada 172.16.0.4/24) | Ubuntu 24.04, 2 CPU, 3.8 GB. Tiene Apache, MariaDB, WordPress y Netdata de la Unidad 2 (`henry-ad.duckdns.org`) **que no se tocan**. `ufw` activo. ✅ Docker 29.9.3 instalado; imágenes `laboratorio-api:1` y `laboratorio-sync:1` construidas en `/opt/laboratorio`. |
| VM2 | `azureuser@68.211.73.83` (**`lab-vm2`**, IP privada 172.16.0.5) | Creada el 2026-11-04 en **la misma red virtual que VM1**. B2als_v2 **normal (no Spot)**, Ubuntu 24.04, Trusted Launch, zona 1, Premium SSD de 30 GB. NSG propio `lab-vm2-nsg`: SSH solo desde la IP del equipo (192.188.46.70). ✅ Docker e imágenes en `/opt/laboratorio`. |
| ~~VM de Pedro~~ | `azureuser@68.211.136.42` (otra suscripción, `3ccb4eeb…`) | **Ya no se usa** (B1). No se le instaló nada. Pendiente: que Pedro quite la clave SSH temporal de su `~/.ssh/authorized_keys`. |
| Suscripción | Azure for Students `0f3feb79…6677`, grupo `ad-2026_grupo`, red `vnet-chilecentral-1` (172.16.0.0/16), subred `snet-chilecentral-1` | Azure CLI 2.92.0 instalado en el PC de Henry; él inicia sesión con `az login`. |
| Acceso SSH a las VM | Clave `~/.ssh/lab_clinico_vms` (en el PC de Henry) | Para revocarla, borrar la clave del proyecto de `~/.ssh/authorized_keys` en cada VM. |
| Carpeta del proyecto en las VM | `/opt/laboratorio/` | Todo lo nuevo vive aquí. |
| Puertos del proyecto en las VM | 8080 (HTTP y sonda de salud), 8443 (HTTPS) | Los puertos 80 y 443 siguen siendo de Apache. |
| Azure Load Balancer | ✅ `lab-lb` (Standard), IP `lab-lb-ip` **57.156.39.137** (zonas 1–3), DNS `labclinico-henry.chilecentral.cloudapp.azure.com`; reglas 443→8443 y 80→8080; sonda HTTP 8080 `/health` cada 5 s (2 fallos) | Cuesta unos 0,025 USD/h mientras exista (más la IP). |
| Dominio del proyecto | ✅ **`labclinico-uta.duckdns.org`** → 57.156.39.137 (balanceador). Certificado Let's Encrypt para este dominio y para el de Azure (`labclinico-henry.chilecentral.cloudapp.azure.com`, de respaldo); vence 2027-02-03 | El token de DuckDNS está solo en `secretos/`. No hace falta cron: la IP del balanceador es fija. `henry-ad` (Unidad 2) no se tocó. |
| Azure SQL | Servidor `ad-2026-henry` · ✅ base **`laboratorio`** (GP Serverless Gen5 2 vCore, **oferta gratuita**: `useFreeLimit=true`; si se agota, se pausa, no cobra) con los scripts 01–04 y 06 ejecutados. Usuarios `app_api` y `app_sync` verificados. Firewall: reglas nuevas `lab-vm1` y `lab-vm2`. | La base `AppDistribuidas_2026_DB` de la Unidad 2 no se toca. Los scripts se ejecutan con `database/ejecutar_azure_sql.py` (token Entra, sin contraseña de admin). |
| Supabase | Proyecto `ad_proyecto` (ref `pdumrkfxcodrzrbcpqed`, AWS us-east-1), PostgreSQL 17.11 · ✅ esquema `lab` (24 tablas con RLS) y roles `lab_sync` (escritura) y `lab_lectura` (solo lectura) verificados | Conexión por el session pooler (puerto 5432); el usuario lleva el sufijo `.pdumrkfxcodrzrbcpqed`. |
| MongoDB Atlas | Proyecto `adProyecto`, cluster **`adMongo`** (`admongo.se5kpuq.mongodb.net`, MongoDB 8.0.37) · ✅ base `laboratorio` con 7 colecciones | Network Access: VM1, VM2 y el PC del equipo. Trae `sample_mflix` (datos de ejemplo de Atlas), que no se toca. |
| Mailjet | ✅ claves verificadas; remitente `henrylagua1@gmail.com` activo | Las claves están en `api/.env`, que no se sube al repositorio. |
| Stripe | ✅ Modo prueba · webhook `we_1UYTMhDBMsAArlFhxRWbnFes` → `https://labclinico-uta.duckdns.org/api/pagos/webhook` | Falta un pago con tarjeta hecho por una persona en Checkout. |

## 3. Reglas acordadas

1. **En las VM solo se agregan cosas nuevas.** No se detiene ni se edita Apache, MariaDB, WordPress, PHP, los crontabs existentes, `/etc/letsencrypt`, el hostname ni las reglas NSG existentes. Tampoco se ejecuta `apt upgrade` ni se reinician las VM.
2. **Las credenciales nunca se suben al repositorio ni se comparten en texto plano.** Viven solo en los archivos `.env` (permisos 600), que `.gitignore` excluye.
3. **Las acciones en las VM o en la nube se planifican y se aprueban antes de ejecutarse.**
4. **Todos los datos clínicos son ficticios.**

## 4. Decisiones y su justificación

| # | Decisión | Por qué | Alternativas descartadas |
|---|---|---|---|
| D1 | **Change Tracking + sincronizador propio en Python** para replicar hacia Supabase y MongoDB | Funciona en cualquier nivel de Azure SQL, detecta los DELETE y, si el sincronizador se apaga, al volver se pone al día solo (retención de 14 días). Responde a lo que pidió el ingeniero. | CDC (exige S3 o vCore, más costoso), Debezium/Kafka (demasiado pesado), polling por `updated_at` (no ve los borrados), triggers + outbox (más código que mantener) |
| D2 | **Una persona, una cuenta, varios roles** (`persona` → `usuario` → `usuario_rol`, con perfiles `paciente`, `medico` y `laboratorista`) | El ingeniero indicó que un médico también puede ser paciente. Se valida el conflicto de interés: nadie se trata ni registra resultados a sí mismo. | Una tabla por tipo de usuario con cuentas separadas |
| D3 | Se conservan las tablas `permiso` y `rol_permiso` | El enunciado pide explícitamente "usuarios, roles y permisos". | Quitarlas por simplicidad |
| D4 | **Stripe** como pasarela (modo prueba) | Permite reembolsos totales y parciales, tiene tarjetas de prueba para simular rechazos, y Stripe CLI permite probar los webhooks. Ecuador no permite **activar** cuentas reales, pero el modo prueba no requiere activación. | PayPal Sandbox (simular rechazos es más engorroso) |
| D5 | **Mailjet** para los correos | Elección del equipo; el enunciado acepta "Brevo u otro equivalente". | Brevo |
| D6 | Los correos se encolan en la tabla `notificacion` y un hilo los envía | Si Mailjet falla, la operación de negocio no se pierde y se reintenta hasta 5 veces. Varias instancias pueden enviar sin duplicar gracias a `UPDLOCK + READPAST`. | Enviar el correo dentro de la petición |
| D7 | **Circuit breaker** en las APIs: si Azure SQL falla, las lecturas pasan a Supabase y las escrituras responden 503 | Es lo que pide la Fase III/V: seguir consultando en contingencia, en solo lectura. Supabase usa un rol `lab_lectura` que es de solo lectura incluso a nivel de PostgreSQL. | Conmutación manual |
| D8 | Concurrencia con `UPDLOCK/HOLDLOCK`, `CHECK (ocupados <= capacidad)` e índice único filtrado | Probado: sin protección quedan 4 citas en una franja de 3; con protección, la tercera se rechaza. | Solo validar en la aplicación |
| D9 | SOAP escrito a mano (WSDL + `defusedxml`) en lugar de spyne | Spyne da problemas con Python 3.12. El WSDL propio queda claro para la defensa y `defusedxml` bloquea ataques XXE. Se validó con el cliente zeep en modo estricto. | spyne |
| D10 | **Nginx del proyecto en 8080/8443 y el Load Balancer traduce 443→8443** | Respeta la regla 1: Apache sigue en 80/443 sin tocarse y el usuario final igual entra por `https://dominio` (puerto 443 del balanceador). | Detener Apache para liberar 80/443 (descartado por el equipo) |
| D11 | Certificado Let's Encrypt por **DNS-01 de DuckDNS**, guardado en `/opt/laboratorio/letsencrypt` | El balanceador puede enviar la validación HTTP a cualquiera de las VM; DNS-01 no depende de eso. La carpeta aislada no se mezcla con `/etc/letsencrypt`. | HTTP-01, o guardar en `/etc/letsencrypt` |
| D12 | El sincronizador corre en ambas VM, pero solo una es líder (`sp_getapplock`) | Si cae una VM, la otra toma el relevo sin intervención. | Una sola instancia, que sería un punto único de falla |
| D13 | Se copia en `resultado_valor` el rango de referencia vigente, y en `solicitud_detalle` el precio | El histórico no debe cambiar si cambia el catálogo (mejora adoptada en revisión técnica). | Leer siempre del catálogo |
| D14 | Docker se instala desde el repositorio oficial de Docker (`download.docker.com`) | Es la versión con `docker compose` v2 y `buildx`. Solo agrega paquetes; no se actualiza ningún paquete existente. | `docker.io` de Ubuntu (versión más antigua) |
| D15 | Las contraseñas internas (usuarios de base, JWT, clave SOAP) se generan al azar en `secretos/credenciales.env` | Evita contraseñas débiles o repetidas. El equipo solo llena las cuentas externas. | Que el equipo invente cada contraseña |
| D16 | La VM2 se crea **nueva, en la suscripción de Henry, dentro de la red de VM1** y la VM de Pedro deja de usarse | Resuelve B1: el Load Balancer exige que las VM estén en la misma red virtual (y por lo tanto en la misma suscripción). | Traffic Manager o Front Door (la rúbrica pide Azure Load Balancer); peering (no sirve para el backend pool) |
| D17 | La VM2 es de prioridad **normal (no Spot)** | La cuota Spot de la suscripción es de 3 vCPU y VM1 ya usa 2. Cuesta unos 2,3 USD más al mes con 6 h diarias, y además garantiza que al menos una VM no sea desalojada durante la presentación (mitiga R1). | Pedir más cuota Spot (trámite incierto) |
| D18 | Base `laboratorio` en el servidor Azure SQL existente con la **oferta gratuita** (100 000 s vCore al mes, 32 GB) y pausa automática al agotarse | Costo cero, y la pausa evita cargos inesperados. Se reutiliza el servidor de la Unidad 2 sin tocar su base. | Nivel Basic (unos 5 USD al mes); un servidor nuevo |
| D19 | Certificado autofirmado provisional hasta tener el dominio DuckDNS | Nginx necesita un certificado para levantar el puerto 8443 y permite probar todo ya. El script no sobrescribe un certificado real. | Esperar al dominio para desplegar |
| D20 | Imagen compartida por las 2 APIs de cada VM (`image: laboratorio-api:1`) | Una sola construcción, menos disco y versiones idénticas en ambas instancias. | Construir una imagen por servicio |
| D21 | Base de datos en la misma región que las VM: **intentado, no aplicado** | Azure no ofrece la base gratuita en Chile Central (`ProvisioningDisabled`). Se creó el servidor vacío `lab-sql-chile-henry` (sin costo) por si se decide pagar el nivel Basic (unos 5 USD al mes). | Mantener Suiza Norte con un pool de conexiones (D22) |
| D22 | **Pool de conexiones** a Azure SQL en cada API (máx. 8 por proceso, se valida tras 60 s ociosa, se descarta a los 600 s, un reintento en lecturas, sin reintento en escrituras) y timeout de conexión de 8 s | Abrir una conexión a Suiza cuesta 2–3 s; con el timeout de 3 s había falsas caídas. El tiempo por petición bajó de ~3,4 s a ~1,1 s. | Una conexión por petición |
| D23 | Nginx con `resolve` y el resolver de Docker en el `upstream` | Sin esto guardaba las IP del arranque y, tras recrear contenedores, enviaba tráfico a IP muertas (502 en la prueba de caída). | Reiniciar Nginx en cada despliegue |
| D24 | Certificado por **HTTP-01 con reto compartido** entre VM (si el archivo no está en una VM, Nginx lo pide a la otra por la red privada, una sola vez) | Funciona detrás del balanceador sin depender del token de DuckDNS y sirve para cualquier dominio que apunte al balanceador. | DNS-01 de DuckDNS (DuckDNS no funcionaba) |
| D25 | Dominio provisional con la **etiqueta DNS de Azure** en la IP del balanceador | Gratuito e inmediato; permitió el certificado real, el webhook de Stripe y las pruebas mientras DuckDNS no funciona. | Esperar a DuckDNS |
| D26 | La caída de Azure SQL se simula con una **regla NSG temporal de salida** más `KILL` de sesiones | Los cambios del firewall de Azure SQL tardan hasta 5 min; el NSG actúa en segundos y se revierte sin tocar nada existente. | Quitar las reglas del firewall de Azure SQL |
| D27 | Nginx responde **429** cuando se supera el límite de login, y la prueba de carga reutiliza tokens | 429 es el código correcto para un límite de peticiones; el login con bcrypt está protegido a propósito contra fuerza bruta. | 503 (el código por defecto) |
| D28 | El portal Flutter se compila con **CanvasKit servido desde el propio dominio** (`--no-web-resources-cdn`) | Desde el CDN de Google el motor no llegaba y la página quedaba en blanco. Además elimina una dependencia externa. | CDN de gstatic (valor por defecto) |
| D29 | **DuckDNS como dominio principal** y el dominio de Azure como respaldo en el mismo certificado | Cumple la rúbrica (DuckDNS) sin perder un acceso alternativo. Con HTTP-01 no se necesita el token de DuckDNS para renovar. | Solo uno de los dos |
| D30 | Sin `X-Rol-Activo`, la API usa el rol de **menor privilegio** permitido | Es lo más seguro para una persona multirrol; los clientes envían siempre el rol activo. | Usar el rol de mayor privilegio |
| D31 | Repositorio **público** en GitHub sin credenciales ni el enunciado del docente | El equipo necesita ver las investigaciones, decisiones y evidencias. Los secretos viven solo en `secretos/` y en los `.env` (excluidos); antes de publicar se escanearon los 155 archivos buscando cada valor real de credencial y patrones de claves. El PDF del enunciado es material del curso. | Repositorio privado |
| D32 | Base de conocimientos como **sistema experto basado en reglas**, sin IA | Lo pidió el equipo ("sin lo de la IA"). Las reglas son explicables (cada sugerencia muestra el valor que la disparó), deterministas y comprobables; no cuestan por consulta y no sacan datos clínicos de la plataforma. | Modelo de lenguaje o modelo entrenado |
| D33 | El sistema **sugiere** y el médico decide; la precisión se mide con sus respuestas | Responsabilidad clínica del médico. Aceptar enlaza el tratamiento y descartar exige un motivo; aceptadas / respondidas da la precisión de cada regla, para afinarla o desactivarla. | Diagnóstico automático |
| D34 | Reglas, diagnósticos y sugerencias en **Azure SQL** (replicados a Supabase); guías clínicas en **MongoDB** | Las reglas son relacionales y transaccionales (FK al parámetro del examen y a la solicitud), y en contingencia se siguen leyendo. Las guías son documentos de estructura libre. | Todo en Mongo; todo en SQL |
| D35 | Al agregar tablas a la réplica, **forzar una carga completa** (borrar `sync_estado`) | El sincronizador guarda una sola versión por destino. Si ya pasó la versión en que se cargaron las tablas nuevas, no las ve como cambios. La carga completa es idempotente (upserts) y tardó unos 35 s. | Versión por tabla (cambio mayor en el sincronizador) |
| D36 | La **agenda** es de turnos de toma de muestras: solo la ven el laboratorio y la administración | La cita reserva un cupo en el laboratorio; no es una consulta médica. Al médico le aparecía igual que al laboratorista y confundía. El médico trabaja con solicitudes, resultados y tratamientos. | Agenda por médico (exigiría citas médicas, que el sistema no tiene) |
| D37 | La cita se paga **a través de su solicitud** de exámenes, no con un pago aparte | El precio depende de los exámenes elegidos. El portal ofrece "Elegir exámenes y pagar" en cada cita pendiente; al pedir exámenes se puede vincular una cita pendiente; al pagar, la cita queda confirmada. | Cobrar la cita por separado |
| D38 | **Paginación en el servidor**, opcional (`?pagina`) y con `OFFSET … FETCH` estándar | Las listas (auditoría, usuarios, pagos, solicitudes, correos, pacientes) crecen sin límite. Paginar en la base evita traer miles de filas. Sin `?pagina` la respuesta es la de antes (compatibilidad), y la misma SQL sirve en Azure SQL y en Supabase. | Paginar en el navegador (trae todo igual) |
| D39 | **Un solo login** para toda la plataforma (`/ingresar`), con elección de rol | Antes había dos logins: el del portal y `/admin/login`. Ahora todos entran por `/ingresar` y van a su portal según el rol; con varios roles se elige en un diálogo. Los dos frontends comparten el origen, así que la sesión se pasa por `sessionStorage`. Desde cualquier portal se puede **cambiar de rol** sin volver a ingresar. Solo el paciente puede crear su cuenta; al personal lo crea el administrador. | Unir los dos frontends en uno (reescribir Flutter o Angular) |
| D40 | **Color por rol**: paciente verde, médico azul, laboratorista morado, administrador gris pizarra | Evita trabajar con el rol equivocado. Se redefine la paleta con una clase `.rol-*` sobre el marco, sin tocar cada pantalla. | Solo un letrero con el rol |
| D41 | **Precios con IVA incluido** y desglose al final (subtotal, IVA, total). Factura en PDF y XML con la estructura del SRI | No cambia lo que se cobra ni el esquema de la base. Se muestra lo que se compra antes de pagar y se entrega la factura por correo. | Sumar el IVA encima del precio, lo que cambia todos los totales y el procedimiento `sp_crear_solicitud` |
| D42 | Adjuntos del correo **generados al enviar**, buscando la solicitud por el código del asunto | No hace falta una columna nueva en `notificacion`, que también se replica a Supabase. Si el documento falla, el correo sale igual. | Columna `solicitud_id` en `notificacion` (cambio de esquema en las 2 bases) |
| D43 | **Receta sugerida por la base de conocimientos**, editable por el médico. Vademécum en Azure SQL (`medicamento`, `diagnostico_medicamento`) | Recetar parte de lo que ya sugieren las reglas (diagnóstico → medicamentos → indicaciones). Se guarda la receta del médico y si modificó la sugerencia, lo que permite medir cuánto se usa. Formato habitual: receta a la izquierda, indicaciones a la derecha. | Vademécum en MongoDB (no se replica a Supabase ni tiene integridad referencial con la receta); autocompletar con IA |
| D44 | **Consulta médica con cobro por Stripe** (`solicitud_examen.tipo = 'CONSULTA'` con el ítem `CONS-MED` del catálogo, inactivo, USD 25,00) | Permite que el paciente reserve y pague una consulta con un médico sin elegir exámenes (no sabe cuáles necesita). Al estar inactivo `CONS-MED`, no se mezcla con los exámenes de laboratorio y reutiliza todo el circuito de pago, webhook y facturación. | Tabla de cobros separada para consultas |
| D45 | **Agenda por médico** (`franja_horaria.medico_id`, NULL = laboratorio) y **control agendado por el médico** (`origen = 'MEDICO'`, vence 2 h antes de la hora) | Separa los turnos del laboratorio de los turnos de cada médico. Revierte en parte D36: el médico ahora ve la agenda, pero únicamente con **sus** consultas. La cita de control la agenda el médico desde la consulta y el paciente tiene hasta 2 h antes para pagarla. | Una sola agenda compartida; vencimiento de 30 min también para el control |
| D46 | **Cobro en ventanilla solo por la pasarela (Stripe Checkout)**, con QR para el celular o pago en pantalla, y datos de factura en el pago (`pago.factura_*` o consumidor final `9999999999999`) | Resuelve el cobro de pacientes de ventanilla sin cuenta y permite facturar a un tercero (RUC/cédula o consumidor final código 07). Se quitó del portal el botón de transferencia manual para que todo cobro de usuario pase por la pasarela. | Pago en efectivo sin pasarela; datos de factura solo en el perfil del paciente |
| D47 | **Reglas operativas de citas y usuarios**: el paciente no cancela una cita pagada (409); la cita pasa a `ATENDIDA` al tomar la muestra o finalizar la consulta; el administrador restablece claves | Evita que una cita pagada quede cancelada sin gestión de reembolso, da uso real al estado `ATENDIDA` del modelo y permite recuperar el acceso de cualquier usuario desde administración. | Cancelación libre de citas confirmadas; estado `ATENDIDA` manual |
| D48 | **La cita de control es gratis**: queda confirmada al agendarla, sin cobro (`10_control_gratis.sql`) | Decisión del equipo: el control para ver los resultados está incluido en la consulta. El paciente puede cancelarlo porque no tiene pago. | Cobrar el control como una consulta nueva |
| D49 | **Tratamientos y recetas solo para el médico y el paciente** | Son datos clínicos. El laboratorio y la administración ven los datos del paciente y sus exámenes, no sus tratamientos ni recetas (403 en la API). La factura la ve el laboratorio solo si cobró en ventanilla. | Dejar que el personal vea todo |
| D50 | **El sistema del personal no se traba tras un despliegue** | Una pestaña abierta pedía archivos de la versión anterior; Nginx devolvía index.html en su lugar y la navegación fallaba sin aviso. Ahora un archivo inexistente da 404, `index.html` va sin caché y, si una sección no carga, la página se recarga sola en esa dirección. | Pedir al usuario que recargue |
| D51 | **Receta simple y unida al tratamiento** (`11_receta_simple.sql`) | El médico escribe cada medicamento en una línea (izquierda) y cómo tomarlo en las indicaciones (derecha); la dosis, la frecuencia y los días dejan de ser campos aparte. Guardar la receta registra (o actualiza) el tratamiento del paciente y le envía la receta por correo con el PDF; en el portal la ve desde "Tratamientos". | Campos separados de dosis, frecuencia y días (repetían lo que va en las indicaciones) |
| D52 | **Se entra con el rol más alto** (administrador > médico > laboratorista > paciente), sin preguntar | Pedido del equipo: el diálogo al ingresar estorbaba. El cambio de rol sigue disponible después ("Cambiar de rol"). | Preguntar el rol en cada ingreso |
| D53 | **Sin emojis en ningún campo y correo con caracteres simples** | Se quitan al escribir (portal y sistema del personal) y la API los rechaza (422) en cualquier texto, así no entran por otra vía. El correo solo admite letras sin tilde, números y . _ % + - (antes un emoji al final se aceptaba). | Validar solo en el navegador |
| D54 | **Cada médico arma su horario**: días de la semana y bloques con su propia duración (p. ej. mañana cada 30 min, tarde cada 60) | La agenda se genera desde "Mi horario" (o el administrador por cualquier médico); no se pisan turnos existentes y se pueden quitar los libres. El paciente puede **reagendar** su cita a otro horario libre del mismo tipo y médico, hasta 30 días, sin perder el pago. | Duración fija para todos |
| D55 | **Centro de notificaciones** en los dos portales con los mismos avisos que se envían por correo | El usuario ve sus avisos (pagos, resultados, recetas, citas) aunque no revise el correo; los "nuevos" se marcan en el navegador, sin columna nueva en la base. | Solo correo |
| D56 | **Varios laboratorios** (el administrador los crea) y **resultado externo en PDF guardado en MongoDB** | Supabase es réplica de solo lectura; MongoDB es la parte documental, por eso ahí van los PDF. El paciente o el médico eligen otro laboratorio (no se cobra aquí); se sube el PDF, el sistema lee los valores (`pypdf`) y el laboratorista los registra; el médico los ve como cualquier resultado. | Guardar el PDF en Azure SQL (se replicaría a Supabase sin necesidad) |
| D57 | **Login con fotos**: galería a la izquierda (escritorio) o franja arriba (celular), formulario a la derecha | Pedido del equipo, a la manera de los portales de salud. Tres fotos de uso libre de Unsplash (tubos, médico con paciente, microscopio), optimizadas (~150 KB c/u), que rotan cada 6 s con un mensaje cada una. Nginx revalida los archivos del portal en cada carga (`Cache-Control: no-cache`): Flutter no versiona el nombre de sus archivos y el navegador mostraba íconos viejos. | Imágenes de otra marca (derechos) o ilustraciones dibujadas |
| D58 | **Página de inicio con fotos**: carrusel a todo lo ancho, servicios con foto, cómo funciona en 4 pasos, catálogo con buscador y filtro por área, datos de atención y pie | La portada era solo texto y una lista de tarjetas. Se reutilizan las tres fotos de Unsplash del login (sin peso extra de descarga). El catálogo se puede filtrar sin llamar otra vez a la API. En el celular la barra superior deja solo "Ingresar" (crear cuenta queda en "Reservar una cita"). | Plantilla con más fotos (más peso) o una portada estática fuera de Flutter |
| D59 | **Sucursales**: los laboratorios propios son sucursales con ubicación; cada turno de toma de muestras y cada laboratorista pertenecen a una | Pedido del equipo: elegir sucursal al pedir exámenes y que el laboratorista vea la agenda de su sucursal. Los laboratoristas quedan "en general" (sin áreas por examen). El índice único de franjas pasa a (fecha, hora, médico, sucursal). | Áreas por tipo de examen con horario propio (descartado por el equipo) |
| D60 | **Fecha y hora en un calendario** (solo los días con horarios libres, hasta 90 días) para reservar, pedir exámenes y reagendar | Antes eran botones con muchas fechas y reagendar llegaba a 30 días. `/api/citas/dias-libres` marca el calendario y luego se muestran las horas de ese día. | Lista de fechas en botones |
| D61 | **Cancelar una cita pagada**: con 24 h o más de anticipación se devuelve el 80 % por Stripe; con menos, solo se reagenda. El administrador devuelve el 100 % | Decisión del equipo. El paciente ve antes cuánto se le devuelve (`GET /api/citas/<id>/cancelacion`). Reembolso con la misma función del administrador (`reembolsar_pago`). | Prohibir cancelar (antes) o devolver todo siempre |
| D62 | **El control que agenda el médico se cobra** como una consulta (revierte D48) | Decisión del equipo del 20-11. Se paga hasta 2 h antes; si no, el sincronizador lo cancela. El control guarda de qué consulta sale (`cita_origen_id`). | Control gratis |
| D63 | **Nota de la consulta y receta sin exámenes**: motivo, molestias, examen físico y diagnóstico (`consulta_nota`); la receta puede ir sobre el cobro de la propia consulta | En una primera consulta (por ejemplo, una gripe) el médico no tenía dónde anotar ni cómo recetar sin ordenar exámenes. La receta sigue creando el tratamiento; además hay tratamiento sin medicamentos. | Receta solo sobre exámenes con resultados |
| D64 | **En la consulta, primero los exámenes de esa consulta** (`consulta_cita_id`) y los anteriores aparte; el PDF se abre en otra pestaña y "Abrir" vuelve a la consulta | Un paciente con muchos exámenes "hace ruido" al médico. El detalle acepta `?volver=/consulta/<id>` (solo rutas de consulta). | Mostrar todo el historial junto |
| D65 | **Notificaciones con enlace y por rol**: cada aviso lleva a su solicitud o a las citas; quien tiene dos roles ve solo los del rol con que entró | El rol y el enlace se deducen del tipo y del código de la solicitud del asunto, sin cambiar la tabla (que también se replica a MongoDB). | Columna de rol y de enlace en `notificacion` |
| D66 | **Descuentos** por sucursal, examen y fechas (gana el mayor); **titular de la tarjeta** validado antes de Stripe; **submenús** en el sistema del personal y **base de conocimientos solo del administrador**, en pestañas | Pedidos del equipo. La página de tarjeta es de Stripe y no deja validar el nombre: se pide antes (solo letras, un espacio entre palabras) y se guarda con el pago. Las escrituras nuevas van por procedimientos (app_api no tiene UPDATE directo). | Formulario de tarjeta propio con Stripe Elements |
| D67 | **Laboratorio que no está en la lista**: opción "Otro laboratorio" donde el paciente escribe el nombre y la ciudad (`solicitud_examen.laboratorio_otro`); **lector de PDF** por líneas, con alias, sin rangos ni nombres parecidos y con conversión de unidades | Prueba del 29-11: el paciente que se hacía los exámenes en un laboratorio no registrado tenía que elegir otro de la lista, y el lector tomaba el rango de referencia (70 en vez de 126), "Hemoglobina corpuscular media" por Hemoglobina, no reconocía HGB/GLU/TG, tomaba mmol/L como mg/dL y leía mal el color de la orina. El laboratorio genérico no se lista; el laboratorista sigue revisando la propuesta antes de registrarla. | Que el paciente cree laboratorios (quedaría el catálogo lleno de duplicados) |
| D68 | **Autocompletar por cédula** (base propia y catastro del SRI) **con acceso controlado**: el personal ve los datos de la base; sin sesión o como paciente, solo lo público del SRI | El endpoint original era público y devolvía fecha de nacimiento, teléfono, correo y dirección de cualquier persona registrada. Se valida el dígito verificador antes de ir al SRI, se guardan las respuestas 1 h y hay límite de consultas por IP. | Exigir sesión para todo (el registro del paciente no podría autocompletar) |
| D69 | **Interfaz del personal según heurísticas de usabilidad**: formularios de crear en modales, mensajes en tarjetas visibles, buscador (5 coincidencias) en lugar de combos largos, validación al tipear (cédula y teléfono solo dígitos, máximo de caracteres en todo campo, sin emojis), paginación de turnos y aviso al laboratorio cuando llega un PDF externo | Revisión del equipo del 29-11: era incómodo bajar hasta el formulario, el error salía arriba del todo y los combos tapaban el formulario. Visibilidad del estado, prevención de errores, reconocer antes que recordar y control del usuario (Escape, cerrar, cancelar). | Rediseñar cada página por separado |
| D70 | **Correcciones de la auditoría QA integral** (29-11): resultados solo con valores posibles, filtros de fecha en hora de Ecuador, autocompletado que se borra si cambia la cédula, PDF que se abren sin bloqueo, edad máxima de 120 años y ajustes visuales y de usabilidad en el portal y el sistema del personal | La auditoría encontró 10 fallos: un resultado "120abc" de glucosa se guardaba y se marcaba normal; la agenda no cambiaba de día al escribir la fecha; la auditoría salía vacía de noche (UTC); los nombres de otra persona quedaban al cambiar la cédula; los PDF del personal se bloqueaban como ventana emergente. | Validar solo en la pantalla (la API seguiría aceptando datos imposibles) |
| D71 | **Segunda auditoría QA**: control de alergias al recetar (por nombre y grupo, con confirmación expresa del médico), receta con diagnóstico y dosis válidas, PDF descargados con nombre, exámenes anulados sin formulario, consulta finalizada sin órdenes ni controles, tratamientos sin repetir, reembolso que valida el saldo, roles profesionales completos y regla de hipoglucemia | La auditoría encontró que a una paciente alérgica a la penicilina se le podía recetar amoxicilina sin aviso, recetas con "-5 tabletas" o "0 días", PDF que no se descargaban y órdenes sobre consultas cerradas. El control de alergias está en la API: no se salta desde la pantalla. | Solo un aviso visual en la pantalla |

## 5. Registro cronológico

### 2026-11-03 / 04 — Diseño y base de datos
- Se analizó el enunciado y se resolvieron las dudas: GitHub **no** es obligatorio (se pide el código fuente, no un repositorio); Stripe sí permite reembolsos.
- Se diseñó el modelo de datos (25 tablas) con soporte multirrol.
- Scripts de Azure SQL: esquema, Change Tracking, 15 procedimientos, datos de prueba, consultas de evidencia y usuarios de mínimo privilegio.
- Esquemas de Supabase (`lab`, con FK diferidas, RLS y roles `lab_sync` y `lab_lectura`) y de MongoDB (colecciones con validador).
- Sincronizador en Python, con prueba local completa (carga inicial, apagado y cambios, reencendido): **pasó**.
- La revisión técnica interna aportó las decisiones D1, D3 y D13 y la lectura en SNAPSHOT.
- Documentos de las fases I, II y III, y un diccionario de datos generado desde la base.

### 2026-11-04 — APIs
- APIs Flask con 7 servicios REST + SOAP, JWT multirrol, circuit breaker, Stripe, Mailjet, PDF (ReportLab) y QR.
- Se verificó con el documento de la Unidad 2 que las claves de Mailjet funcionan; se guardaron solo en `api/.env`.
- `docker-compose.yml` único para ambas VM, plantilla de Nginx y script del certificado.
- Prueba de integración local: **56/56**. Encontró y corrigió 4 errores: el webhook de Stripe v16, un choque de nombres de parámetros en `ejecutar_sp`, la generación de franjas que cruzaba la medianoche y el nombre de la cabecera SOAP en zeep.
- Se agregaron al SQL los procedimientos `sp_marcar_pago_expirado`, `sp_crear_usuario` y `sp_crear_tipo_examen`. `sp_confirmar_pago` ahora permite pasar de RECHAZADO a APROBADO cuando el paciente reintenta en la misma sesión.

### 2026-11-04 — Acceso a las VM y plan de despliegue
- Se creó la clave SSH dedicada y se autorizó en ambas VM; el acceso se verificó con `sudo` sin contraseña.
- Hallazgo: ambas VM son copias de la VM de la Unidad 2, con Apache ocupando 80 y 443.
- Se acordaron la regla 1 (solo agregar) y la decisión D10 (puertos 8080/8443 detrás del balanceador).

### 2026-11-04 — Bitácora, inventario de las VM y Docker en la VM1
- Se crea esta bitácora a pedido del equipo.
- **Fase 0 (inventario de solo lectura).** Hallazgos:
  - **B1 (bloqueante):** las dos VM tienen la misma IP privada `172.16.0.4/24`, por lo que están en **redes virtuales distintas**. La VM2 además tiene el certificado de `pedro-ad.duckdns.org`. Según la documentación de Microsoft, los miembros del backend pool del Azure Load Balancer deben estar en **la misma red virtual** que el balanceador ([backend pool management](https://learn.microsoft.com/en-us/Azure/load-balancer/backend-pool-management), [componentes](https://docs.azure.cn/en-us/load-balancer/components)). Con la topología actual no se pueden balancear ambas VM con un Azure Load Balancer.
  - En la VM1 `ufw` está activo. Docker publica sus puertos con sus propias reglas de iptables, que ufw no filtra; las reglas nuevas del NSG controlan el acceso a 8080 y 8443.
  - Las dos VM tienen libres los puertos 8080 y 8443, unos 3 GB de RAM disponibles y el cron de DuckDNS de la Unidad 2 (no se toca).
- `infra/docker-compose.yml` ahora publica 8080:80 y 8443:443, y los certificados quedan en `infra/letsencrypt/` (decisiones D10 y D11).
- **Fase 1 en la VM1:** Docker 29.9.3 y Compose v5.7.0 instalados; `azureuser` agregado al grupo `docker`. Después de instalar se verificó que Apache, MariaDB y Netdata siguen activos y que WordPress responde.
- **Fase 2 en la VM1:** proyecto copiado a `/opt/laboratorio` (sin ningún `.env`); imágenes construidas y verificadas (driver ODBC 18 presente, imports correctos).
  - Corrección: en el Dockerfile del sincronizador, el usuario `sync` ya existe en Debian; se renombró a `sincronizador`.
- Se creó `secretos/credenciales.env` (excluido del repositorio) con las contraseñas internas generadas y los campos para que el equipo llene las cuentas externas.

### 2026-11-04 — Suscripciones y costos
- Metadatos de Azure leídos desde dentro de las VM (servicio de metadatos, sin iniciar sesión en Azure):
  - **VM1:** suscripción `0f3feb79…6677`, Chile Central, `Standard_B2als_v2`, **Spot**, disco Premium SSD de 30 GB, grupo `ad-2026_grupo`.
  - **VM2:** suscripción `3ccb4eeb…f401`, distinta, con los mismos tamaño, región y prioridad Spot. Esto **confirma B1**: es de otra cuenta.
- **Riesgo R1:** las VM Spot pueden ser **desalojadas por Azure en cualquier momento**, por ejemplo durante la presentación. En Chile Central el precio normal de la B2als_v2 es solo un 30 % mayor (0,0526 frente a 0,0400 USD/h).
- Estimación con precios públicos de Azure (Chile Central):

| Recurso | USD/hora | 24/7 al mes | Nota |
|---|---|---|---|
| VM B2als_v2 Spot | 0,040 | 29,2 | Solo se cobra encendida |
| VM B2als_v2 normal | 0,0526 | 38,4 | |
| Disco Premium P4 (30 GB) | — | 7,1 | Se cobra aunque la VM esté apagada |
| IP pública Standard | 0,005 | 3,65 | Se cobra siempre |
| Azure Load Balancer Standard | 0,025 | 18,25 | Se cobra mientras exista |
| Azure SQL | — | 0 | Oferta gratuita (100 000 s vCore al mes) o Basic ≈ 5 |

- **Conclusión:** con 2 VM y el balanceador encendidos 24/7 se gastarían unos **100 USD al mes**, lo que no es viable. Apagando (desasignando) las VM cuando no se trabaja (unas 6 h al día) y creando el balanceador solo para las últimas 2 semanas, se gastarían unos **45–50 USD**, que sí es viable si queda saldo suficiente.

### 2026-11-04 — VM2 nueva en la red de VM1 (resuelve B1)
- Se instaló Azure CLI 2.92.0 en el PC (winget, MSI oficial de Microsoft) y Henry inició sesión con `az login` en su navegador.
- Revisión de solo lectura: la red `vnet-chilecentral-1` y el NSG `ad-2026-nsg` de VM1 (reglas 80, 443 y 22 abiertas a todos, no se tocan). Cuota en Chile Central: vCPU Spot 2/3, vCPU normales 0/6.
- La cuota Spot no alcanza para otra VM Spot, así que se decidió D17 (VM normal).
- Recursos **nuevos** creados en `ad-2026_grupo`, todos con la etiqueta `proyecto=laboratorio`:
  - NSG `lab-vm2-nsg`, con la regla `SSH-solo-equipo` (TCP 22 solo desde 192.188.46.70/32);
  - IP pública Standard estática `lab-vm2-ip` (68.211.73.83);
  - VM `lab-vm2` (172.16.0.5), con su NIC y el disco `lab-vm2-disco`.
- Verificado: SSH con la clave del proyecto, `sudo`, y **ping por la red privada hacia VM1 (172.16.0.4): OK**.
- En `lab-vm2`: Docker 29.9.3, el proyecto en `/opt/laboratorio` (sin `.env`) y las imágenes `laboratorio-api:1` y `laboratorio-sync:1` construidas.
- **B1 resuelto.**

### 2026-11-04 — Script de encendido/apagado
- `infra/vms.ps1` (`estado`, `apagar`, `encender`) usa Azure CLI. "Apagar" desasigna la VM para que no se cobre el cómputo.
- Ambas VM se desasignaron a pedido de Henry; estado verificado: `VM deallocated`. Las IP públicas se conservan porque son estáticas.

### 2026-11-05 — Credenciales y verificación
- Henry entregó las credenciales de Supabase, Stripe y el usuario de Atlas. Se guardaron solo en `secretos/credenciales.env`.
  - **Nota:** al terminar el proyecto conviene rotar las credenciales (contraseña de Supabase, usuario de Atlas y clave de Stripe).
- Azure SQL no necesita la contraseña de administrador: Henry es administrador Entra ID de `ad-2026-henry` y se usa el token de `az login`.
- Verificaciones de solo lectura:
  - **Supabase:** conexión OK por ambos poolers (PostgreSQL 17.11) y proyecto vacío.
  - **Stripe:** cuenta OK en modo prueba (país US, porque Ecuador no se puede activar; ver D4).

### 2026-11-05 — Bases en la nube y primera replicación real
- Atlas: Henry creó el cluster `adMongo` y permitió las IP de las 2 VM y del PC. Conexión verificada (MongoDB 8.0.37).
- **Azure SQL:** se creó la base **`laboratorio`** con la **oferta gratuita** (D18). Se agregó `database/ejecutar_azure_sql.py`, que ejecuta los scripts con el token Entra de `az login`. Scripts 01, 02, 03, 04 y 06 ejecutados sin errores.
- **Supabase:** se ejecutaron `01_esquema_replica.sql` y `02_roles.sql` con las contraseñas generadas: 24 tablas, RLS activo, y los roles `lab_sync` y `lab_lectura` entran por el pooler (este último en solo lectura).
- **Atlas:** se ejecutó `init_mongo.js` y la base `laboratorio` quedó con 7 colecciones.
- Reglas **nuevas** en el firewall de Azure SQL: `lab-vm1` (68.211.136.29) y `lab-vm2` (68.211.73.83). Las reglas existentes se mantienen.
- **Primera replicación real**, desde el PC y con el usuario `app_sync`:
  - Supabase recibió una carga completa de 248 filas, idéntica a Azure SQL.
  - Mongo recibió 41 eventos de auditoría, 8 notificaciones, 4 resultados y 6 pagos.
  - Versión de Change Tracking 52.
- **Observación R2:** la carga completa hacia Supabase tardó unos 35 s (unos 140 ms por fila, por la latencia hacia us-east-1). Los lotes incrementales son pequeños y no se ven afectados. Queda como mejora opcional agrupar los upserts.

### 2026-11-05 — Despliegue en las 2 VM
- **Encendido de VM2:** el primer intento falló con `ZonalAllocationFailed` (Azure no tenía capacidad de B2als_v2 en la zona 1 de Chile Central). El reintento funcionó. Ver riesgo R3.
- `infra/generar_env.py` genera, desde `secretos/credenciales.env`, los `.env` de despliegue en `secretos/despliegue/`: `api.env` (usuario `app_api`, Supabase `lab_lectura`), `sync.env` (`app_sync`, `lab_sync`, Atlas), `vm1.env` y `vm2.env`. En las VM quedan con permisos 600.
  - Las claves de Mailjet se movieron también a `secretos/credenciales.env`.
- `docker-compose.yml`: las dos APIs de cada VM comparten la imagen `laboratorio-api:1`, y el sincronizador usa `laboratorio-sync:1` (D20).
- Mientras no exista el dominio DuckDNS se usa un **certificado autofirmado provisional** (`infra/certificado_temporal.sh`, dominio `laboratorio.pendiente`) (D19).
- Reglas **nuevas** en los NSG: `Laboratorio-8080-8443` (prioridad 330, origen Internet) en `ad-2026-nsg` y en `lab-vm2-nsg`. Las reglas existentes no se tocaron.
- Páginas provisionales en `web/portal` y `web/admin`, hasta que estén Flutter y Angular.
- **Errores encontrados y corregidos:**
  1. Los `.env` generados en Windows tenían saltos de línea `

`, y el dominio llegaba a Linux con un `
` pegado, así que Nginx no encontraba el certificado. Se corrigió con `newline="
"` en `generar_env.py`.
  2. El sincronizador dejaba la sesión en aislamiento SNAPSHOT; en el ciclo siguiente, `sp_expirar_citas_pendientes` (que usa READPAST) fallaba, el líder perdía la conexión y el liderazgo saltaba de una VM a otra. Se corrigió restableciendo READ COMMITTED después de cada lote (`origen.py`). La prueba local no lo detectó porque ejecutaba un solo ciclo.
  3. El sincronizador en espera registraba "en_espera" cada 5 s. Ahora solo registra los cambios de rol (`lider` o `en_espera`).
- **Evidencias del despliegue:**
  - 8 peticiones a cada VM: `api1`/`api2` atienden en vm1 y `api3`/`api4` en vm2, con 2 peticiones cada una (Nginx reparte por turnos). Cabeceras `X-Instancia` y `X-VM`.
  - `/api/estado` en ambas VM: Azure SQL y Supabase disponibles, modo normal.
  - Un login hecho en VM2 (`api3`) genera auditoría en Azure SQL, y **se replica a MongoDB en unos 14 s** (sync_log: INCREMENTAL, versión 52→54). El mismo token JWT sirve en VM1.
  - **Relevo del sincronizador:** se detuvo `sync-vm1` (líder) a las 15:30:49 y `sync-vm2` tomó el liderazgo a las 15:31:27, **unos 38 s después** (el tiempo que tarda Azure SQL en liberar la sesión). Al volver, `sync-vm1` quedó en espera.
  - Apache y WordPress en VM1 siguen respondiendo en el puerto 80 (HTTP 301, igual que antes). Uso de RAM: queda unos 2,7 GB libre en VM1.

- Al cerrar la sesión de trabajo, ambas VM quedaron **desasignadas**. Al encenderlas, los contenedores arrancan solos (`restart: unless-stopped`).

### 2026-11-05 — Load Balancer, HTTPS real, integraciones y pruebas en la nube
- **Azure Load Balancer** creado (D25): 12 peticiones repartidas entre las 4 APIs y las 2 VM. Las NIC de las VM se agregaron al backend; Apache sigue respondiendo directo en las IP de las VM.
- **Certificado Let's Encrypt real** con el reto compartido (D24): validado en ambas VM y por el balanceador.
  - Error: el script provisional no "veía" el certificado de root y abortaba el despliegue. Se corrigió con `sudo test`.
  - Error: un apóstrofo en `certificado.sh` rompía la sintaxis de bash. Corregido.
- **Stripe:** webhook creado por la API, con su secreto en `api.env`. **Mailjet:** correo real enviado a Henry.
- **Hallazgos de rendimiento y disponibilidad, todos corregidos:**
  - R4: Azure SQL está en Suiza Norte, a 2–3 s por conexión. Se resolvió con el pool (D22). La base en Chile Central no es posible gratis (D21).
  - Nginx tenía IP de upstream obsoletas: 502 en la caída de una API (D23).
  - El limitador de login devolvía 503 en la prueba de carga (D27).
- **Pruebas de la Fase X:** las 10 completas. Detalle en `docs/05-pruebas-experimentales.md` y salidas en `pruebas/resultados/`.

  | Prueba | Resultado |
  |---|---|
  | 4 APIs | 19,7 req/s, p50 550 ms, 0 errores |
  | 1 API | 8,1 req/s, p50 3,5 s, 0 errores |
  | Caída de una API | 16/16 OK |
  | Caída de una VM | 131/133; solo falló la petición en curso |
  | Caída de Azure SQL | Supabase responde y las escrituras dan 503; recuperación en ~8 s |
  | Réplica | Consistente (22/22 tablas, 5/5 colecciones, versión 63 en los 3) |
  | Concurrencia en Azure SQL | Sin protección, 6 citas en 3 cupos con contador 1; con protección, 3+3 rechazadas |
  | Seguridad | 17/17 |
  | SOAP desde cliente independiente | OK |
- Scripts reutilizables en `pruebas/`: `comun.py`, `caida_azure_sql.py`, `verificar_replicacion.py`, `concurrencia.py`, `locustfile.py`, `seguridad.py`.
- VM desasignadas al terminar. **El balanceador y su IP siguen existiendo** (unos 0,6 USD al día).

### 2026-11-05 — Aplicaciones cliente
- **Angular 22** (`web-admin/`), el sistema transaccional, se publica en `/admin/`:
  - Pantallas: login con rol activo, inicio con indicadores, agenda, solicitudes, detalle (toma de muestra, registro de resultados por parámetro con rango de referencia, observación médica, PDF), nueva solicitud, pacientes y tratamientos, pagos (confirmar transferencia, reembolso), usuarios y roles, catálogo y franjas, reportes (ingresos con PDF, exámenes más pedidos), auditoría y correos.
  - Detalles técnicos: sin Zone.js (usa signals), un interceptor (token, `X-Rol-Activo`, aviso de contingencia, cierre de sesión ante 401) y guardas por rol.
  - Compilación: 76 kB comprimidos iniciales; cada pantalla se carga cuando se abre.
  - Probado en local (API Flask + LocalDB):
    - el administrador ve todas sus pantallas con datos;
    - el laboratorista registró una toma de muestra y un resultado (densidad fuera de rango marcada; solicitud COMPLETADA);
    - el médico ve el historial y los tratamientos.
- **Flutter 3.47** (`portal-pacientes/`), el portal de pacientes, se publica en `/`:
  - Pantallas: inicio público con catálogo, registro (cédula validada) e ingreso; panel con mis citas (reservar por día y franja, cancelar), mis exámenes (solicitar, resultados con valores fuera de rango, PDF, pago con Stripe Checkout o transferencia con QR), tratamientos y pagos; página de retorno de Stripe (`/pagos/resultado`) que consulta el estado hasta que llega el webhook; aviso de contingencia.
  - `flutter analyze` sin observaciones. Probado en local: la página pública carga el catálogo desde la API.
- Desarrollo local: servicios `api-local`, `admin-dev` y `portal-dev`. En desarrollo el portal usa `--dart-define=API=...` y CORS; en producción comparte dominio con la API y no necesita CORS.
- Henry pidió apagar las VM: confirmado, ambas desasignadas.

### 2026-11-05 (tarde) — Frontends en la nube, flujo completo y DuckDNS
- Angular y Flutter compilados para producción y **desplegados en ambas VM** (`/opt/laboratorio/web/admin` y `web/portal`). Se reemplazó el contenido, no la carpeta, porque Nginx la monta. Las rutas profundas (`/admin/solicitudes/5`, `/pagos/resultado`) responden 200.
- **Fallo encontrado:** el portal quedaba en blanco porque CanvasKit no llegaba desde el CDN. Se corrigió con D28.
- **Flujo completo en la nube** (`pruebas/flujo_completo.py`): 15/15 pasos, réplica en 4 s y 3 correos reales a `henrylagua1+paciente4824@gmail.com`. Ver `docs/05`.
  - El primer intento dejó a medias SOL-2026-000007 (pagada y con resultados, sin tratamiento) porque el script no enviaba el rol activo del médico (D30). Son datos de prueba; se dejaron.
- **DuckDNS:**
  - Henry creó `labclinico-uta`; la IP se apuntó al balanceador con la API de DuckDNS (`OK … UPDATED`).
  - Nuevo certificado con ambos dominios (D29); `DOMINIO_PRINCIPAL` y `URL_PORTAL` pasaron a DuckDNS en ambas VM.
  - El webhook de Stripe se actualizó al nuevo dominio.
  - Verificado desde Internet: TLS válido, portal, `/admin/`, API, SOAP y las 4 APIs. `seguridad.py` dio **17/17 sobre DuckDNS**.
- **Informe técnico final:** `docs/00-informe-tecnico.md`.
- VM desasignadas al terminar.

### 2026-11-06 — Publicación del repositorio
- Repositorio público: **https://github.com/Hlagua/laboratorio-clinico-distribuido** (rama `main`).
- `.gitignore` raíz: excluye `secretos/`, `*.env` (salvo `.env.example`), certificados, entornos, compilados y el enunciado.
- `README.md` con un índice de investigaciones y decisiones, la arquitectura, las capturas, la tabla de cumplimiento de la rúbrica y cómo ejecutar el proyecto.
- `docs/capturas/`: 8 capturas de las aplicaciones y 2 gráficos generados con `pruebas/graficos.py` (1 frente a 4 APIs, caída de una VM).
- **Escaneo de secretos antes de publicar:** encontró la clave SOAP escrita en `pruebas/concurrencia_real.py` (script nuevo del equipo). Se reemplazó por `c["SOAP_API_KEY"]` y se corrigió el XML para enviar la clave dentro de `<lab:Credencial>`, como define el WSDL; sin eso la API respondía 401. Escaneo final: 0 secretos.

### 2026-11-09 — Base de conocimientos para diagnósticos (sin IA)
- Pedido del ingeniero; el equipo eligió la opción "sin lo de la IA" (D32–D34). Detalle en `docs/06-base-conocimiento.md`.
- **Azure SQL** (`07_base_conocimiento.sql`):
  - 5 tablas con Change Tracking, la vista de precisión y 3 procedimientos;
  - semilla: 10 diagnósticos CIE-10 con protocolo y 11 reglas.
- **Supabase:** `03_base_conocimiento.sql`, con tablas espejo y RLS.
- **MongoDB:** 5 guías clínicas en `laboratorio.guias_clinicas`.
- **API** (`/api/conocimiento`): motor de reglas, sugerencias, respuesta del médico, administración de reglas y guías. Registrar un resultado dispara la evaluación.
- **Angular:** panel de sugerencias en el detalle de la solicitud; página "Base de conocimientos".
- **Despliegue:** nuevo script `infra/desplegar.sh`, reutilizable; ambas VM actualizadas con health OK.
- **Fallos encontrados y corregidos:**
  - `sp_guardar_regla` reutilizaba el id de salida de la llamada anterior y sobrescribía una regla. Ahora se pone a NULL al empezar.
  - Una regla de TSH tenía la lógica mal escrita.
  - El motor fallaba con condiciones sin `valor2`.
  - Los códigos 5008x devolvían 400; ahora tienen su estado HTTP.
  - El script de guías escribía en la base de la URL en vez de `laboratorio`.
  - **Réplica:** el sincronizador viejo ya había avanzado la versión de Supabase hasta 412 antes del redespliegue, así que las filas semilla de las tablas nuevas (versiones 399–412) no se replicaban. Se forzó una carga completa (D35): 421 filas en Supabase y 348 documentos en Mongo, en modo COMPLETA.
- **La IP pública del equipo cambió a 186.42.9.27:**
  - Se agregó la regla de firewall `pc-equipo-2026-11-09` en Azure SQL.
  - Se actualizó la regla propia `lab-vm2-nsg/SSH-solo-equipo`.
  - Atlas no tiene la IP nueva, así que las guías se cargaron desde la VM1 con un contenedor `mongo:8.0` temporal.
- **Pruebas:**
  - local: 25/25;
  - en la nube: `pruebas/base_conocimiento.py` **18/18**;
  - réplica en Supabase: **27/27 tablas iguales** (versión 431). `verificar_replicacion.py` ya incluye las 5 tablas nuevas.
- Capturas 09–11 en `docs/capturas/`.

### 2026-11-10 — Pruebas en vivo con navegador y de tolerancia a fallos
- Se ejecutaron pruebas en vivo desde el navegador y scripts de contingencia:
  - recorrido del portal (catálogo de 8 exámenes) y de `/admin/` como laboratorista y como administrador (reportes, auditoría, bandeja de correos);
  - caída de `api1`: **16/16** peticiones atendidas (api2: 7, api3: 4, api4: 5);
  - caída de Azure SQL. Se agregó una regla temporal `Prueba-caida-azure-sql` en los dos NSG, bloqueando la salida hacia SQL (23:33:34), y se cerraron 6 sesiones. Durante la caída: login 200, lecturas con `X-Origen-Datos: supabase` y escrituras con 503 `MODO_CONTINGENCIA`. La regla se borró a las 23:35:04.
- **Verificación posterior:**
  - El registro de actividad de Azure confirma que la regla temporal se creó y se borró.
  - Los NSG quedaron como antes y ambas VM, desasignadas.
  - La recuperación de **~8 s** está medida por el script: el tiempo entre borrar la regla y la primera respuesta servida otra vez desde Azure. La marca de las 23:35:22 es más tardía porque incluye el tiempo de las consultas de verificación.
- Las evidencias quedaron en `pruebas/resultados/caida_azure_sql.json`.

### 2026-11-16 — Revisión general
- **Azure CLI:** la sesión venció por MFA. Además, la red del equipo no tiene salida IPv6, por lo que `az login` se colgaba. Se inició sesión con código de dispositivo, forzando IPv4 solo en ese proceso; no se cambió nada en Windows.
- **IP del equipo:** cambió a 186.42.8.19 y se actualizó la regla propia `lab-vm2-nsg/SSH-solo-equipo`.
- **Estado tras encender las VM:**
  - 8 contenedores healthy/up (api1–4, 2 Nginx, 2 sincronizadores), todos en modo normal;
  - Apache y MariaDB de la VM1 siguen activos;
  - réplica al día: Azure SQL, Supabase y Mongo en la versión 437.
- Al arrancar, los sincronizadores registraron un `Login timeout` contra Azure SQL. Es la base serverless reanudándose de la pausa automática: se recuperaron solos (`origen_recuperado`).

### 2026-11-16 — Observaciones del equipo (Pedro) aplicadas
- **Cita "pendiente de pago" sin opción de pagar** (D37).
  - Causa: si al reservar se tocaba "Más tarde", o los exámenes se pedían desde "Solicitar exámenes", la solicitud quedaba **sin vínculo con la cita**. El portal no ofrecía cómo pagarla después y a los 30 minutos se cancelaba sola. Es lo que pasó con la cita 35 de Pedro, cuya SOL-14 se creó sin `cita_id`.
  - Corrección:
    - la API devuelve en cada cita su solicitud vinculada y la hora de vencimiento;
    - el portal muestra en la cita pendiente "Elegir exámenes y pagar" o "Pagar SOL-…" y la hora límite;
    - al pedir exámenes se puede elegir una cita pendiente (viene preseleccionada).
- **El médico veía la agenda** (D36): se quitó del menú, de la ruta, de la API (403) y del inicio del médico. La agenda ahora explica qué es una cita y muestra, por turno, la solicitud y sus exámenes, con el botón "Abrir solicitud".
- **Tratamiento sin saber de qué exámenes:** el formulario pide primero "Exámenes en los que se basa", con código, exámenes, fecha y estado. Por defecto toma la última solicitud con resultados. Cada tratamiento muestra "Basado en SOL-…" con el botón "Ver resultados". La columna `tratamiento.solicitud_id` ya existía.
- **Enlaces en vez de botones:**
  - pasaron a botones: "← Volver a solicitudes", los códigos SOL en la ficha del paciente ("Abrir"), "Ver guía clínica" y el enlace al portal en el login;
  - las filas clicables tienen además su botón "Abrir" / "Ver historial".
- **Filtros y paginación** (D38):
  - auditoría por fechas (por defecto los últimos 7 días), acción, usuario o "sistema";
  - correos por estado y texto;
  - usuarios por nombre, correo o cédula, rol y estado;
  - pagos por estado, método, paciente o solicitud, y fechas;
  - solicitudes por paciente y fechas, con la columna de exámenes;
  - pacientes paginados.
  - Componente común `app-paginador`, 20 filas por página.
- El detalle de la solicitud ahora pide el catálogo y la solicitud en paralelo; el "Cargando…" dura menos.
- **Pruebas:**
  - endpoints nuevos: 16/16 en cada VM;
  - consultas nuevas ejecutadas también en Supabase (contingencia): OK;
  - flujo de cita por el dominio público: 6/6. Dejó la SOL-2026-000016 de Sofía sin pagar, como dato de prueba, y canceló la cita.
  - Angular y Flutter compilan sin observaciones.
  - No se revisaron las pantallas en un navegador: eso exige ingresar contraseñas en el sitio publicado; queda para el equipo.
- **Corrección de un dato:** Rosa Guamán es paciente de ventanilla **sin cuenta**; no puede iniciar sesión.

### 2026-11-17 — Segunda revisión del equipo
- **Registro del personal:** solo el paciente crea su cuenta. El login lo aclara: médicos, laboratoristas y administradores los crea el administrador en "Usuarios y roles".
- **Login único** (D39):
  - `/ingresar` sirve para todos los roles; `/login` y `/admin/login` redirigen ahí;
  - con un solo rol se entra directo; con varios aparece el diálogo "¿Con qué rol desea ingresar?";
  - para cambiar de rol: en el portal, el botón "Cambiar de rol"; en el sistema del personal, "⇄ Cambiar de rol" (incluye el rol de paciente);
  - "Salir" cierra las dos sesiones.
- **Colores por rol** (D40): se aplican en el menú, los botones, los enlaces y la etiqueta del rol.
- **IVA al final y resumen antes de pagar** (D41): el detalle de la solicitud muestra el "Resumen del pedido" (cada examen, subtotal, IVA 15 % y total) antes de los botones de pago. Una vez pagado, muestra el mismo resumen y los botones "Factura (PDF)" y "Factura (XML)". El administrador también puede descargarlas.
- **Correos con adjuntos** (D42): el del pago lleva la factura en PDF y XML; el de resultados, el PDF de resultados.
- **Indicador en los resultados:** ↑ alto, ↓ bajo, – normal, según el rango de referencia. Se ve en el portal, en el sistema del personal y en el PDF (las flechas usan la fuente Symbol, porque Helvetica no las tiene). La API devuelve `nivel` en cada valor.
- **Buscadores y páginas de 10:**
  - en el sistema del personal, las listas paginadas en el servidor pasan a 10 por página; el catálogo, las reglas, los diagnósticos y la agenda se buscan y paginan en el navegador (`paginarLocal`);
  - en el portal, las citas, los exámenes, los tratamientos, los pagos y el catálogo para pedir exámenes tienen buscador y páginas de 10.
- **Pruebas (dominio público, después del despliegue):**
  - flujo de factura: 10/10. Cubre:
    - resumen con IVA y 409 sin pago;
    - pago por transferencia aprobado;
    - factura PDF y XML: clave de 49 dígitos válida, base + IVA = total, 403 para otro paciente;
    - resultados con indicador (glucosa ↑ alto);
    - PDF de resultados;
    - los dos correos ENVIADOS por Mailjet con sus adjuntos, sin errores en el log.
  - regresión: endpoints 16/16 y flujo de cita 6/6. `/`, `/ingresar`, `/login`, `/admin/` y `/admin/login` responden 200; `/admin/login` lleva al login único (visto en el navegador).
  - Angular y Flutter compilan sin observaciones.
  - Datos de prueba que quedan: SOL-2026-000018 de Sofía (pagada y con resultados) y otra solicitud de Sofía sin pagar, que dejó el flujo de cita.
  - No se probó en el navegador el diálogo de roles ni las pantallas internas: exigen ingresar contraseñas en el sitio publicado. Queda para el equipo.

### 2026-11-17 — Receta con la base de conocimientos (D43)
- **Base de datos:**
  - `08_recetas.sql` (Azure SQL) crea el vademécum (10 medicamentos y 11 relaciones con diagnósticos), la receta, sus medicamentos y 2 procedimientos.
  - `04_recetas.sql` crea las mismas tablas en la réplica de Supabase; el sincronizador replica las 4 tablas nuevas.
  - Orden usado: primero Supabase, luego el despliegue del sincronizador y al final el script de Azure. Así la carga inicial también se replicó. Si el sincronizador no las conoce, avanza la versión y esas filas no se copian.
- **API y pantallas:** sistema del personal (panel de receta debajo de los resultados y vademécum en Base de conocimientos), portal del paciente (receta en dos columnas y PDF) y PDF horizontal con el formato habitual.
- **Pruebas:** receta 11/11, consultas en Supabase OK y réplica CONSISTENTE en 31 tablas (versión 571). Quedó de dato de prueba la receta de la SOL-2026-000018 (Sofía).
- No se probó en el navegador el panel del médico: hay que ingresar con contraseña en el sitio publicado. Queda para el equipo.

### 2026-11-18 — Consulta médica, control y cobro en ventanilla (D44–D47)
- **Base de datos:**
  - `database/supabase/05_consultas.sql` y `database/azure-sql/09_consultas.sql`: agregan `franja_horaria.medico_id` (NULL = laboratorio, índice único por fecha, hora y médico), `cita.tipo` (`MUESTRA` | `CONSULTA`), `cita.medico_id`, `cita.origen` (`PACIENTE` | `MEDICO`), `solicitud_examen.tipo` (`EXAMENES` | `CONSULTA`), las columnas `pago.factura_*` (identificación, nombre, dirección, correo) y el ítem `CONS-MED` (USD 25,00, inactivo en el catálogo de exámenes).
  - Procedimientos nuevos: `sp_reservar_consulta` y `sp_atender_cita`. Redefinidos: `sp_cancelar_cita` (anula el cobro de una consulta no pagada), `sp_expirar_citas_pendientes` (la cita de control vence 2 h antes de la hora) y `sp_crear_pago` (datos de factura).
  - **Orden de ejecución:** primero Supabase, luego Azure SQL y al final reiniciar `sync-vm1` y `sync-vm2` para que lean las columnas nuevas.
- **API:**
  - `citas.py`: `GET /api/citas/medicos`, `GET /api/citas/franjas?medico_id=`, `POST /api/citas` con `tipo`, `POST /api/citas/control` (médico), `GET /api/citas/<id>`, `POST /api/citas/<id>/atender`; el médico ve en la agenda solo sus consultas; el paciente recibe 409 si intenta cancelar una cita `CONFIRMADA`.
  - `examenes.py`: filtro `?tipo=` (el laboratorista ve solo `EXAMENES`); la toma de muestra marca la cita como `ATENDIDA`; correos `RESULTADO_MEDICO` (con el PDF adjunto al médico que ordenó los exámenes) y `EXAMENES_ORDENADOS` al paciente.
  - `pagos.py` y `factura.py`: `POST /api/pagos/ventanilla` (laboratorista y administrador) genera `checkout_url` de Stripe y QR con los datos de factura o consumidor final `9999999999999` (código 07); el laboratorista puede descargar facturas.
  - `usuarios.py`: `POST /api/pacientes` (paciente de ventanilla sin cuenta) y `POST /api/usuarios/<id>/clave` (restablecimiento por el administrador).
- **Frontends desplegados en las 2 VM:**
  - **Flutter Web (portal):** reserva de "Consulta médica" (elección de médico, turno y pago por Stripe) o "Toma de muestras"; visualización de fecha límite de pago del control; se quitó el botón de cancelar citas pagadas y el botón de transferencia manual (todo cobro va por Stripe).
  - **Angular (sistema del personal):** "Mis consultas del día" para el médico y página `/consulta/:id` (historial, alergias, orden de exámenes, agendamiento de control en su propia agenda y cierre de consulta); registro de paciente de ventanilla y panel "Cobrar en ventanilla" con QR de Stripe, datos de factura y sondeo cada 4 s; botón "Restablecer clave" en Usuarios.
- **Pruebas en el dominio público:**
  - `pruebas/flujo_consulta.py`: **24/24** verificaciones correctas.
  - Regresión: receta **11/11**, factura **10/10** y flujo de cita **6/6**.
  - Réplica en Supabase: **31/31 tablas consistentes**.
  - Reglas de red actualizadas a la IP actual del equipo en `lab-vm2-nsg/SSH-solo-equipo` y en el firewall de Azure SQL (`henry-pc-actual`).
- **VM apagadas:** verificado en Azure que `ad-2026` y `lab-vm2` quedaron en estado `VM deallocated`.

### 2026-11-18 — Ajustes de la revisión en vivo (D48–D50)
- Formularios:
  - límites en todos los campos de texto del personal, según la columna o la API, con contador en el motivo del control y en las observaciones;
  - nombres sin espacio inicial ni espacios dobles;
  - fecha de nacimiento entre 1900 y hoy (máximo 120 años) en los formularios y en la API (422).
- Control gratis (D48); tratamientos y recetas solo para el médico y el paciente (D49); el sistema ya no se traba tras un despliegue (D50).
- Pruebas: consulta 25/25, receta 11/11, factura 10/10, cita 6/6. Fechas de 1700 y futuras: 422. Administrador y laboratorista: 403 en tratamientos y recetas. Nginx: un archivo inexistente responde 404.

### 2026-11-18 — Receta simple, tratamiento y correo (D51)
- Sistema del personal: la receta muestra una línea por medicamento (hasta 120 caracteres, con contador) y sus indicaciones (hasta 1000). Lo que propone la base de conocimientos se arma como "Nombre presentación" y "dosis, frecuencia, días e indicaciones".
- API: la dosis y la frecuencia son opcionales; guardar la receta crea o actualiza el tratamiento (uno por solicitud y médico) y encola el correo `RECETA` con el PDF adjunto.
- Portal: "Tratamientos" tiene el botón "Ver receta y exámenes".
- Pruebas: receta simple 6/6 (tratamiento creado y actualizado sin duplicar, PDF, correo ENVIADO con el adjunto), receta 11/11 y consulta 25/25.

### 2026-11-19 — Revisión del equipo: login, horarios, reagendar, notificaciones y laboratorios (D52–D56)
- **Login:** entra con el rol más alto; los campos de correo y contraseña tienen un botón × para borrar lo escrito y el cursor se reubica al volver al campo (en Flutter Web la tecla de borrar a veces no respondía en el campo de contraseña).
- **Emojis:** se quitan al escribir en el portal y en el sistema del personal; la API rechaza cualquier texto con emojis y valida el correo con un patrón estricto.
- **Horario del médico:** `POST/GET /api/citas/horario`, `DELETE /api/citas/franjas/<id>`; pantalla "Mi horario" (médico) y "Horarios de médicos" (administrador).
- **Reagendar:** `POST /api/citas/<id>/reprogramar` (`sp_reprogramar_cita`); en el portal, botón de calendario en cada cita: elige el día (hasta 30 días) y ve los horarios libres.
- **Notificaciones:** `GET /api/notificaciones/mias`; campana en el portal y "Avisos" en el sistema del personal.
- **Laboratorios:** `12_laboratorios.sql` (tabla `laboratorio`, `solicitud_examen.laboratorio_id`, `sp_cambiar_laboratorio`, `sp_registrar_resultado` admite resultados de un laboratorio externo sin pago); `06_laboratorios.sql` en Supabase; el sincronizador replica la tabla nueva. API en `servicios/laboratorios.py`. Nginx acepta peticiones de hasta 8 MB (PDF de 5 MB en base64).
- **Pruebas** (`pruebas/flujo_revision_1911.py`): 17/17. Cubre:
  - emojis rechazados;
  - horario con bloques de 30 y 60 min, sin duplicar y con bloques cruzados rechazados;
  - quitar turno, reagendar (y 403 de otro paciente), consulta a turno de laboratorio rechazada (422);
  - notificaciones;
  - laboratorio externo: PDF subido, valor leído (glucosa 142), guardado en MongoDB, registrado por el laboratorista y visto por el médico con ↑ alto.
- Regresión: consulta 25/25, receta 11/11, cita 6/6, factura 10/10; réplica CONSISTENTE en 32 tablas (versión 1308).
- Para las pruebas se generaron turnos de laboratorio de los próximos 30 días.

### 2026-11-19 — Login con fotos (D57)
- `portal-pacientes/lib/pantallas/galeria.dart` y `assets/img/` (licencia Unsplash, con crédito "Fotos: Unsplash" en la galería).
- Revisado en el navegador en escritorio (1280 px) y celular (375 px); en el registro, el selector de sexo tiene ancho fijo para que la fecha de nacimiento no quede apretada.
- Nginx: `Cache-Control: no-cache` en el portal (revalidación con 304; no se vuelve a descargar lo que no cambió).

### 2026-11-19 — Página de inicio con fotos (D58)
- `portal-pacientes/lib/pantallas/inicio.dart` rehecho: carrusel (cambia cada 6 s, flechas y puntos), servicios, pasos, catálogo con buscador y chips por área, horario/ubicación y pie con crédito de fotos.
- Revisado en el navegador en escritorio y celular (375 px); desplegado solo en la VM1 (la VM2 estaba apagada) y verificado en el dominio público. Al terminar se apagaron las VM.
- 2026-11-20: al prender todo se desplegó también en la VM2; las dos sirven la portada nueva y el balanceador reparte entre api1–api4.

### 2026-11-20 — Revisión del equipo: sucursales, calendario, cancelar, consulta y notificaciones (D59–D66)
- Base: `database/azure-sql/13_revision_2011.sql` y `database/supabase/07_revision_2011.sql` (tablas `consulta_nota` y `descuento`, columnas de sucursal y ubicación, procedimientos nuevos). El sincronizador replica las dos tablas nuevas.
- API: días libres, cancelación con devolución parcial, control cobrado, horario por fechas sueltas y quitar turnos de un día, nota de la consulta, turno al pedir exámenes, descuentos, sucursales, titular, notificaciones con rol y enlace.
- Portal: pestaña Resultados, filtro por fechas, botón para volver arriba, la cita aparece sin recargar (y la lista se actualiza cada 30 s), calendario en español, sucursal con "Cómo llegar" (Google Maps), titular antes de pagar.
- Personal: menú con submenús, Exámenes / Sucursales / Turnos / Descuentos separados, base de conocimientos en pestañas, consulta rehecha, horario por fechas, sucursal del laboratorista en Usuarios.
- Pruebas por el dominio público: `pruebas/flujo_revision_2011.py` 26/26, `flujo_revision_1911.py` 18/18; regresión: consulta 25/25 (ajustada a D61 y D62), receta 11/11, cita 6/6, factura 10/10. Réplica Azure -> Supabase consistente en 34 tablas (versión 1757). MongoDB recibe los lotes (registros del sincronizador); su verificación desde esta PC falló porque Atlas no tiene la IP nueva.
- IP de la PC nueva: se agregó a la regla SSH de la VM2 y una regla nueva de firewall en Azure SQL.

### 2026-11-29 — Revisión general, prueba de todos los roles y laboratorio no registrado (D67)
- Prueba exploratoria de todos los roles (`pruebas/exploratoria_roles.py`, 63/63): permisos de 72 endpoints con cada rol y sin sesión, datos ajenos, ~450 entradas inválidas y 34 casos límite. Se corrigieron 4 errores 500 con números enormes (enteros con tope, montos sin NaN/infinito y errores de dato de SQL Server como 422) y el mensaje de devolución ("por el mismo medio con el que pagó").
- Laboratorio no registrado (`pruebas/flujo_laboratorio_externo.py`, 20/20): `database/azure-sql/14_otro_laboratorio.sql` y `database/supabase/08_otro_laboratorio.sql`; opción "Otro laboratorio" en el portal (al pedir exámenes y en el detalle) y lector de PDF nuevo. Se desactivaron los laboratorios que habían creado las pruebas y la prueba del 19-11 ahora desactiva el suyo.
- Despliegue desde una copia limpia del último commit (sin el trabajo de cédula/SRI que está a medias). Tras agregar columnas hay que reiniciar el sincronizador; las filas cambiadas antes de reiniciarlo se tocaron para que se replicaran otra vez.

### 2026-11-29 — Cédula con acceso controlado e interfaz del personal (D68–D69)
- `api/app/servicios/auth.py`: `/api/auth/cedula` con datos de la base solo para el personal; SRI para el resto. Probado: sin sesión no devuelve nada de la base; como administrador sí; cédula inválida no consulta al SRI; un RUC real se completa desde el SRI.
- `web-admin/src/app/core/ui.ts` (modal, mensajes en tarjetas y buscador) aplicado en 20 páginas; control de tipeo global en `app.ts`; paginación de "Próximos turnos". El laboratorista recibe un aviso cuando un paciente sube un PDF externo. Buscadores del portal con máximo de 80 caracteres.
- `docs/04-servicios-rest-soap.md` documenta los endpoints agregados del 19 al 29-11.

### 2026-11-30 — Correcciones de la auditoría QA (D70)
- API: `_validar_valores` (numéricos de 0 a 50 veces el máximo de referencia, cualitativos solo con letras); `rango_fechas` en hora de Ecuador; edad máxima de 120 años desde hoy; el médico vacío ya no sale como "Dr(a). ". `15_ajustes_qa.sql` quita "(ejemplo)" del laboratorio externo.
- Personal: resultado numérico con `type=number`; agenda que recarga solo con fecha completa; PDF en una pestaña abierta en el mismo clic (o descarga); cédula que borra lo autocompletado; menú hamburguesa en celular; tablas con el ancho de la pantalla; avisos que se cierran al navegar; mensajes arriba a la derecha; botones de filtro sin estirar; indicador de carga; consulta finalizada de solo lectura.
- Portal: cédula validada en el modal del titular y borrado de lo autocompletado; "Mis exámenes" sin turnos cancelados; fecha de nacimiento obligatoria antes de enviar; flechas del carrusel con contraste; mensajes del login sin superponerse; "Citas" y "Exámenes" en la barra inferior; espacio para el botón flotante; médico elegido en verde con texto blanco; la X de borrar solo con texto.
- Verificado por la API: "120abc", 999999 y -999 de glucosa responden 422; 126 se registra; la auditoría con "hasta = hoy" muestra los eventos.

### 2026-11-30 — Correcciones de la segunda auditoría QA (D71)
- API: `_revisar_alergias` y `_validar_dosis` en `recetas.py` (409 `ALERGIA` salvo `confirmar_alergia`; diagnóstico y "cómo tomarlo" obligatorios; sin negativos ni duraciones fuera de 1–180 días); `tratamientos/mios` sin repetidos y con `receta_id`; contraseña sin espacios; nombre de "otro laboratorio" sin símbolos peligrosos. `15_ajustes_qa.sql` agrega E16.2 y la regla R-GLU-HIPO (glucosa < 70).
- Personal: PDF descargados con nombre; examen anulado sin formulario; consulta finalizada sin órdenes ni control; contador del médico solo con citas por atender; búsquedas de tablas sin distinguir tildes; reembolso con tope en el saldo y sin cerrar el modal si falla; registro profesional exigido para médico y laboratorista; clave temporal visible a pedido; mensajes abajo a la izquierda; textos largos sin desbordar.
- Portal: PDF descargados con nombre; receta en PDF desde Tratamientos; examen anulado y observaciones sin repetir; "exámenes" con tilde; sucursal elegida con contraste; una sola opción marcada en "Dónde y cuándo"; barra inferior más compacta.
- Verificado por la API: amoxicilina con alergia a penicilina 409 y, confirmada, 200; recetas sin diagnóstico, con -5 o 0 días, y sin indicaciones 422; tratamientos sin repetidos; contraseña con espacio y `<script>` como laboratorio 422; regla de hipoglucemia creada.

### 2026-11-30 — SSH de lab-vm2 igual que ad-2026
- El SSH a lab-vm2 fallaba con "Connection timed out" porque la IP pública del equipo cambió y `SSH-solo-equipo` solo permitía IP fijas. Se agregó la IP nueva a esa regla.
- A pedido del equipo, para entrar desde cualquier red como en `ad-2026`, Henry creó en `lab-vm2-nsg` la regla `SSH` (prioridad 320, TCP 22, origen `*`). `SSH-solo-equipo` se conserva. El acceso sigue siendo solo con la llave: `PasswordAuthentication no`.
- Para volver a restringirlo: `az network nsg rule delete -g AD-2026_GRUPO --nsg-name lab-vm2-nsg -n SSH`.
- Guía para la defensa: `docs/GUIA_PRESENTACION.md`.

### 2026-11-30 — Pantalla de mantenimiento cuando ninguna API responde
- Nginx: si ninguna API de la VM responde, `/api/` y `/soap` devuelven 503 JSON `SERVICIO_NO_DISPONIBLE` (`error_page 502 504 = @sin_apis`) en vez de la página HTML del 502. No usa `proxy_intercept_errors`: los 503 propios de la API (`MODO_CONTINGENCIA`, Stripe no configurado, etc.) pasan intactos. `/health` no cambia: la sonda del balanceador debe seguir viendo la falla. Los front-ends tienen `error_page` a `/mantenimiento.html` (página estática en el build del portal, reintenta cada 30 s).
- Angular (`core/mantenimiento.ts`) y Flutter (`PantallaMantenimiento` en `main.dart`): pantalla completa "Sistema en mantenimiento" que bloquea el sistema cuando no hay conexión, hay 502/504 o un 503 `SERVICIO_NO_DISPONIBLE`/`SIN_BASES`; botón Reintentar y reintento automático cada 15 s contra `/health`; al volver, recarga la página actual. La contingencia (Azure SQL caída) sigue con su franja ámbar, no con esta pantalla.
- Limitación conocida: si caen las 4 APIs, la sonda marca las dos VM como caídas y el balanceador deja de enviar tráfico; quien entra de cero ve el error del navegador. La pantalla aparece a quien ya tenía el sistema abierto (el caso de una demo). Cambiar la sonda a Nginx lo evitaría, pero el balanceador dejaría de detectar las APIs caídas de una sola VM.
- Verificado en local con un servidor que simula la caída: aparece en el portal y en el sistema del personal, y se quita sola (o con Reintentar) cuando la API vuelve.
- Desplegado en las 2 VM (`nginx -t` correcto y `docker restart nginx-vmN` para cargar la plantilla). En producción: con las APIs de la VM1 apagadas, `/api/` responde 503 `SERVICIO_NO_DISPONIBLE`, `/health` 502 y el portal 200; con las 4 APIs apagadas, el portal público muestra la pantalla de mantenimiento y, al encenderlas, se quita sola en ~20 s.

### 2026-11-30 — /health con la VM y el estado de las 3 bases
- `api/app/monitor.py`: revisa Azure SQL, Supabase y MongoDB en segundo plano (cada 5 s por proceso, máximo 3 s por base) y `/health` y `/api/estado` solo leen el último resultado, para que la sonda del balanceador responda al instante aunque una base esté colgada. Muestra `vm` (variable `VM` en docker-compose), `modo`, `lee_desde` y `bases` (conectada / caída / verificando). `/health` sigue respondiendo 200 aunque caiga una base.
- `db.ping_azure()`: prueba Azure SQL aunque el circuito esté abierto; si responde, lo cierra al momento (sale antes de contingencia) y, si no hay conexión, lo abre. Usa `ConnectRetryCount=0` y 5 s por consulta: con el reintento propio del driver ODBC la caída tardaba ~13 s en verse.
- Los bloqueos de prueba con `iptables -A OUTPUT` no afectan a los contenedores: su tráfico pasa por `DOCKER-USER`. Comandos correctos en la guía (6.3.1).
- Verificado en VM1 (antes de la sección siguiente): con 5432 bloqueado `/health` muestra `supabase: caída` y con 27017 `mongo: caída`, con el resto normal; restaurado vuelve a "conectada". Con 1433 y 11000–11999 bloqueados (tras la corrección): en ~12 s `modo: contingencia`, `lee_desde: supabase` y el catálogo sale de Supabase (200, `X-Origen-Datos: supabase`); al restaurar vuelve a `normal` en ~6 s.

### 2026-11-30 — El navegador se pasa solo a la otra VM al caer las APIs de la suya
- Problema: con `api1` y `api2` apagadas, el navegador seguía recibiendo 502/504 aunque el balanceador ya hubiera sacado a la VM1. El navegador reutiliza su conexión (HTTP/2) y el Azure Load Balancer solo reparte conexiones nuevas: no mueve las ya abiertas. En incógnito u otro navegador sí respondía la VM2 (conexión nueva).
- Se descartó que Nginx reenvíe a la otra VM (decisión del equipo: el cambio de VM lo hace el balanceador). Solución: el sitio pasa a HTTP/1.1 (`http2 off`) y, cuando la VM no tiene APIs, Nginx responde 503 `SERVICIO_NO_DISPONIBLE` con `Connection: close` (`keepalive_timeout 0` en `@sin_apis`, también para `/health` por HTTPS). La siguiente petición abre otra conexión y el balanceador la envía a la VM sana. La sonda (puerto 8080) no cambia. `proxy_connect_timeout` 3 s → 2 s.
- Front-ends: latido a `/health` cada 10 s (cada 5 s en mantenimiento, una falla aislada se confirma a los 1,5 s): la pantalla de mantenimiento aparece sin recargar aunque el usuario no haga nada. Al volver el sistema se quita sin recargar: sesión (JWT en el navegador, válido en las 4 APIs), página y formularios se conservan. En Angular, si no había nada escrito sin guardar, vuelve a abrir la pantalla actual (ruta vacía `recargando`) para pedir de nuevo sus datos.
- Verificado en producción con el portal abierto en `/registro` y «Prueba» escrito: (1) con la página en la VM2 se apagaron `api3` y `api4`: una sola petición recibió 503 con cierre y desde ahí todas respondieron `api1`/`api2` (vm1), sin recargar y con el texto intacto; (2) con las 4 APIs apagadas, la pantalla de mantenimiento apareció sola en ≤ 25 s; al encenderlas se quitó sola, sin recargar (misma carga de página, 213 s) y con el texto intacto. Angular verificado en local con una caída simulada: aparece sola, se quita sola y conserva lo escrito en «Observaciones».
- Verificado en producción con sesiones reales (administrador, médico, laboratorista y paciente abiertos a la vez, el médico con texto sin guardar en «Nueva solicitud»): al apagar `api1` y `api2`, 2 respuestas 503 (~4 s) y luego `/api/auth/me` respondió 200 desde `api3`/`api4` en las 4 sesiones, sin volver a ingresar ni recargar. Con las 4 APIs apagadas apareció la pantalla de mantenimiento en las 4; al encenderlas se quitó sola (misma página, misma sesión, texto intacto). En pestañas en segundo plano el navegador frena los temporizadores: la pantalla puede tardar unos segundos más en aparecer o quitarse hasta que la pestaña se ve.

### 2026-12-01 — Respaldo completo antes de eliminar los recursos de Azure
- Proyecto presentado. Antes de eliminar lo que cobra (VM2 y sus recursos, balanceador e IP, base `laboratorio`, servidor vacío `lab-sql-chile-henry`) se respaldó todo:
  - Configuración de Azure exportada en JSON (balanceador, sonda, reglas, IP, VM2, disco, NIC, NSG de las dos VM, base, firewall, red) en `secretos/respaldo/azure/`.
  - Datos de Azure SQL: `database/respaldo_azure_sql.py exportar` → 37 tablas, 4 381 filas y 33 definiciones en `secretos/respaldo/base_laboratorio/`. La restauración se probó en una base LocalDB con los scripts 01..15: cantidades idénticas y claves foráneas válidas.
  - Guía paso a paso para recrear todo: `docs/LEVANTAR_DE_NUEVO.md` (incluye reiniciar `sync_estado` en Supabase y Mongo, porque la base nueva empieza con versiones de Change Tracking bajas).
- Se conservan: VM1 `ad-2026` (otra unidad), servidor `ad-2026-henry` y `AppDistribuidas_2026_DB`, Supabase y MongoDB Atlas (gratuitos, con la última copia de los datos).

### 2026-11-30 — Usuario `sa` para entrar desde SSMS
- A pedido del equipo se creó el usuario `sa` como **usuario contenido de la base `laboratorio`** (no un login del servidor), miembro de `db_owner`: ve y administra todo `laboratorio` y no tiene acceso a `AppDistribuidas_2026_DB` ni a `master`. La contraseña `1234` no cumple la política de Azure SQL; se generó una de 16 caracteres que vive solo en `secretos/credenciales.env` (`AZURE_SQL_SA_USUARIO`, `AZURE_SQL_SA_PASSWORD`).
- En SSMS: servidor `ad-2026-henry.database.windows.net`, «SQL Server Authentication», y en Options → Connection Properties → Connect to database: `laboratorio` (obligatorio por ser usuario contenido). Verificado: ingreso correcto, 38 tablas visibles.
- Para quitarlo: `DROP USER [sa];` en la base `laboratorio`.

### 2026-11-30 — Pantalla de mantenimiento también para quien entra de cero
- Problema: con las 4 APIs apagadas, la sonda marcaba las dos VM como caídas y el balanceador no aceptaba conexiones nuevas; quien abría el sitio veía «ERR_CONNECTION_TIMED_OUT» del navegador y no la pantalla de mantenimiento (solo la veía quien ya tenía la página abierta).
- Solución (sonda del puerto 8080): con APIs, 200. Sin APIs, Nginx pregunta a la otra VM por la red privada (`/sonda/vm-con-apis` → `GET /sonda/otra-vm` de la API, que responde 409 «atiendo»): si la otra atiende → 503 y esta VM sale del balanceador; si la otra tampoco (o está apagada) → 200 y se queda para entregar la página. Requiere `recursive_error_pages on`. La ruta solo acepta la red 172.16.0.0/24 (desde Internet: 403).
- Verificado en producción: 4 APIs apagadas → ambas sondas 200, el portal carga (200), la API responde 503 `SERVICIO_NO_DISPONIBLE` desde vm1 y vm2, y entrando de cero el portal y el sistema del personal muestran «Sistema en mantenimiento»; solo VM2 con APIs → la sonda de VM1 pasa a 503 (~30 s) y todo va a vm2; todo encendido → ambas sondas 200 y reparto entre api1–api4.

### 2026-11-30 — Revisión de todos los campos: emojis, letras/números y largo máximo
- Inventario: 91 campos de escritura en Angular (127 con fechas, horas, casillas y archivos) y 16 en Flutter. Flutter ya tenía en todos filtro y largo (formateadores antes del corte). En Angular faltaban: tope en los campos numéricos, contraseña del alta (72), «especialidad / área» y «categoría» sin números.
- API: nuevo `letras()` (letras y / , . ( ) - ') para `especialidad_o_area` y `categoria`; el alta de examen valida `precio` (0,01–10 000), tiempo de entrega (≤ 720 h) y cada parámetro (nombre ≤ 100, unidad ≤ 30, referencias 0–1 000 000, mín ≤ máx) — antes llegaban a la base sin validar; turnos con hora HH:MM, intervalo 10–120 min y capacidad 1–20; duración de medicamentos 1–180 días.
- Angular: directiva `soloTexto`; campos numéricos con `min`/`max`, máx. 12 caracteres y sin «-» si no admiten negativos. Corregido al probar: (1) al pegar, el `maxlength` del navegador cortaba ANTES de limpiar y se perdían caracteres válidos («17ab12cd345678» → «171234»); ahora el largo vive en `data-max` y se corta después de limpiar; (2) en campos numéricos lo pegado («-1e5…») se saltaba el bloqueo de teclas y quedaba inválido; ahora se limpia en `beforeinput`.
- Verificado en producción escribiendo de golpe (como al pegar): Angular «Crear usuario» y «Nuevo examen», y Flutter «Crear cuenta» quedan sin emojis, sin letras en cédula/teléfono/números, sin números en nombres/especialidad/categoría y cortados al largo exacto (cédula 10, nombres 50, teléfono 10, registro profesional 30, código 20, contraseña 72, precio 12 dígitos). `pruebas/validacion_campos.py`: 117/117 entradas inválidas rechazadas con 422 por el campo dañado. Regresión sin cambios: exploratoria 63/63, flujo 20/11 26/26, flujo 19/11 18/18, base de conocimiento 18/18, seguridad 17/17.

## 6. Pendientes

**Pendientes del equipo:**
- [ ] Revisar el saldo de Azure for Students que queda (portal: buscar "Education" o "Educación").
- [x] **B1:** resuelto con D16 y D17 (VM2 nueva `lab-vm2` en la red de VM1).
- [ ] Pedro: quitar la clave SSH temporal de su VM (68.211.136.42).
- [x] DuckDNS `labclinico-uta.duckdns.org` funcionando.
- [x] Azure Load Balancer creado con Azure CLI.
- [x] Credenciales de Azure SQL (vía Entra), Supabase y Stripe: verificadas.
- [x] MongoDB Atlas: cluster `adMongo`, IP permitidas y conexión verificada.
- [ ] DuckDNS: subdominio nuevo y token.
- [ ] Reglas nuevas para 8080 y 8443 en los NSG (`ad-2026-nsg` solo agregando reglas, `lab-vm2-nsg`) creadas con Azure CLI.

**Trabajo técnico:**
- [x] Fase 0: inventario de solo lectura de las VM.
- [x] Fase 1: Docker en VM1 y en lab-vm2.
- [x] Fase 2: proyecto e imágenes en VM1 y en lab-vm2.
- [x] Ejecutar los scripts en Azure SQL, Supabase y Atlas, y la primera replicación.
- [x] `.env` y contenedores en las 2 VM (con certificado provisional).
- [x] Certificado Let's Encrypt real con DuckDNS y Azure.
- [ ] **R3:** la capacidad de B2als_v2 en la zona 1 de Chile Central puede faltar al encender. Si se repite, reintentar o mover la VM2 a la zona 2.
- [x] Load Balancer y pruebas de balanceo y de caída.
- [x] Certificado real (dominio provisional de Azure) y webhook de Stripe.
- [x] Angular (sistema transaccional) y Flutter Web (portal de pacientes) programados y probados en local.
- [x] **Frontends desplegados** (pasos de referencia para futuros despliegues):
  1. `cd web-admin && npx ng build`, y copiar `dist/web-admin/browser/*` a `/opt/laboratorio/web/admin/` en ambas VM;
  2. `cd portal-pacientes && flutter build web --release` (SIN `--dart-define`), y copiar `build/web/*` a `/opt/laboratorio/web/portal/` en ambas VM.
- [x] Flujo completo en la nube (script, con pago por transferencia). Queda por hacer desde el portal: registro → cita → exámenes → pago con Stripe (tarjeta 4242…, lo hace una persona en el navegador) → resultados del laboratorista → observación y tratamiento del médico → PDF.
- [x] Fase X: las 10 pruebas con evidencias (`docs/05`).
- [ ] Pago completo con Stripe Checkout desde el portal (lo hace un usuario en el navegador).
- [x] IP 186.42.9.27 agregada en Atlas por Henry (2026-11-09); `verificar_replicacion.py` completo: CONSISTENTE (27 tablas y Mongo, versión 431).
- [x] Firewall de Azure SQL: `render_1` y `render_2` (rangos de Render.com, de antes del proyecto) **borradas** el 2026-11-10 con autorización de Henry. Abrían el servidor a cualquier servicio alojado en Render, y `AppDistribuidas_2026_DB` no recibe conexiones desde el 2026-10-27. Siguen las reglas de IP fijas: VM1, VM2 y las IP del equipo.
- [ ] Decidir D21: ¿pagar unos 5 USD al mes por la base en Chile Central? (opcional). Si no, eliminar el servidor vacío `lab-sql-chile-henry`.
- [x] Informe técnico final (`docs/00-informe-tecnico.md`).
