# Modelo de amenazas (Fase 1)

## Activos

- Credenciales de Gmail (Fase 4): token OAuth y `client_secret`.
- API keys de los proveedores de IA (Fase 2).
- La capacidad de crear borradores en nombre del usuario.
- La clave de aprobación (solo en memoria) y la clave HMAC de la auditoría.
- La integridad de los registros de auditoría.
- La política del usuario (`policy.json`).

## Actores hostiles considerados

| Actor | Capacidad supuesta | Defensas |
|---|---|---|
| **Proveedor de IA malicioso o comprometido** | Controla todo lo que devuelve el modelo | Las respuestas solo pueden ser propuestas; validación estricta; aprobación humana; el Worker no tiene red, secretos ni acceso a archivos |
| **Prompt injection** (texto de terceros que llega a la IA) | Hace que la IA proponga acciones dañinas | Lista cerrada de operaciones; filtros de contenido; avisos visibles; el usuario aprueba el contenido exacto |
| **Worker comprometido** (ejecución arbitraria dentro del AppContainer) | Ejecuta código como el Worker | AppContainer sin capabilities; Job Object; solo dispone de un canal con el Bridge; el Bridge lo trata como hostil |
| **Bridge comprometido** | Envía cualquier cosa al conector | El conector verifica la firma de aprobación, que el Bridge no puede generar, y revalida todo |
| **Repetición o manipulación de aprobaciones** | Reutiliza o altera una aprobación | La firma cubre id, hash y caducidad; registro persistente de aprobaciones usadas |
| **Manipulación de registros** | Edita o borra la auditoría | Cadena HMAC, ancla y ACL. Detecta, no impide |

## Fuera del alcance de la Fase 1

- Malware que se ejecute con la identidad del usuario o como administrador.
- Acceso físico al equipo y equipos ya comprometidos.
- Compromiso de la cadena de suministro: Python embebido (se verifica su firma) y, más adelante, dependencias de terceros.
- Phishing de la aprobación: que el usuario apruebe un contenido dañino aunque se le muestre correctamente. La Fase 3 lo mitigará con una presentación clara y avisos.
- Ataques contra Gmail o Google.
