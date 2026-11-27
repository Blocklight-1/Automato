# Modelo de amenazas (estado: Fase 4 cerrada)

## Activos

- **La capacidad de crear borradores y de ENVIAR correos** desde la cuenta de Gmail del usuario (`gmail.compose`, que en Google incluye enviar).
- Credenciales de Gmail: token de renovación y secreto del cliente (Credential Manager), y token de acceso (memoria del conector).
- API keys de los proveedores de IA (Credential Manager; solo las usa el AI Gateway).
- La clave de aprobación (solo en memoria) y la clave HMAC de la auditoría.
- Los **archivos que el usuario adjunta** (copias congeladas en `data/attachments`).
- Los datos personales de Ajustes (nombre, empresa, cargo) y los destinatarios.
- La integridad de los registros de auditoría y de la política del usuario (`policy.json`), incluidos el modo de envío y sus límites.

## Actores hostiles considerados

| Actor | Capacidad supuesta | Defensas |
|---|---|---|
| **Proveedor de IA malicioso o comprometido** | Controla todo lo que devuelve el modelo | Sus respuestas solo pueden ser propuestas de `gmail.create_draft`. Validación estricta y aprobación humana (o un modo automático que eligió el usuario, con reglas). El Worker no tiene red, secretos ni archivos. |
| **Prompt injection** (texto de terceros que llega a la IA) | Hace que la IA proponga acciones dañinas | Lista cerrada de operaciones. **El destinatario debe estar escrito por el usuario.** Filtros de código, enlaces e invisibles, y avisos visibles. **Un correo con avisos nunca sale solo.** El usuario aprueba el contenido exacto. |
| **IA que intenta enviar o adjuntar** | Propone `gmail.send`, un `origin` o `attachments` | Rechazo en el Bridge (`operation_not_allowed_for_ai`, `origin_not_allowed`, `attachments_not_allowed_for_ai`). El envío y los adjuntos solo los decide el usuario. |
| **Worker comprometido** (ejecución arbitraria en el AppContainer) | Ejecuta código como el Worker | AppContainer sin capabilities, Job Object y un solo canal con el Bridge, que lo trata como hostil. Cortacircuitos. |
| **Bridge comprometido** | Envía cualquier cosa al conector o propone pendientes falsos al Supervisor | El conector verifica la firma, que el Bridge no puede generar, y revalida todo con la política guardada. Los adjuntos se leen por su huella firmada, nunca por una ruta. En `auto_manual`, el Supervisor solo firma solo los correos cuya huella coincide con un correo manual que **él mismo** envió (`manual_not_from_user`, Fase 5). **Límite:** en `auto_all` un Bridge comprometido sí puede hacer salir correos sin revisión; es el riesgo que acepta quien activa ese modo. |
| **Repetición o manipulación de aprobaciones** | Reutiliza una aprobación, la altera o convierte una automática en humana | La firma cubre id, hash, caducidad y **tipo (humana o automática)**. Registro persistente de aprobaciones usadas. |
| **Abuso del envío automático** (modos `auto_manual` / `auto_all`) | Hace salir correos sin revisión | Apagado por defecto; `auto_all` exige un aviso y una casilla. Margen para deshacer, límites por hora y día, pausa inmediata. Retención si hay avisos o adjuntos. Reglas comprobadas en el Supervisor **y** en el conector. Solo con la app abierta. |
| **Adjunto malicioso o disfrazado** | Un ejecutable renombrado, macros, un ZIP con programas, archivos con contraseña o una bomba ZIP | El tipo se comprueba por el contenido, leyendo en streaming y con topes (Fase 5). Office sin macros (los objetos OLE incrustados no se analizan). ZIP opcional, sin cifrado, sin tipos que bloquea Gmail (con nombres normalizados) ni comprimidos anidados. 25 MB en total. |
| **Cambio del adjunto después de aprobarlo** | Sustituye el archivo entre la aprobación y el envío | Copia congelada, firmada por su SHA-256. El conector comprueba el tamaño, la huella y el tipo antes de enviar. |
| **Inyección de cabeceras** | Añade `Bcc`, destinatarios o cabeceras por el destinatario, el asunto o el nombre de un adjunto | Validación en el Bridge y otra vez en el conector: una única dirección canónica, sin caracteres de control ni separadores de línea. Nombres de archivo limpios (RFC 2231). |
| **Ataques al inicio de sesión con Google** | `state` falso, respuesta repetida, URL manipulada, permiso de más | PKCE (S256), `state` en tiempo constante, receptor de un solo uso con comprobación de Host. El Supervisor revalida la URL antes de abrirla. Se exige el permiso exacto `gmail.compose`; si no, se revocan los tokens recibidos. |
| **Redirección o salida de red no prevista** | Lleva al conector o al Gateway a otro host | Cliente propio con hosts fijos, sin redirecciones ni proxy del entorno, TLS 1.2 o superior. El Gateway rechaza los hosts de correo de Google. |
| **Manipulación de registros o de la política** | Edita o borra la auditoría o `policy.json` | Cadena HMAC con ancla y ACL: detecta, no impide. `policy.json` se valida al cargarlo; uno inválido no se carga y nada sale solo. Los cambios de Ajustes se auditan en la cadena `config`. |

## Fuera del alcance (hasta el pentesting de la Fase 5)

- **Malware con la identidad del usuario o como administrador:** puede leer el token de Gmail en Credential Manager, cambiar `policy.json` (el cambio quedaría auditado) o enviar desde un conector comprometido dentro de `gmail.compose`.
- **Malware dentro de archivos válidos** (PDF, imágenes, objetos incrustados en Office): no se analiza; lo hace Gmail.
- Acceso físico al equipo y equipos ya comprometidos.
- Compromiso de la cadena de suministro: Python embebido y PySide6 se verifican con firma y hash al instalarlos.
- **Phishing de la aprobación:** que el usuario apruebe un contenido dañino aunque se le muestre correctamente. Se mitiga con una presentación clara, avisos, el bloqueo inicial del botón y la retención en los modos automáticos.
- Ataques contra Gmail o Google, y la caducidad o revocación del token por parte de Google.
- Uso indebido por el propio usuario: envíos masivos o comerciales sin consentimiento (LSSI/RGPD). Habrá un aviso en la Fase 6.
