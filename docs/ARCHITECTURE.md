# Arquitectura de Automato (estado: Fase 4 cerrada)

## Procesos

```
┌──────────────────── Usuario de Windows (integridad media) ─────────────────────┐
│  Supervisor + interfaz Qt (main.py · core/supervisor.py · gui/)                │
│   │ Job Object KILL_ON_JOB_CLOSE (si muere, mueren todos)                      │
│   │ firma las aprobaciones (clave solo en memoria)                             │
│   ├── control (stdin/stdout) ──► Security Bridge (core/security_bridge.py)     │
│   └── control de la cuenta de Gmail (stdin/stdout) ──► Conector                │
│                                                                                │
│  Security Bridge ── pipes anónimos heredados ──┬──► AI Gateway (ai_gateway/)   │
│                                                │     red: SOLO el proveedor IA │
│                                                └──► Conector (connectors/)     │
│                                                      red: SOLO Google (Gmail)  │
└───┼────────────────────────────────────────────────────────────────────────────┘
    ▼
  AI Worker (ai_engine/worker.py) — AppContainer SIN capabilities
  Job propio: 1 proceso, 512 MB, sin UI. Sin red, sin archivos del usuario,
  sin Credential Manager, sin portapapeles. Lee solo: runtime, common/, ai_engine/
```

| Proceso | Identidad | Red | Puede hablar con | Secretos que conoce |
|---|---|---|---|---|
| Supervisor (con la interfaz) | usuario | no | Bridge (control); Conector (clave inicial y control de la cuenta) | clave de aprobación (memoria); secreto del cliente de Google solo mientras se conecta |
| Security Bridge | usuario | no | Supervisor, Worker, Gateway, Conector | ninguno (no conoce la clave de aprobación) |
| AI Worker | AppContainer `Automato.AIWorker` | **no** (verificado) | solo el Bridge | ninguno |
| AI Gateway | usuario | sí, solo el host del proveedor activo (límite lógico, en código) | solo el Bridge | API key del proveedor (Credential Manager) |
| Conector | usuario | sí, solo `oauth2.googleapis.com` y `gmail.googleapis.com` (límite lógico, en código) | Bridge (operaciones); Supervisor (control de la cuenta) | clave de aprobación; token de Gmail (renovación en Credential Manager, acceso en memoria) |

## Flujo de una operación

1. El usuario escribe una tarea, o un correo manual, en la interfaz. El Supervisor la pasa al Bridge, con la vía de entrega y, si los hay, los **metadatos** de los adjuntos.
2. **Tarea con IA:** el Bridge envía al Worker **solo el texto**. El Worker puede pedir hasta 3 llamadas al modelo (`llm_request`, una a la vez) y el Bridge las reenvía al Gateway. Al final, el Worker devuelve una **propuesta** (`operation`, `args`, `summary`).
3. **El Bridge valida:**
   - el sobre del protocolo y que la tarea la emitió él para este Worker;
   - la lista de operaciones: la IA solo puede proponer `gmail.create_draft`, sin `origin` ni `attachments`;
   - **el destinatario debe aparecer en el texto del usuario** (`recipient_not_in_task`);
   - rellena `[TU NOMBRE]`, `[EMPRESA]`… con los datos de Ajustes, si el usuario lo activó;
   - añade los adjuntos de la tarea;
   - la política y el contenido (`permissions.validate_proposal`);
   - la vía (Gmail web, Outlook web, mailto o "Borrador en Gmail") y el **modo de envío** (borrador o `gmail.send`);
   - los límites.
4. Si es válida, la deja **pendiente** con su contenido canónico, su SHA-256 y su caducidad (300 s).
5. **El Supervisor decide y lo anuncia** (`SEND_DECISIONS`): necesita aprobación, envío automático programado o retenido (con avisos, con adjuntos, en pausa…).
6. **Aprobación:**
   - **Humana:** la interfaz muestra el contenido canónico. Al aprobar, el Supervisor recalcula el hash y firma `HMAC(clave, id | hash | caducidad | humana)`.
   - **Automática** (solo en los modos que el usuario eligió): el Supervisor firma con la marca `auto` cuando termina el margen para deshacer.
7. El Bridge comprueba el id, el hash, la caducidad y el estado, y lo reenvía al conector.
8. **El conector vuelve a comprobarlo todo:**
   - firma (humana o automática), caducidad, operación;
   - validación completa con la **política actual**;
   - contenido canónico, hash, un solo uso (registro persistente);
   - en `gmail.send`: `send_rule` (modo, origen, avisos, pausa, adjuntos) y los límites por hora y día (`send_log.json`).

   Solo entonces actúa: crea el borrador, envía o abre el correo preparado.
9. **Adjuntos:** el conector lee la copia congelada por su huella y vuelve a comprobar el tamaño, la huella y el tipo. Después sube el correo con `uploadType=media`.

## Canal de la cuenta de Gmail (Supervisor ↔ Conector)

