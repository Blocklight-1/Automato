# Fase 5 — hallazgos de la revisión de seguridad (paso 2 · 2026-11-27)

Revisión de las fronteras con prioridad **A** de `ATTACK_SURFACE.md`. La han hecho Opus y búsquedas en el código; **no** es un pentest.
Gravedad: **Media** = se puede explotar con una condición realista · **Baja** = DoS local o robustez · **Info** = limitación documentada, sin cambio.

## Corregidos (cada uno con su prueba)

| # | Gravedad | Dónde | Problema | Arreglo | Prueba |
|---|---|---|---|---|---|
| H1 | **Media** | `core/supervisor.py` `_maybe_auto_send` | En el modo `auto_manual` ("correos manuales sin aprobación"), el Supervisor se fiaba del `origin: "user"` que le enviaba el Bridge y firmaba solo. Un Bridge comprometido podía hacer salir un correo con cualquier contenido haciéndolo pasar por manual. | El Supervisor guarda la huella (`content_hash` del `gmail.send` canónico) de cada correo manual que envía él mismo (`_remember_manual`). Solo firma solo si la huella coincide, y la consume; si no, la propuesta queda retenida con `manual_not_from_user`. | `tests/test_gmail_send.py` (`test_held_cases`; la prueba completa de `auto_manual` sigue pasando) |
| H2 | **Media** | `core/attachments.py` `_check_ooxml` | `z.read("[Content_Types].xml")[:1 MB]` descomprime la entrada entera antes de recortarla: un `.docx` de menos de 1 MB podía ocupar cientos de MB o GB de memoria en el Supervisor y en el conector. | Lectura en streaming (`z.open(...).read(1 MB)`). | `test_ooxml_bomb_is_read_in_streaming`: pico de memoria < 16 MB; falla sin el arreglo |
| H3 | Baja | `connectors/gmail/oauth.py` `_Handler` | El receptor local no tenía tiempo máximo por conexión: un programa local que abría la conexión sin enviar nada bloqueaba `handle_request()`. El inicio de sesión no caducaba nunca y el conector respondía `busy` hasta reiniciarse. | `timeout = 5` s por conexión. | `ReceiverStallTests` |
| H4 | Baja | `ai_gateway/providers_config.py` `validate_base_url` | Un puerto no numérico (`https://x.com:abc/`) lanzaba `ValueError` en lugar de un error de validación. | Se convierte en `bad_url`. | `BaseUrlTests.test_rejected` (con 3 casos nuevos) |

## Revisado sin hallazgos
- **Conector `check()`:** firma, caducidad, ventana, operación, política releída, forma canónica, hash, `auto` solo en `gmail.send`, un solo uso y límites. `Channel` solo admite `execute` (`allowed_in`), y todos los canales tienen su lista de tipos.
- **Aperturas con `os.startfile`:** los valores van codificados por completo (`quote(safe="")`), con un prefijo fijo por vía y tamaño máximo. La URL de OAuth se compara campo a campo (`check_auth_url`).
- **Interfaz:** todas las etiquetas y cuadros usan `Qt.PlainText` y el cuerpo se muestra en un `QPlainTextEdit`. Una propuesta no puede mostrar HTML distinto de lo que se firma. El Supervisor recalcula el hash antes de firmar.
- **Bridge frente al Worker y al Gateway:** saludo obligatorio, esquemas, roles, 3 llamadas por tarea y una a la vez, `origin` y adjuntos prohibidos a la IA, relleno de los marcadores **antes** de validar (solo en el asunto y el cuerpo) y `recipient_not_in_task` con límites de palabra.
- **Gateway:** sin redirecciones, sin proxy, TLS 1.2 como mínimo, origen fijado por ruta, hosts de Gmail y de Google prohibidos, y `http` solo en loopback.
- **Receptor de OAuth:** cabecera `Host` exacta (contra el *DNS rebinding*), `state` comparado en tiempo constante, una sola respuesta, `SO_EXCLUSIVEADDRUSE` y PKCE S256.
- **Archivos de estado:** `used_approvals` y `send_log` fallan cerrados. Los contadores del Bridge y del límite de peticiones se reinician si el archivo está dañado; es aceptable, porque borrarlo tiene el mismo efecto y lo que limita de verdad el envío es `send_log`.

