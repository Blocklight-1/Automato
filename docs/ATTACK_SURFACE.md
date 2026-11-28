# Superficie de ataque de Automato (Fase 5, paso 1 · 2026-11-27)

Lista de **todo lo que entra** a Automato: de dónde viene, quién lo controla, qué lo valida y qué prioridad tiene en la revisión del paso 2.
Se ha hecho con el mapa de graphify (`graphify-out/`, construido en `0ad87e1`; el último commit, `f52116c`, solo cambia la documentación) y con búsquedas en el código. No sustituye a `THREAT_MODEL.md` ni a `ISOLATION_LIMITS.md`: los complementa.

**Prioridad:** **A** = frontera crítica o fuente hostil (revisión a fondo en el paso 2) · **M** = revisión centrada · **B** = documentar y dejar para el pentest externo.

**Quién controla la entrada:** IA = modelo o proveedor (hostil por diseño) · Red = Google o el proveedor de IA · Local = otro programa del mismo usuario de Windows · Usuario = la persona que usa la app.

---

## 1. IPC entre procesos (`common/ipc.py`)
Todos los canales usan el mismo lector: tramas de 4 bytes más JSON estricto (`strict_loads`: sin claves duplicadas, sin floats ni `NaN`, con profundidad y enteros acotados) y `seq` consecutivo. Un fallo del protocolo cierra el canal (`ProtocolError` y `ChannelClosed`).

| # | Canal (de → a) | Mensajes | Quién lo controla | Validación | Prioridad |
|---|---|---|---|---|---|
| 1.1 | Worker → Bridge | `hello`, `proposal`, `llm_request`, `task_failed` | **IA** | `core/security_bridge.py` (~L341-380), `permissions.validate_proposal`, filtros, `recipient_not_in_task`, 3 llamadas por tarea y cortacircuitos | **A** |
| 1.2 | Gateway → Bridge | `hello`, `completion` | **Red** (respuesta del proveedor, que luego llega a la IA) | Bridge (~L434-445), límites de tamaño del Gateway | **A** |
| 1.3 | Supervisor → Bridge | `start`, `submit_task`, `submit_manual`, `approve`, `reject`, `status`, `reset_worker`, `shutdown` | Usuario (la interfaz y los comandos) | Bridge (~L557-600) | M |
| 1.4 | Bridge → Supervisor | `pending_added`, estados | Bridge (los datos vienen de la IA) | `core/supervisor.py` (~L227-240). La ventana muestra el contenido de la propuesta | M |
| 1.5 | Bridge → Conector | `execute` (operación, args, sha256, token y caducidad) | Bridge, que podría estar comprometido | `connectors/host.py:163` `check()`: esquema, HMAC de la aprobación, caducidad, operación, política releída, forma canónica, hash, `auto` solo en `gmail.send`, un solo uso y límites de envío | **A** |
| 1.6 | Conector → Bridge | `hello`, `exec_result` | Conector | Bridge (~L777-790) | B |
| 1.7 | Supervisor ↔ Conector (control) | `init`, `gmail_status`, `gmail_cancel`, `gmail_disconnect`, `gmail_connect` y, de vuelta, `gmail_auth_url` y `gmail_state` | Usuario (Ajustes y `gmail connect`) | `connectors/host.py:117` (esquemas `INIT`, `GMAIL_CONNECT` y `EMPTY`). El Supervisor revisa la URL con `oauth.check_auth_url` antes de abrirla (`core/supervisor.py:315`) | **A** |
| 1.8 | Gateway ↔ `models_child.py` | lista de modelos | **Red** | `ai_gateway/models_child.py` | M |

**Arranque de los procesos:** el Supervisor lanza el Bridge, el Worker (AppContainer, `core/winsec.py:443`), el Gateway, el conector y `models_child`, con argumentos propios (`parse_args` en `connectors/host.py:248`, `core/security_bridge.py:847` y `ai_gateway/gateway.py:145`) y pipes heredados con `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`. Los argumentos solo llevan nombres de claves, nunca su valor. Por eso no hay ningún lanzador hecho a partir de datos externos (se confirma con una prueba en el paso 2, método 4).

## 2. Red

