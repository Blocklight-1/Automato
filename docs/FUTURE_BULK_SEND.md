# Requisito futuro: envío automático de correos desde un Excel

Lo pidió el usuario el 2026-11-23. **No se implementa todavía**, pero las Fases 3 y 4 deben diseñarse para que encaje sin rehacerlas.

## Qué se quiere
Un Excel con una fila por correo: qué se quiere pedir, dirección, nombre de contacto, hora de envío y otros detalles. Automato redacta cada correo con IA y **lo envía automáticamente** a la hora indicada a través de la API de Gmail.

## Choque con las reglas actuales (hay que decidirlo conscientemente)
Hoy Automato **nunca envía**: solo crea borradores, y cada uno necesita una aprobación expresa. El envío automático cambia ese principio. La propuesta para no perder seguridad es esta:

1. **Aprobación por lote, no por correo.**
   - Automato lee el Excel, redacta todos los correos y los muestra en una tabla de revisión.
   - El usuario revisa y aprueba **el lote completo**: el Supervisor firma el hash del lote con sus filas, destinatarios, textos y horas.
   - Una vez aprobado, el lote no cambia: si se edita una fila, se vuelve a aprobar.
2. **Destinatarios solo del Excel.** Es la misma idea que la regla `recipient_not_in_task`: la IA no puede añadir ni cambiar direcciones, solo redactar el texto.
3. **Límites:** correos por lote, por hora y por día, configurables y por debajo de los límites de Google. Debe poder pararse en cualquier momento.
4. **Registro de auditoría** de cada envío (hash, destinatario y hora), sin contenido.
5. **Operación nueva en la lista blanca:** `gmail.send`, separada de `gmail.create_draft`, de modo que pueda desactivarse.

## Puntos técnicos que hay que verificar cuando llegue el momento
- **Permiso de Google:** comprobar en la documentación oficial si `gmail.compose` permite enviar o hace falta `gmail.send`, y pedir el mínimo necesario.
- **Límites diarios de envío de Gmail** para la cuenta del usuario (gratuita o Workspace).
- **Hora programada:** no consta que la API de Gmail permita programar envíos, así que lo haría Automato. Eso obliga a tener la aplicación abierta o a usar el Programador de tareas de Windows. Hay que decidirlo.
- **Lectura del Excel:**
  - Un `.xlsx` es un ZIP con XML y se puede leer con la biblioteca estándar, solo los valores, ignorando fórmulas y macros. Otra opción es justificar la dependencia `openpyxl` (licencia MIT).
  - El contenido del Excel es **dato no fiable**: es una vía para inyectar instrucciones a la IA, igual que el texto de la tarea.
- **Legal (RGPD/LSSI):** los correos comerciales a destinatarios sin relación previa pueden necesitar su consentimiento. Para el usuario de una empresa en España conviene revisarlo.

## Impacto en las próximas fases
- **Fase 3 (interfaz):** dejar previsto un apartado de "Lotes" (importar, revisar en tabla, aprobar y seguir los envíos), aunque se active más tarde.
- **Fase 4 (Gmail):** diseñar el conector y el inicio de sesión de forma que añadir `gmail.send` sea ampliar la lista blanca, no rehacerlo.
- Probablemente sea una **Fase 6** propia, después del pentesting de la versión de solo borradores. Así se audita primero lo más seguro.
