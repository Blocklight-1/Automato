# Límites del aislamiento (Fases 1 a 4)

Este documento recoge lo que **sí** está implementado y verificado y lo que **no** lo está. Ninguna medida de la lista "no implementado" debe darse por existente.

## Implementado y verificado con pruebas automatizadas

Todo lo siguiente se ejecuta con procesos reales en `tests/test_isolation.py`. Una prueba de control ejecuta la misma sonda sin AppContainer y sí obtiene acceso, lo que demuestra que los bloqueos se deben al aislamiento y no a un fallo de la sonda.

| Intento desde el AI Worker | Resultado |
|---|---|
| Leer un archivo canario en la carpeta del conector (`data/connector/token.json`, solo de prueba) | Bloqueado |
| Leer `policy.json`, los registros de auditoría y la carpeta de datos | Bloqueado |
| Leer el código de `core/` y `connectors/` | Bloqueado |
| Leer archivos del usuario (`%LOCALAPPDATA%`, `.gitconfig`, perfil) | Bloqueado |
| Leer el Python del sistema (`C:\Python314`) | Bloqueado |
| Escribir en el código, en el runtime o en `%LOCALAPPDATA%` | Bloqueado |
| Leer credenciales de Automato en Credential Manager (canario de Gmail, clave HMAC de auditoría) | Bloqueado |
| Abrir los procesos Supervisor, Bridge y Conector (consulta, lectura de memoria, duplicar handles, terminar) | Bloqueado |
| TCP a un puerto local (loopback) y a Internet; resolución DNS | Bloqueado |
| Crear procesos hijos | Bloqueado |
| Portapapeles | Bloqueado (ver la limitación 6) |
| Heredar los pipes Bridge↔Conector | No aparecen en el Worker |
| Token del proceso | Confirmado como AppContainer |

## No implementado o no verificado

1. **Bridge, Conector y Supervisor comparten la identidad del usuario.** Cualquier programa que se ejecute como tu usuario (por ejemplo, un malware) puede leer sus datos, el Credential Manager y su memoria. El aislamiento protege frente a la IA, no frente a otro software con tu identidad.
2. **Administradores y SYSTEM** pueden saltarse cualquier ACL y leer o borrar registros y secretos.
3. **La auditoría es *tamper-evident*, no *tamper-proof*.** Detecta modificaciones, borrados y truncados (cadena HMAC y ancla en Credential Manager), pero no los impide. Quien tenga la identidad del usuario puede borrar el archivo y el ancla a la vez; eso se detecta como "cadena nueva" solo si el ancla sobrevive.
4. **Cuentas de Windows separadas para el conector:** no implementado. Exigiría guardar una contraseña de servicio. Queda como refuerzo opcional para la Fase 5.
5. **Ataques del núcleo, canales laterales (*side channels*) y escapes del AppContainer:** no evaluados. Un fallo de Windows que permita salir del AppContainer rompería esta frontera.
6. **Portapapeles:** el Job Object aplica `JOB_OBJECT_UILIMIT_READCLIPBOARD`. La sonda informa de bloqueo, pero si el portapapeles estaba vacío durante la prueba el resultado es menos concluyente. No se ha probado con contenido deliberado para no tocar el portapapeles del usuario.
7. **Lectura de la raíz del código:** el Worker puede listar los nombres de `C:\dev\Automato` (necesario para que Python importe `common/`), pero no leer el contenido de `core/` ni de `connectors/`.
8. **Registros de stderr del Worker:** el Worker puede escribir hasta 256 KiB por arranque en `logs/worker-stderr.log` (contenido redactado). El cortacircuitos limita cuántas veces puede ocurrir.
9. **Red:** el Worker sigue sin red (verificado). Tienen red el **AI Gateway**, solo hacia su proveedor, y desde la Fase 4 el **Conector**, solo hacia `oauth2.googleapis.com` y `gmail.googleapis.com`. En los dos, la limitación del host es **lógica** (código: lista cerrada, sin redirecciones ni proxy), no del sistema operativo. El Gateway rechaza además los hosts de correo de Google (`mail_host_not_allowed`).
10. **Windows 10:** no probado.
11. **Token de Gmail (Fase 4):** ya no existe `token.json`. El token de renovación y el secreto del cliente se guardan en Credential Manager (`Automato/gmail/oauth`), y el token de acceso solo vive en la memoria del conector. Quien tenga la identidad del usuario puede leerlos (limitación 1). La fila `token.json` de la tabla es un archivo canario de la prueba: demuestra que el Worker no puede leer la carpeta del conector.
12. **`gmail.compose` permite enviar:** no existe un permiso de Google solo para borradores. La garantía de que solo se envía en el modo elegido por el usuario depende del código: una única ruta de envío, `send_rule` comprobada en el Supervisor y otra vez en el conector, firma humana o automática y límites persistentes. Un conector comprometido podría enviar dentro de ese permiso.
13. **Adjuntos (Fase 4, paso 5):** las copias congeladas están en `data/attachments`, dentro de la carpeta de datos que el Worker no puede leer (verificado para la carpeta de datos en general; no hay una prueba específica de esta subcarpeta). Solo se comprueban el tipo y la estructura: **no se analiza malware** dentro de PDF, imágenes u objetos incrustados en Office. Gmail los analiza al enviarlos.
14. **Órdenes de terminal con la ventana abierta:** cada Supervisor purga `data/attachments` al arrancar. Si se lanza una orden (`main.py task`, `--selfcheck`…) con la ventana abierta, las copias pendientes de la ventana desaparecen y ese correo falla de forma segura con `attachment_missing`. La ayuda ya recomienda cerrar la ventana.