## Limitaciones (Info, documentadas y sin cambio)
- **I1:** en `auto_all`, un Bridge comprometido puede hacer salir correos (`THREAT_MODEL.md`). Es inherente al modo que elige el usuario.
- **I2:** si el usuario pega en la tarea un texto de terceros con direcciones, la IA puede elegir cualquiera de ellas: todas "aparecen escritas en la tarea". La aprobación humana es la defensa.
- **I3:** un programa del **mismo usuario de Windows** puede editar `policy.json` y los demás archivos de estado, y leer Credential Manager. Está fuera de lo que Automato puede impedir (`ISOLATION_LIMITS.md`); la auditoría lo detecta.
- **I4:** en los `.docx`, `.xlsx` y `.pptx` no se analizan los objetos OLE incrustados (solo las macros).
- **I5:** un dominio en `base_url` que resuelva a una IP interna no se bloquea (solo las IP literales).

## Comprobaciones automáticas nuevas (`tests/test_static_guards.py`)
Analizan el código con `ast`, no con texto; los comentarios y las cadenas no cuentan. Se ha comprobado que cada una falla con una infracción a propósito.
1. **Red** solo en `ai_gateway/http_client.py`, `connectors/gmail/google_http.py` y `connectors/gmail/oauth.py` (receptor en `127.0.0.1`).
2. **Procesos y aperturas** solo en los archivos y con las llamadas revisados: winsec, supervisor, compose, Ajustes y `providers_service`.
3. **Auditoría** sin campos de contenido (`to`, `subject`, `body`, `email`, `token`...). Los `**kwargs` solo se admiten en 3 archivos revisados.
4. **Rutas de envío:** exactamente `gmail.create_draft`, `gmail.send` y `mail.open_compose`.
5. **`allow_loopback_http`:** ninguna llamada de producción lo activa.

---

# Paso 3 — robustez (fuzzing y pruebas negativas)

**Herramienta:** `tools/fuzz.py`, un solo programa sin dependencias. Se lanza con `python -I tools\fuzz.py [segundos_por_objetivo] [semilla]` y solo informa de los fallos; los reproductores quedan en `fuzz-out/`, que se ignora en git.
Muta entradas válidas y exige que cada función falle **solo con su error controlado**. Además comprueba que lo aceptado se puede volver a serializar y que `validate_proposal` es idempotente.

| Objetivo | Función | Casos (ejecución final, 90 s cada uno, semilla 3) |
|---|---|---|
| `strict_loads` | lector JSON del IPC | 2 870 890 |
| `channel` | `Channel.recv()` sobre un pipe real (cabecera, sobre, `seq`, tipos) | 303 149 |
| `validate` | `permissions.validate_proposal` (3 operaciones, adjuntos, 2 políticas) | 160 476 |
| `policy` | `permissions.parse_policy` | 1 243 538 |
| `attachments` | `attachments.detect` (docx, xlsx, zip, pdf, png, jpg, txt, csv; nombre y contenido cruzados) | 2 413 694 |

**Resultado final:** 6 991 747 casos y **0 fallos**, después de corregir los tres siguientes.

## Corregidos (cada uno con su prueba)

| # | Gravedad | Dónde | Problema | Arreglo | Prueba |
|---|---|---|---|---|---|
| H5 | **Media** | `common/ipc.py` `strict_loads` | `"\ud800"` escapado es JSON válido, pero no se puede codificar en UTF-8. Pasaba el lector y `canonical_dumps` (envíos y hashes) fallaba después con `UnicodeEncodeError`, una excepción que los bucles no esperan. Un Worker hostil **podría** tumbar así el hilo del Bridge que procesa sus mensajes; no se ha reproducido de punta a punta, porque se corrigió en la causa. Se encontró al revisar el objetivo `strict_loads`. | El lector rechaza el mensaje con `invalid_unicode`. | `test_ipc.py::test_lone_surrogate_escape` |
| H6 | Baja | `core/attachments.py` `_zip` | Un ZIP u OOXML con una "versión necesaria" no admitida lanzaba `NotImplementedError`. | Se rechaza con `content_mismatch`. | `test_damaged_or_unsupported_compression` (falla sin el arreglo) |
| H7 | Baja | `core/attachments.py` `_check_ooxml` | Datos deflate dañados en `[Content_Types].xml` lanzaban `zlib.error`. | Se rechaza con `content_mismatch`. | ídem |

