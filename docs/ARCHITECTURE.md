# Arquitectura de Automato (estado: Fase 1)

## Procesos

```
┌──────────────── Usuario de Windows (integridad media) ─────────────────┐
│  Supervisor (main.py · core/supervisor.py)  ← interfaz en la Fase 3    │
│   │ Job Object KILL_ON_JOB_CLOSE (si muere, mueren todos)              │
│   │ stdin/stdout = canal de control                                    │
│   ▼                                                                    │
│  Security Bridge (core/security_bridge.py)                             │
│   │ pipes anónimos A                │ pipes anónimos B (heredados)     │
└───┼─────────────────────────────────┼──────────────────────────────────┘
    ▼                                 ▼
  AI Worker (ai_engine/worker.py)   Conector (connectors/host.py)
  AppContainer SIN capabilities     Usuario normal. Único proceso que
  Job: 1 proceso, 512 MB, sin UI    tendrá acceso a Gmail (Fase 4).
  Lee solo: runtime, common/,       Recibe la clave de aprobación del
  ai_engine/                        Supervisor por stdin al arrancar.
```

| Proceso | Identidad | Puede hablar con | Secretos que conoce |
|---|---|---|---|
| Supervisor | usuario | Bridge (control), Conector (solo la trama inicial) | clave de aprobación (memoria) |
| Security Bridge | usuario | Supervisor, Worker, Conector | ninguno (no conoce la clave de aprobación) |
| AI Worker | AppContainer `Automato.AIWorker` | solo el Bridge | ninguno. En la Fase 2 tampoco: las API keys irán al AI Gateway |
| Conector | usuario | Bridge (y la trama inicial del Supervisor) | clave de aprobación; token de Gmail en la Fase 4 |

## Flujo de una operación

1. El usuario envía una tarea → Supervisor → Bridge (máx. 8 000 caracteres) → Worker.
2. El Worker responde con una **propuesta** (`operation`, `args`, `summary`).
3. El Bridge valida: sobre del protocolo, que la tarea la emitió él y es de este Worker, lista de operaciones, política del usuario, contenido (`permissions.validate_proposal`) y límites (propuestas por tarea, pendientes, cupo diario).
4. Si es válida, la normaliza (contenido canónico), calcula su SHA-256 y la deja **pendiente** con caducidad (300 s por defecto).
5. El Supervisor muestra el contenido canónico. Si el usuario aprueba, recalcula el hash y firma `HMAC(clave, id|hash|caducidad)`.
6. El Bridge comprueba id, hash, caducidad y estado, y reenvía al conector.
7. El conector **vuelve a comprobarlo todo**: firma, caducidad, operación soportada, validación completa con la política actual, que el contenido sea canónico, el hash y que la aprobación no se haya usado (registro persistente). Solo entonces actúa.

## Protocolo (common/ipc.py)

- Trama: 4 bytes de longitud (big-endian) seguidos de JSON UTF-8. La longitud se comprueba antes de leer.
- Sobre exacto: `{"v":1,"seq":n,"type":t,"body":{}}`, con `seq` estrictamente consecutivo.
- JSON estricto: sin claves duplicadas, sin NaN/Infinity, sin decimales, enteros de hasta 15 dígitos, profundidad máxima de 8.
- Límites por canal: Worker→Bridge 64 KiB; control 256 KiB; conector 128 KiB.
- Cualquier violación del Worker → se mata el proceso y se reinicia con espera exponencial. Con 3 incidentes en 10 minutos se activa el cortacircuitos: el Worker queda desactivado hasta que el usuario lo reactiva.

## Decisiones (ADR resumidas)

| # | Decisión | Motivo |
|---|---|---|
| 1 | AppContainer para el Worker | Es el aislamiento más fuerte disponible en Windows 11 Home sin contraseñas ni administrador. |
| 2 | Python embebido oficial en `%LOCALAPPDATA%\Automato\runtime` | El AppContainer necesita permiso de lectura sobre el intérprete. Así no se modifican los permisos de `C:\Python314`. Las firmas Authenticode se verifican al instalar. |
| 3 | Pipes anónimos heredados con `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` | No existe ningún endpoint con nombre que otro proceso pueda abrir, y cada hijo recibe solo sus handles. |
| 4 | Aprobación firmada por el Supervisor y verificada por el conector | Un Bridge comprometido no puede fabricar ni alterar aprobaciones. |
| 5 | Validador propio, sin Pydantic ni jsonschema | Control exacto de lo que se acepta y ninguna dependencia binaria. |
| 6 | `unittest` (biblioteca estándar) en lugar de pytest | Fase 1 sin ninguna dependencia externa. |
| 7 | Sin `orchestrator.py` | El flujo queda repartido entre el Bridge (validación y estado) y el Supervisor (procesos y usuario). Un orquestador añadiría una capa sin función propia. |
| 8 | `common/` separado de `core/` | El Worker solo puede leer `common/` (protocolo) y `ai_engine/`. No puede leer `core/` (Bridge, permisos) ni `connectors/`. |
| 9 | AI Gateway (Fase 2) | El Worker seguirá sin red. Las llamadas al proveedor y las API keys estarán en un proceso aparte, limitado al host configurado. |

## Ubicaciones

- Código: `C:\dev\Automato`. ACL solo para el usuario y SYSTEM; el AppContainer tiene lectura sobre `common/` y `ai_engine/` y solo puede listar la raíz.
- Datos: `%LOCALAPPDATA%\Automato\data\` (`audit/`, `config/policy.json`, `state/`, `logs/`, `connector/`). ACL solo para el usuario y SYSTEM, sin herencia.
- Secretos: Windows Credential Manager, con prefijo `Automato/`.
