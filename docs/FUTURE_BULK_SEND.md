# Requisito futuro: envío automático de correos desde un Excel

Lo pidió el usuario el 2026-11-23. **No se implementa todavía**, pero las Fases 3 y 4 deben diseñarse para que encaje sin rehacerlas.

## Qué se quiere
Un Excel con una fila por correo: qué se quiere pedir, dirección, nombre de contacto, hora de envío y otros detalles. Automato redacta cada correo con IA y **lo envía automáticamente** a la hora indicada a través de la API de Gmail.

**Aclaraciones del usuario (2026-11-24):**
- La API de Google es **únicamente** para gestionar el correo.
- El Excel sirve **únicamente para subir tablas de datos** que se usan después junto con el resto del sistema. **No es obligatorio**: también se pueden escribir correos a mano, con las direcciones tecleadas en la app.
- Nada en la app debe ser obligatorio, y debe poder enviarse correo **sin la API de Google**, aunque sea de forma más manual. **Decidido:** Automato abre el correo ya preparado en el programa de correo del usuario o en el correo web del navegador, y el usuario pulsa Enviar.
  - **A verificar al implementarlo:**
    - Límites de longitud de los enlaces `mailto:` y de las URL de redacción del correo web.
    - Que esas URL estén documentadas por cada proveedor.
    - El texto del correo queda en el historial del navegador. **Decidido:** se acepta, sin opción para evitarlo (por sencillez); basta con mencionarlo en la ayuda.
- **Las tablas subidas se guardan en la app** para reutilizarlas (agenda o base de datos) y **el usuario puede borrarlas**. Contienen datos personales de contactos: se guardan con la ACL restrictiva y el borrado debe ser real (RGPD).
- **El correo escrito a mano pasa por las mismas comprobaciones y la misma aprobación** que uno redactado por la IA.

**Cómo llega el archivo:** el usuario crea la hoja donde quiera (Excel, Google Sheets...), la **descarga como `.xlsx` o `.csv`** y la **sube a mano** en Automato con el selector de archivos. Automato **no** se conecta a Google Sheets ni a ninguna nube para leerla; solo usa la API de Google para enviar los correos. Es lo más seguro: no hace falta ningún permiso extra de Google y el usuario decide exactamente qué archivo entra.

- **Quién lee el archivo:** el Supervisor (o el Bridge), nunca el Worker de la IA, que no tiene acceso a archivos. A la IA solo le llega el texto de cada fila ya validado.
- **CSV:** se lee con la biblioteca estándar (`csv`). Hay que tolerar lo que exporta Excel en español: separador `;`, codificación UTF-8 con BOM o Windows-1252, y fechas en formato local.
- **XLSX:** es un ZIP con XML. Se pueden leer solo los valores con la biblioteca estándar, ignorando fórmulas, macros y enlaces externos, o justificar `openpyxl` (licencia MIT). Límites de tamaño y de número de filas antes de abrirlo.
- **Validación por fila antes de la IA:** dirección de correo válida, hora en el futuro y columnas obligatorias. Las filas erróneas se muestran y no se procesan.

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

## Plan de la Fase 6 (decisiones del usuario, 2026-11-26: recomendaciones aprobadas)
**Punto de partida:** la Fase 4 ya tiene el motor que necesitan los lotes:
- envío con `gmail.compose`, sin pedir otro permiso;
- límites por hora y día, pausa y margen para deshacer;
- retención de los correos con avisos;
- adjuntos con copia congelada;
- relleno de datos del perfil.

Los lotes lo reutilizan, no lo rehacen.

1. **Cuándo:** Fase 6, después de la Fase 5. **Actualización 2026-11-27:** no habrá pentest externo (decisión del usuario), así que la Fase 6 cierra con su propia revisión de seguridad de lo nuevo, al estilo de la Fase 5.
2. **Quién redacta**, a elegir en cada lote:
   - a) **Plantilla del usuario** con huecos (`{nombre}`, `{empresa}`…) que se rellenan con cada fila. Sin IA: seguro, gratis e instantáneo.
   - b) **La IA redacta cada fila** a partir de una columna "petición". Respeta los límites del proveedor (NVIDIA: 30 por minuto, 1 000 al día). El contenido del archivo es dato no fiable y pasa por los mismos filtros.
3. **Columnas:**
   - Al importar se detectan las cabeceras y el usuario asigna cada una (correo, nombre, hora…).
   - Habrá una **plantilla de ejemplo** descargable.
   - Cada fila se valida antes de nada: dirección válida, hora futura y columnas obligatorias. Las filas con errores se muestran y no se procesan.
4. **Formatos:**
   - CSV (`;` o `,`, UTF-8 con BOM o Windows-1252) y XLSX (solo valores, sin fórmulas, macros ni enlaces externos), con la biblioteca estándar.
   - **El .xls antiguo no se admite:** un mensaje claro pide "Guardar como .xlsx". Así no hace falta ninguna dependencia.
5. **Hora de envío:**
   - Solo **con la app abierta**.
   - Al cerrarla con envíos pendientes, se avisa (como en el 4d) y lo pendiente queda en pausa hasta volver a abrirla.
   - Sin Programador de tareas de Windows.
6. **Aprobación por lote:**
   - Una tabla con todas las filas, cada correo visible completo y casillas para desmarcar filas.
   - El Supervisor firma el hash del lote: filas, destinatarios, textos, horas y adjuntos. Si cambia algo, hay que aprobarlo de nuevo.
   - Las filas con avisos de los filtros quedan apartadas y se aprueban una a una.
7. **Adjuntos:**
   - Para empezar, el **mismo adjunto para todo el lote** (reutiliza el paso 5).
   - Más adelante, un adjunto por fila, con una columna de nombre de archivo dentro de una carpeta que elige el usuario.
8. **Límites de Gmail:** se comprobará en la documentación oficial el límite diario de envíos de una cuenta personal. Automato nunca dejará superarlo, aunque el usuario ponga un límite mayor.
9. **Tablas guardadas:**
   - **Cifradas en disco con DPAPI** (Windows), con la ACL restrictiva y **borrado real** (RGPD).
   - **Pendiente de decidir:** si sirven también como **agenda** para el correo manual (elegir el destinatario de una lista).
10. **Legal (LSSI/RGPD):** un aviso al crear el primer lote, sin bloquear nada.

**Destinatarios:** solo los del archivo (la misma idea que `recipient_not_in_task`). La IA no puede añadirlos ni cambiarlos.
