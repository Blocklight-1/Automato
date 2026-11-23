# Límites del aislamiento (Fase 1)

Este documento recoge lo que **sí** está implementado y verificado y lo que **no** lo está. Ninguna medida de la lista "no implementado" debe darse por existente.

## Implementado y verificado con pruebas automatizadas

Todo lo siguiente se ejecuta con procesos reales en `tests/test_isolation.py`. Una prueba de control ejecuta la misma sonda sin AppContainer y sí obtiene acceso, lo que demuestra que los bloqueos se deben al aislamiento y no a un fallo de la sonda.

| Intento desde el AI Worker | Resultado |
|---|---|
| Leer el token del conector (`data/connector/token.json`) | Bloqueado |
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
9. **Red en la Fase 2:** el Worker seguirá sin red. El AI Gateway sí tendrá red, y su limitación a un único host será lógica (código), no del sistema operativo.
10. **Windows 10:** no probado.