- Mensajes cerrados: `init` (clave de aprobación), `gmail_connect`, `gmail_cancel`, `gmail_disconnect`, `gmail_status`, `gmail_state` y `gmail_auth_url`. Ni el Bridge ni la IA lo ven.
- **OAuth de escritorio con PKCE (S256) y `state`:** el conector abre un receptor de un solo uso en `127.0.0.1` (puerto aleatorio, `SO_EXCLUSIVEADDRUSE`, 300 s).
- El Supervisor **vuelve a comprobar la URL** de Google antes de abrir el navegador: host, ruta, exactamente 7 parámetros y permiso `gmail.compose`.
- Se exige que el permiso concedido sea exactamente `gmail.compose`. Desconectar revoca en Google y borra el token. `invalid_grant` lleva al estado "reconectar".

## Protocolo (common/ipc.py)

- Trama: 4 bytes de longitud (big-endian) y JSON UTF-8. La longitud se comprueba antes de leer.
- Sobre exacto: `{"v":1,"seq":n,"type":t,"body":{}}`, con `seq` estrictamente consecutivo y tipos permitidos por canal.
- JSON estricto: sin claves duplicadas, sin NaN/Infinity, sin decimales, enteros de hasta 15 dígitos, profundidad máxima de 8.
- Límites por canal:
  - Worker↔Bridge: 64 KiB;
  - control del Bridge: 256 KiB;
  - conector y Gateway: 128 KiB;
  - control de la cuenta de Gmail: 8 KiB de entrada y 4 KiB de salida.

  Los adjuntos **nunca** viajan por los canales: solo sus metadatos.
- Cualquier violación del Worker → se mata el proceso y se reinicia con espera exponencial. Con 3 incidentes en 10 minutos salta el cortacircuitos.

## Decisiones (ADR resumidas)

| # | Decisión | Motivo |
|---|---|---|
| 1 | AppContainer para el Worker | Es el aislamiento más fuerte disponible en Windows 11 Home sin contraseñas ni administrador. |
| 2 | Python embebido oficial en `%LOCALAPPDATA%\Automato\runtime` | El AppContainer necesita permiso de lectura sobre el intérprete. Así no se modifican los permisos de `C:\Python314`. Las firmas Authenticode se verifican al instalar. |
| 3 | Pipes anónimos heredados con `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` | No existe ningún endpoint con nombre, y cada hijo recibe solo sus handles. |
| 4 | Aprobación firmada por el Supervisor y verificada por el conector | Un Bridge comprometido no puede fabricar ni alterar aprobaciones. |
| 5 | Validador propio, sin Pydantic ni jsonschema | Control exacto y ninguna dependencia binaria. |
| 6 | `unittest` (biblioteca estándar) | Sin dependencias externas. |
| 7 | Sin `orchestrator.py` | El flujo se reparte entre el Bridge (validación y estado) y el Supervisor (procesos y usuario). |
| 8 | `common/` separado de `core/` | El Worker solo puede leer `common/` y `ai_engine/`. |
| 9 | AI Gateway aparte (Fase 2) | El Worker sigue sin red; las API keys y las llamadas al proveedor están en otro proceso, limitado al host configurado. El Gateway rechaza los hosts de correo de Google. |
| 10 | Interfaz Qt dentro del Supervisor (Fase 3) | Lo que el usuario ve es lo que el Supervisor firma, sin otro proceso intermedio. PySide6 se instala verificando hashes y firmas, y nunca en el Python del Worker. |
| 11 | El **conector** habla con Google, nunca la IA ni el Gateway (Fase 4) | Regla del usuario: la IA no interactúa jamás con la API de Gmail. Cliente HTTPS propio con lista cerrada de hosts y sin redirecciones ni proxy. |
| 12 | Proyecto de Google propio del usuario, en "Personal mode" | El repositorio no incluye ningún cliente ni clave de Google; sin verificación de Google ni caducidad de 7 días. |
| 13 | Firma **humana o automática** y `send_rule` comprobada dos veces | `gmail.compose` permite enviar. La garantía de "solo en el modo elegido" está en el código: Supervisor y conector, con la política guardada por el usuario. |
| 14 | El relleno de datos del usuario lo hace el **Bridge**, antes de validar | Los filtros y el hash cubren el texto final; los datos no se envían a la IA. |
| 15 | Adjuntos: **copia congelada por SHA-256**, solo metadatos por los canales | Lo aprobado es exactamente lo que se envía; los archivos no pasan por la IA ni por el Bridge; el conector no recibe rutas. |

## Ubicaciones

- **Código:** `C:\dev\Automato`. ACL solo para el usuario y SYSTEM. El AppContainer tiene lectura sobre `common/` y `ai_engine/` y solo puede listar la raíz.
- **Datos:** `%LOCALAPPDATA%\Automato\data\`, con ACL solo para el usuario y SYSTEM y sin herencia:
  - `audit/`;
  - `config/policy.json`;
  - `state/`;
  - `logs/`;
  - `connector/`: aprobaciones usadas y `send_log.json`;
  - `attachments/`: copias congeladas, de corta vida.
- **Interfaz:** `%LOCALAPPDATA%\Automato\gui-libs` (PySide6-Essentials).
- **Secretos:** Windows Credential Manager, con prefijo `Automato/`: claves de los proveedores, `gmail/oauth` (cliente, secreto, token de renovación y cuenta), clave y anclas de la auditoría.