H6 y H7 afectaban a la interfaz (al elegir el archivo) y al conector (`load`, que lo convierte en `backend_error`). No permiten saltarse ninguna comprobación: solo provocan errores sin controlar.

**Límite del fuzzing:** es aleatorio, sin guía por cobertura. No sustituye a un fuzzer como `atheris` en el pentest, y no cubre los objetivos que exigen el sistema completo (Bridge con Worker real, interfaz).

---

# Paso 4 — integridad de Qt en cada arranque

**Antes:** el código de Qt (`gui-libs`, 211 MB y 2 559 archivos) solo se comprobaba al instalar. Un programa local podía cambiar una DLL o añadir un plugin, y el Supervisor lo cargaba en el siguiente arranque.

**Ahora** (`gui/qt_loader.py` `verify_code`, que se llama en `load()` antes de importar Qt):
- **Ancla:** el SHA-256 de los dos `RECORD` de los wheels está fijado en el código (`RECORD_SHA256`). Cada `RECORD` trae a su vez el SHA-256 y el tamaño de cada archivo del wheel.
- **Qué se comprueba:** todos los `.dll`, `.pyd`, `.exe`, `.py`, `.pyc`, `.pyo`, `.pth` y `.conf`, en total 296 archivos y 168 MB. Primero el tamaño y después el SHA-256.
- **Archivos sobrantes:** cualquier archivo de código que no esté en el `RECORD` se rechaza; por ejemplo, una DLL añadida en `plugins/`, que Qt cargaría al recorrer la carpeta.
- **`.pyc`:** se borran los `__pycache__` y `load()` activa `sys.dont_write_bytecode`. Motivo: Python acepta un `.pyc` si coinciden la fecha y el tamaño de su `.py`, sin mirar el contenido. Se encontraron 4 `.pyc` regenerados por Python en la instalación de pruebas; dos de ellos ya no coincidían con el `RECORD` del wheel.
- **No se comprueban:** los archivos de datos (`.png`, `.qml`, `.qm`, `.json`...). Automato no usa QML; comprobarlos todos subiría el tiempo a unos 1,5 s.
- **Instalador:** `tools/setup_gui.py` hace la misma comprobación antes de dar la instalación por buena.

**Tiempo medido en esta sesión:** 0,72 s con la caché del disco caliente. **No medido:** el primer arranque después de reiniciar, con la caché fría y Defender analizando. Hashear la carpeta entera en frío tardó 19 s; el subconjunto de código debería tardar bastante menos, porque Qt lee al importar sus DLL principales. **Se medirá en la terminal real en el paso 6.**

**Pruebas:** `tests/test_gui.py::CodeIntegrityTests` cubre 9 casos sobre una carpeta sintética: intacta, datos cambiados, `__pycache__` borrado, DLL modificada con el mismo tamaño, `.py` de otro tamaño, plugin añadido, `.pth` añadido, archivo que falta y `RECORD` cambiado. Además comprueba la instalación real (en menos de 3 s y sin `__pycache__`).

**Límites:**
- Un programa del mismo usuario puede cambiar una DLL **después** de la comprobación y antes de cargarla (carrera TOCTOU), o editar `gui/qt_loader.py` en `C:\dev`. Esto detecta la manipulación simple y la corrupción, no a un atacante local decidido (`ISOLATION_LIMITS.md`).
- Al cambiar de versión de PySide6 hay que actualizar `RECORD_SHA256`. Si no se hace, la interfaz no arranca: falla cerrada.

---

# Paso 5 — limpieza