| # | Punto | Quién lo controla | Validación | Prioridad |
|---|---|---|---|---|
| 2.1 | Respuestas del proveedor de IA (`ai_gateway/http_client.py:110`) | **Red** | TLS verificado, host fijado por proveedor, límites de tamaño y tiempo, dialectos (`ai_gateway/dialects.py`) | **A** |
| 2.2 | Respuestas de Google: Gmail, tokens y revocación (`connectors/gmail/google_http.py:142` y `oauth.py:217-266`) | **Red** | TLS, hosts de Google fijados, `_token_response` | M |
| 2.3 | **Receptor local de OAuth** (`connectors/gmail/oauth.py:173`, `HTTPServer` en `127.0.0.1` con puerto aleatorio y `SO_EXCLUSIVEADDRUSE`) | **Local**: cualquier proceso del equipo puede conectarse mientras escucha | `_Handler.do_GET` (L133), `do_POST` rechazado y una sola respuesta. **Revisar:** la comprobación de `state`, el tamaño de la petición, los tiempos y que no sirva para un ataque CSRF de inicio de sesión | **A** |
| 2.4 | `provider add` con una `base_url` propia: decide **a qué host** puede conectarse el Gateway | Usuario (o alguien que engañe al usuario) | `ai_gateway/providers_config.py` (`parse`). **Revisar:** que sea solo `https`, el host, que no haya IP locales y las redirecciones | **A** |
| 2.5 | Descargas de la instalación (`tools/setup_runtime.py:45` y `tools/setup_gui.py:107`) | Red, una sola vez | Firmas y hashes fijados | B |

## 3. Archivos (`%LOCALAPPDATA%\Automato\data` y `gui-libs`)
Cualquier proceso del **mismo usuario** puede escribirlos. Ver en `THREAT_MODEL.md` qué entra en el alcance con un atacante local.

| # | Archivo y lector | Efecto si se manipula | Validación | Prioridad |
|---|---|---|---|---|
| 3.1 | Política (`core/permissions.py:204` y `293`), releída en cada ejecución por el conector | Relaja las reglas de envío | `parse_policy` estricta. Los cambios quedan en la auditoría `config` | **A** |
| 3.2 | Registro de aprobaciones usadas (`core/approvals.py:66`) | Repetir una aprobación (*replay*) | La aprobación caduca a los 300 s y la clave está solo en memoria | M |
| 3.3 | Límites de envío (`connectors/send_limits.py:57`), contadores del Bridge (`core/security_bridge.py:222`) y estado del límite de peticiones (`ai_gateway/rate_limit.py:26`) | Saltarse los límites | JSON leído. **Revisar:** qué pasa si el archivo está corrupto o falta (¿falla cerrado?) | M |
| 3.4 | Ajustes de la interfaz (`gui/settings.py:59`) y proveedores (`ai_gateway/providers_config.py:239`) | Cambiar la vía de envío o el proveedor | Analizador propio y auditoría `config` | M |
| 3.5 | Manifiesto y archivos de Qt (`gui/qt_loader.py:43` y `gui-libs`) | **Ejecutar código** dentro del Supervisor | Hoy solo se comprueba al instalar. **Paso 4:** SHA-256 en cada arranque | **A** |
| 3.6 | Adjuntos: el usuario elige el archivo (`gui/attachments_box.py:154`), se copia congelado (`core/attachments.py:255`) y se detecta el tipo por contenido, incluidos ZIP y OOXML (`core/attachments.py:119-185`) | El archivo puede ser hostil (bomba ZIP, OOXML con macros) | Tope de 25 MB, tipos por contenido y copia con hash (`attachments.py:276`) | **A** |
| 3.7 | Auditoría (`core/audit_log.py:117`, `--verify-audit`) | Ocultar rastros | Cadena HMAC y ancla en Credential Manager. Detecta la manipulación, pero no la impide | M |
| 3.8 | Registros `*-stderr.log` (`core/supervisor.py:129`) y `gui-errors.log` (`gui/app.py:45`) | Fuga de contenido (salida, no entrada) | **Paso 5:** que no guarden contenido | M |

## 4. Credential Manager (`core/secrets_store.py`, prefijo `Automato/`)
Secretos: `audit-hmac-key` y `audit-anchor/...` (`core/audit_log.py`), `provider/<id>/api-key` (`ai_gateway/gateway.py:76` y `cli.py:88`) y `gmail/oauth` (`connectors/gmail/account.py:28`). Cualquier proceso del mismo usuario los puede leer y escribir: es una limitación de Windows y está documentada. Prioridad **M**: revisar que un valor manipulado (JSON de `gmail/oauth`) no rompa el conector.

## 5. Interfaz, comandos y portapapeles
| # | Punto | Validación | Prioridad |
|---|---|---|---|
| 5.1 | Interfaz (`gui/`, dentro del Supervisor): tareas, correo manual, aprobación, Ajustes y adjuntos | Todo pasa por el Bridge (1.3). La aprobación la firma el Supervisor | M |
| 5.2 | Comandos `task`, `provider`, `gmail` y `--selfcheck` (`main.py:231-255`, `ai_gateway/cli.py:318` y `connectors/gmail/cli.py:223`) | Provisionales, **dentro del alcance del pentest** (recomendación 3) | M |
| 5.3 | Portapapeles: API key (`ai_gateway/clipboard.py:34` → `cli.py:36`) y secreto del cliente (`connectors/gmail/cli.py:112`) | `strip` y `valid_client_secret`. **Revisar:** el tamaño máximo y la validación de la API key | B |

## 6. Salidas peligrosas (`os.startfile`)
Abren URL o archivos con el programa que tenga asociado Windows. Son el punto más delicado si una URL no es la esperada.

| # | Dónde | Validación | Prioridad |
|---|---|---|---|
| 6.1 | Conector, `mail.open_compose` (`connectors/compose/backend.py:35`) | Prefijo fijo según la vía (`compose_links.VIAS`) y comprobación en L32 | **A** |
| 6.2 | Supervisor, URL de OAuth (`core/supervisor.py:61`) | `oauth.check_auth_url` | **A** |
| 6.3 | Ajustes, enlaces de ayuda (`gui/settings_page.py:80`) | Solo URL constantes | B |

## 7. Lo que NO existe (a confirmar con pruebas automáticas en el paso 2)
- No hay red fuera de `ai_gateway/http_client.py`, `connectors/gmail/google_http.py`, `connectors/gmail/oauth.py` (receptor en `127.0.0.1`) y `tools/` (solo para instalar).
  *Nota:* el plan solo citaba los dos primeros. La prueba debe admitir también el receptor de OAuth.
- No hay más procesos hijos que los de `core/winsec.py`.
- No hay lectura de Excel/CSV todavía: es de la Fase 6, así que no forma parte de esta superficie.
- No hay entrada por arrastrar y soltar, por el registro de Windows ni por el portapapeles fuera de los dos comandos de 5.3.

## Orden propuesto para el paso 2
1. Conector `check()` (1.5) y `startfile` (6.1, 6.2).
2. Bridge frente al Worker y al Gateway (1.1, 1.2).
3. Receptor de OAuth (2.3) y canal de control (1.7).
4. `base_url` de los proveedores (2.4).
5. Adjuntos (3.6) y política (3.1); los archivos de estado (3.3), que deben fallar cerrados.
6. Las búsquedas de la sección 7 convertidas en pruebas.

## 8. Superficie nueva de la Fase 6 (envíos por lotes · 2026-11-28)
| Entrada | Quién la controla | Frontera y defensas |
|---|---|---|
| Archivo CSV o XLSX | **Hostil**: lo elige el usuario, pero puede venir de cualquiera | Proceso lector **aislado** (`tables/reader_host.py`, AppContainer `Automato.TableReader` sin capacidades; Job de 384 MB, un proceso, 30 s). Límites de tamaño, descompresión, filas, columnas y celdas. XML con expat sin DTD ni entidades. El `.xls` y los archivos cifrados (OLE) se rechazan. Guarda estática de las importaciones de `tables/`. Fuzzing con `table_csv` y `table_xlsx`. |
| Respuesta del lector | Proceso que pudo ser comprometido | `core/table_reader.validate_table`: esquema cerrado y los mismos límites. Los errores llegan como códigos fijos, sin texto del archivo. |
| Tablas y lotes en disco | Usuario de Windows | DPAPI con una clave aleatoria por tabla o lote en Credential Manager; **borrado criptográfico**; ACL solo para el usuario y SYSTEM. Nada en claro, ni el nombre. Estado manipulado o dañado → se detecta. |
| Celdas en el correo (plantilla) | Hostil (archivo) | Misma validación que el conector. El destinatario sale solo de la columna del correo. **Por defecto, una celda con un enlace deja la fila en error** (`allow_cell_links`). Las filas con avisos se aprueban una a una. |
| Celdas que ve la IA | Hostil (inyección) | La IA solo ve la petición y las columnas elegidas, marcadas como datos y en una línea cada una (`batch_task_text`). **Nunca ve la dirección**: la fija el Bridge, y si la IA propone un destinatario, la fila se rechaza. |
| Lista firmada del lote | Supervisor (clave en memoria) | `approvals.sign_batch` con contexto propio. El conector verifica la firma, que el contenido coincida byte a byte con su fila, la hora mínima, la repetición (registro persistente), la política actual y los límites, incluido el tope de 400 al día. |
| Canal de control Supervisor→conector | Supervisor | Lista de mensajes fija (`batch_register`, `batch_send` y `batch_cancel`) y esquemas cerrados. El Bridge **no** puede mandarlos: su canal solo admite `execute`. El conector solo ejecuta en `run` y `handle_batch` (guarda estática). |
| E2: clave persistente de lotes | Usuario de Windows (I3) | Apagada por defecto. Al encenderla aparece un aviso de riesgo. Al apagarla se borra y se ofrece reiniciar para que el conector la olvide. |
| Agenda del correo manual | Hostil (nombres del archivo) | Solo direcciones válidas. Los nombres se muestran sin caracteres invisibles ni bidi. La dirección pasa por las comprobaciones de siempre. |