| Tema | Qué había | Qué se ha hecho | Prueba |
|---|---|---|---|
| Codificación rota | 17 líneas de comentarios y docstrings de `core/supervisor.py` con "PosiciÃ³n", "aprobaciÃ³n"... No había ningún texto visible en la interfaz. | Reparadas (cp1252 → UTF-8). Ya no quedan restos en `*.py`, `*.md` ni `*.json`. | búsqueda `Ã.|Â.|â€`: 0 resultados |
| Líneas unidas | Dos condiciones de `core/security_bridge.py` habían perdido su `\` y su salto de línea (`and                 body[...]`). Funcionaban, pero no se leían bien. | Restauradas. | — |
| **Contenido en `*-stderr.log`** | El volcado normal de una excepción sin capturar incluye su **mensaje**, que puede llevar un correo o un texto (p. ej., `KeyError('cliente@...')`). Además, el Bridge copiaba el stderr del Worker (hostil) tras ocultar solo los secretos. | `common/safe_errors.py`: en todos los procesos (Bridge, conector, Gateway, Worker y `models_child`) y en `gui-errors.log` solo se escribe el tipo, el código estable si lo hay y `archivo:línea:función`, nunca el mensaje. Del stderr del Worker, el Bridge solo copia las líneas con ese formato (`SAFE_LINE`); del resto anota únicamente cuántos bytes descartó. | `tests/test_safe_errors.py` (4 pruebas, una de ellas en un proceso hijo real) |
| Atajos de prueba | `allow_loopback_http` y los parámetros del Supervisor que solo usan las pruebas: `worker_script`, `connector_script`, `extra_sandbox_dirs`, `breaker_*`, `ac_name` y `url_opener`. | Revisados: producción no usa ninguno (`Supervisor(paths.production_data())`). La prueba automática del paso 2 se amplía de `allow_loopback_http` a todos. | `test_test_shortcuts_not_used_in_production` |

**Límite:** el Bridge recibe sus parámetros (`--worker-script`, `--breaker-max`...) del Supervisor, que siempre envía los de producción. Quien pueda lanzar el Bridge con otros parámetros ya ejecuta código como el usuario (`ISOLATION_LIMITS.md`).

---

# Paso 6 — verificación en la terminal real del usuario (2026-11-27)

Ejecutada con `tools/verify_real_terminal.py`, que lanza todo con `cwd=C:\dev\Automato` y guarda el resultado en `local-checks/phase5_real.log` (carpeta ignorada por git). No gasta IA ni envía nada.

| Comprobación | Resultado |
|---|---|
| Redirección de AppData | ninguna (`appdata_redirection: None`) |
| Integridad de Qt (instalación real) | 296 archivos OK en **0,79 s**; la segunda vez, 0,76 s. Los `RECORD` fijados coinciden con la instalación real. |
| `--selfcheck` | Bridge, Worker (AppContainer), Gateway (NVIDIA, listo) y conector (3 operaciones) en marcha |
| `--verify-audit` | las 5 cadenas OK (supervisor 288, bridge 443, connector 128, gateway 96 y config 128 entradas) |
| `tests/test_isolation.py` | 3 pruebas OK |
| Batería completa | 488 pruebas: 487 OK y 1 fallo **propio del entorno de verificación**: `test_no_new_process_launchers` revisó el propio `tools/verify_real_terminal.py`. Se excluyen de las comprobaciones `local-checks/` y `fuzz-out/` (carpetas locales ignoradas) y la prueba se repitió en la terminal real: OK. |

**Notas:**
- Los avisos `ConnectionAbortedError [WinError 10053]` de la salida ya existían antes de esta fase. Los produce el servidor HTTP simulado de `tests/test_ai_flow.py` cuando el cliente corta la conexión, y no hacen fallar ninguna prueba.
- **Arranque en frío sin medir:** los 0,79 s son de un proceso nuevo, pero sin reiniciar el equipo, así que la caché del disco puede estar caliente. Para medir el primer arranque tras reiniciar: reiniciar y ejecutar `tools/verify_real_terminal.py`, o abrir la interfaz y fijarse en lo que tarda.
