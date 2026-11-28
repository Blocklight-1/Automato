"""Traducciones al inglés: envíos por lotes, tablas y plantillas."""
EN = {
    # --- gui/batches_page.py
    "— ninguna —": "— none —",
    "Sube una tabla con tus destinatarios para enviarles un correo a cada uno. "
    "Las tablas se guardan cifradas en este equipo y puedes borrarlas cuando quieras.":
        "Upload a table of your recipients to send each of them an email. "
        "Tables are saved encrypted on this computer and you can delete them whenever you like.",
    "Aún no tienes tablas. Importa un Excel o un CSV para empezar.":
        "You don't have any tables yet. Import an Excel file or a CSV to get started.",
    "Leyendo el archivo en un proceso aislado…": "Reading the file in an isolated process…",
    "Descarga una plantilla, rellénala en Excel y súbela aquí. Así las columnas "
    "y las fechas tienen el formato correcto desde el principio.":
        "Download a template, fill it in with Excel and upload it here. That way the columns "
        "and dates have the right format from the start.",
    "Fechas y horas: dd/mm/aaaa hh:mm, por ejemplo 05/12/2026 10:00.":
        "Dates and times: dd/mm/yyyy hh:mm, for example 05/12/2026 10:00.",
    "¿Borrar la tabla «{name}»?\n\nSe borra de verdad: no se puede recuperar.":
        "Delete the table \"{name}\"?\n\nIt is really deleted: it cannot be recovered.",
    "{name}\n{rows}, {cols}, guardada el {when}": "{name}\n{rows}, {cols}, saved on {when}",
    "Correo (obligatoria)": "Email (required)",
    "Nombre": "Name",
    "Fecha y hora de envío": "Send date and time",
    "Petición para la IA": "Request for the AI",
    "1 fila": "1 row",
    "{n} filas": "{n} rows",
    "1 columna": "1 column",
    "{n} columnas": "{n} columns",
    "Tabla dañada: no se puede abrir. Puedes borrarla.":
        "Damaged table: it can't be opened. You can delete it.",
    "Tus tablas": "Your tables",
    "Tablas guardadas": "Saved tables",
    "Preparar un envío con esta tabla": "Prepare a batch with this table",
    "Borrar tabla": "Delete table",
    "Importar una tabla": "Import a table",
    "Elegir archivo…": "Choose file…",
    "Primeras filas de la tabla": "First rows of the table",
    "Nombre de la tabla": "Table name",
    "Descartar": "Discard",
    "Guardar tabla": "Save table",
    "Plantillas": "Templates",
    "Descargar plantilla de Excel": "Download Excel template",
    "Descargar plantilla CSV": "Download CSV template",
    "{rows} y {cols}": "{rows} and {cols}",
    "dañada": "damaged",
    "Borrar": "Delete",
    "Cancelar": "Cancel",
    "Elegir una tabla": "Choose a table",
    "Tablas (*.xlsx *.csv)": "Tables (*.xlsx *.csv)",
    "Excel (*.xlsx)": "Excel (*.xlsx)",
    "CSV (*.csv)": "CSV (*.csv)",
    "Guardar la plantilla": "Save the template",
    "Envíos por lotes": "Batch sending",
    "Excel (.xlsx) o CSV. La primera fila debe tener los nombres de las columnas.":
        "Excel (.xlsx) or CSV. The first row must contain the column names.",
    "¿Qué hay en cada columna?": "What is in each column?",
    "Elige la columna del correo": "Choose the email column",
    "Es la única obligatoria: de ahí sale cada destinatario.":
        "It is the only required one: each recipient comes from it.",
    "1 fila lista": "1 row ready",
    "{n} filas listas": "{n} rows ready",
    "Tabla «{name}» guardada.": "Table \"{name}\" saved.",
    "Lote aprobado. Sigue su avance en \"Envíos en curso\": puedes pausarlo o cancelarlo "
    "mientras tanto.":
        "Batch approved. Follow its progress under \"Batches in progress\": you can pause or "
        "cancel it meanwhile.",
    "Tabla «{name}» borrada.": "Table \"{name}\" deleted.",
    "Plantilla guardada en {path}": "Template saved to {path}",
    "(columna {n})": "(column {n})",
    "Hay una columna elegida dos veces": "A column has been chosen twice",
    "Cada columna solo puede tener un papel.": "Each column can only have one role.",
    "{ready}, {bad} con errores": "{ready}, {bad} with errors",
    "Fila {n}: {msg}": "Row {n}: {msg}",
    "Esta tabla no tiene asignada la columna del correo. Vuelve a importarla.":
        "This table has no email column assigned. Import it again.",
    "No se ha podido leer el archivo.": "The file could not be read.",
    "… y {n} más.": "… and {n} more.",
    "1 fila repite un correo de otra fila (se puede enviar igualmente).":
        "1 row repeats an email from another row (it can still be sent).",
    "{n} filas repiten un correo de otra fila (se puede enviar igualmente).":
        "{n} rows repeat an email from another row (they can still be sent).",
    "Las filas con errores no se enviarán. Puedes corregirlas en el archivo y volver a "
    "importarlo.":
        "Rows with errors will not be sent. You can fix them in the file and import it again.",
    "No se ha podido guardar la plantilla en esa carpeta.":
        "The template could not be saved in that folder.",

    # --- gui/batch_compose.py
    "Conecta tu cuenta de Gmail en Ajustes para preparar envíos por lotes: los borradores y "
    "los envíos se hacen con ella.":
        "Connect your Gmail account in Settings to prepare batches: drafts and sending are "
        "done with it.",
    "Para enviar, activa el envío en Ajustes. Con el modo \"solo borradores\", un lote solo "
    "puede crear borradores.":
        "To send, turn on sending in Settings. In \"drafts only\" mode, a batch can only "
        "create drafts.",
    "Usa {{Columna}} para rellenar con cada fila, por ejemplo: {cols}. Una llave suelta se "
    "escribe doble: {{{{ o }}}}.":
        "Use {{Column}} to fill in each row's value, for example: {cols}. To write a literal "
        "brace, double it: {{{{ or }}}}.",
    "Esta tabla no tiene columna de petición. Vuelve a importarla y asigna la columna "
    "\"Petición para la IA\".":
        "This table has no request column. Import it again and assign the \"Request for the "
        "AI\" column.",
    "Antes de tu primer envío por lotes\n\nSi envías comunicaciones comerciales a personas "
    "que no te las han pedido, la ley (LSSI y RGPD en España) puede exigir su consentimiento "
    "previo y que les ofrezcas una forma de darse de baja.\n\nTú eres el responsable de "
    "cumplirla. Automato no lo comprueba.":
        "Before your first batch\n\nIf you send commercial messages to people who haven't "
        "asked for them, the law (in Spain, LSSI and GDPR) may require their prior consent "
        "and that you offer them a way to unsubscribe.\n\nYou are responsible for complying "
        "with it. Automato does not check this.",
    "¿Aprobar {n}?\n\n{what}\n\nAutomato firma esta lista: nadie podrá cambiar estos correos "
    "después. Podrás pausar o cancelar lo que aún no haya salido.":
        "Approve {n}?\n\n{what}\n\nAutomato signs this list: nobody will be able to change "
        "these emails afterwards. You will be able to pause or cancel whatever hasn't gone "
        "out yet.",
    "Listo": "Ready",
    "Revisar": "Review",
    "Sin redactar": "Not drafted",
    "La IA falló": "AI failed",
    "Error": "Error",
    "No se puede usar.": "It can't be used.",
    "Al aprobar": "On approval",
    "1 correo": "1 email",
    "{n} correos": "{n} emails",
    "Yo, con una plantilla que se rellena con cada fila":
        "Me, with a template filled in with each row",
    "La IA, un correo a medida para cada fila": "The AI, a tailored email for each row",
    "Asunto, por ejemplo: Tu pedido, {{{name}}}": "Subject, for example: Your order, {{{name}}}",
    "Asunto de la plantilla": "Template subject",
    "Hola {{{name}}},\n\n…": "Hello {{{name}}},\n\n…",
    "Cuerpo de la plantilla": "Template body",
    "Pie fijo (opcional): firma, aviso legal… Se añade al final de cada correo, sin pasar "
    "por la IA.":
        "Fixed footer (optional): signature, legal notice… It is added at the end of each "
        "email, without going through the AI.",
    "Pie fijo": "Fixed footer",
    "Crear un borrador en Gmail (tú lo envías desde Gmail)":
        "Create a draft in Gmail (you send it from Gmail)",
    "Enviarlo a la hora de su fila (o al aprobar, si no tiene)":
        "Send it at its row's time (or on approval, if it has none)",
    "Preparar los correos": "Prepare the emails",
    "Preparar un envío con «{name}»": "Prepare a batch with \"{name}\"",
    "La IA redacta como máximo {limit} filas por lote (se cambia en Ajustes). Cada fila "
    "tarda unos segundos.":
        "The AI drafts at most {limit} rows per batch (change it in Settings). Each row takes "
        "a few seconds.",
    "Redactar con la IA": "Draft with the AI",
    "Reintentar las que fallaron": "Retry the ones that failed",
    "Detener": "Stop",
    "Correos del lote": "Batch emails",
    "Asunto del correo": "Email subject",
    "Cuerpo del correo": "Email body",
    "He revisado este correo y quiero incluirlo": "I have reviewed this email and want to include it",
    "Editar": "Edit",
    "Volver a preparar": "Back to preparing",
    "La IA está redactando…": "The AI is drafting…",
    "Redactando {n} de {total}…": "Drafting {n} of {total}…",
    "Redactados: {ready}. Fallidos: {failed}.": "Drafted: {ready}. Failed: {failed}.",
    "{n} listos": "{n} ready",
    "Aprobar y enviar 1 correo": "Approve and send 1 email",
    "Aprobar y enviar {n} correos": "Approve and send {n} emails",
    "Aprobar y crear 1 correo": "Approve and create 1 email",
    "Aprobar y crear {n} correos": "Approve and create {n} emails",
    "Fila {n}: para {to}": "Row {n}: to {to}",
    "Se enviarán desde tu cuenta de Gmail, cada uno a su hora.":
        "They will be sent from your Gmail account, each at its time.",
    "Se crearán como borradores en tu cuenta de Gmail.":
        "They will be created as drafts in your Gmail account.",
    "Aprobar": "Approve",
    "Entendido": "Got it",
    "¿Quién escribe los correos?": "Who writes the emails?",
    "La IA solo ve la petición de cada fila y las columnas que marques aquí. Nunca ve las "
    "direcciones de correo.":
        "The AI only sees each row's request and the columns you tick here. It never sees "
        "the email addresses.",
    "¿Qué hago con cada correo?": "What should I do with each email?",
    "Darle a la IA la columna «{name}»": "Give the AI the column \"{name}\"",
    "Fila": "Row",
    "Para": "To",
    "Asunto": "Subject",
    "Envío": "Send time",
    "Estado": "Status",
    "{n} para revisar": "{n} to review",
    "{n} sin redactar": "{n} not drafted",
    "{n} con errores": "{n} with errors",
    "Esta fila tiene avisos: léela y marca \"He revisado este correo\".":
        "This row has warnings: read it and tick \"I have reviewed this email\".",
    "Los filtros de seguridad han avisado de algo en este correo ({warnings}). Léelo antes "
    "de incluirlo.":
        "The security filters flagged something in this email ({warnings}). Read it before "
        "including it.",
    "Guardar cambios": "Save changes",
    "No se puede editar esta fila.": "This row can't be edited.",

    # --- gui/batch_tracking.py
    "Los correos \"dudosos\" pudieron salir o no: revisa Enviados y Borradores en Gmail "
    "antes de repetirlos. Automato nunca los reintenta solo.":
        "\"Uncertain\" emails may or may not have gone out: check Sent and Drafts in Gmail "
        "before repeating them. Automato never retries them on its own.",
    "¿Cancelar el lote «{name}»?\n\nLos correos que aún no han salido no se enviarán. Los "
    "que ya salieron no se pueden recuperar.":
        "Cancel the batch \"{name}\"?\n\nEmails that haven't gone out yet will not be sent. "
        "Those that already went out can't be recovered.",
    "¿Volver a aprobar los {n} correos pendientes de «{name}»?\n\nSon los mismos que "
    "aprobaste; los que ya salieron no se repiten.":
        "Approve the {n} pending emails of \"{name}\" again?\n\nThey are the same ones you "
        "approved; those that already went out are not repeated.",
    "Comprobando la aprobación…": "Checking the approval…",
    "En marcha": "Running",
    "En pausa": "Paused",
    "Pendiente: Automato se cerró y hay que volver a aprobarlo":
        "Pending: Automato was closed and it needs to be approved again",
    "Terminado": "Finished",
    "Cancelado": "Cancelled",
    "No se ha podido registrar el lote. Vuelve a prepararlo.":
        "The batch could not be registered. Prepare it again.",
    ". Próximo: {when}": ". Next: {when}",
    "{sent} de {total} enviados": "{sent} of {total} sent",
    "{sent} de {total} borradores creados": "{sent} of {total} drafts created",
    "1 pendiente": "1 pending",
    "{n} pendientes": "{n} pending",
    "{n} esperando al límite": "{n} waiting for the limit",
    "Lotes aprobados": "Approved batches",
    "Pausar": "Pause",
    "Reanudar": "Resume",
    "Volver a aprobar": "Approve again",
    "Quitar de la lista": "Remove from the list",
    "Cancelar el lote": "Cancel the batch",
    "No": "No",
    "1 fallido": "1 failed",
    "{n} fallidos": "{n} failed",
    "1 dudoso": "1 uncertain",
    "{n} dudosos": "{n} uncertain",
    "1 saltado": "1 skipped",
    "{n} saltados": "{n} skipped",
    "1 cancelado": "1 cancelled",
    "{n} cancelados": "{n} cancelled",
    "Envíos en curso": "Batches in progress",
    "No se ha podido hacer.": "It could not be done.",

    # --- core/table_rows.py
    "Falta el correo.": "The email is missing.",
    "El correo no es válido.": "The email is not valid.",
    "El correo usa un dominio internacional (no se admite).":
        "The email uses an internationalized domain (not supported).",
    "Falta la fecha y hora de envío.": "The send date and time are missing.",
    "Falta la hora de envío (solo hay fecha).": "The send time is missing (there is only a date).",
    "Falta la fecha de envío (solo hay hora).": "The send date is missing (there is only a time).",
    "La fecha y hora no se entiende. Usa dd/mm/aaaa hh:mm.":
        "The date and time are not understood. Use dd/mm/yyyy hh:mm.",
    "La fecha y hora de envío ya ha pasado.": "The send date and time have already passed.",
    "La fecha de envío está a más de {days} días.": "The send date is more than {days} days away.",
    "Falta la petición para la IA.": "The request for the AI is missing.",
    "Este correo aparece en otra fila.": "This email appears in another row.",
    "La asignación de columnas no es válida.": "The column assignment is not valid.",
    "Elige la columna del correo.": "Choose the email column.",

    # --- core/table_templates.py
    "Correo": "Email",
    "Empresa": "Company",
    "Hora de envío": "Send time",
    "Petición": "Request",
    "Ejemplo S.L.": "Example Inc.",
    "Recordarle la reunión del jueves y pedirle que confirme.":
        "Remind them about Thursday's meeting and ask them to confirm.",
    "Agradecerle el pedido y enviarle el horario de entrega.":
        "Thank them for their order and send them the delivery schedule.",
    "Envíos": "Sends",

    # --- core/table_reader.py
    "El archivo ocupa más de {mb} MB.": "The file is larger than {mb} MB.",
    "El archivo está vacío.": "The file is empty.",
    "Este archivo es un Excel antiguo (.xls) o está protegido con contraseña. Ábrelo en "
    "Excel y guárdalo como .xlsx sin contraseña.":
        "This file is an old Excel file (.xls) or is password-protected. Open it in Excel and "
        "save it as .xlsx without a password.",
    "Solo se admiten archivos .csv y .xlsx.": "Only .csv and .xlsx files are supported.",
    "No se reconoce la codificación del CSV. Guárdalo como \"CSV UTF-8\" desde Excel.":
        "The CSV encoding is not recognized. Save it as \"CSV UTF-8\" from Excel.",
    "El archivo no es un CSV de texto.": "The file is not a text CSV.",
    "El CSV está mal formado (revisa las comillas).": "The CSV is malformed (check the quotes).",
    "El archivo .xlsx está dañado.": "The .xlsx file is damaged.",
    "El archivo .xlsx tiene contenido no permitido.": "The .xlsx file has disallowed content.",
    "El archivo .xlsx no contiene ninguna hoja.": "The .xlsx file contains no sheets.",
    "La primera fila debe tener los nombres de las columnas.":
        "The first row must contain the column names.",
    "La tabla tiene más de {rows} filas.": "The table has more than {rows} rows.",
    "La tabla tiene más de {cols} columnas.": "The table has more than {cols} columns.",
    "Alguna celda tiene más de {chars} caracteres.": "A cell has more than {chars} characters.",
    "La tabla es demasiado grande.": "The table is too big.",
    "El archivo ha tardado demasiado en leerse.": "The file took too long to read.",
    "No se encuentra el archivo.": "The file can't be found.",

    # --- core/table_store.py
    "No se ha podido descifrar la tabla.": "The table could not be decrypted.",
    "El nombre no es válido.": "The name is not valid.",
    "El nombre debe tener entre 1 y {max} caracteres.": "The name must be between 1 and {max} characters.",
    "El nombre tiene caracteres no permitidos.": "The name has disallowed characters.",
    "No se encuentra la tabla.": "The table can't be found.",
    "La tabla está dañada o se borró a medias.": "The table is damaged or was only partly deleted.",
    "Ya tienes {max} tablas guardadas. Borra alguna antes.":
        "You already have {max} saved tables. Delete one first.",
    "La tabla está dañada.": "The table is damaged.",

    # --- core/batch.py
    "La plantilla usa una columna que no existe: {field}.":
        "The template uses a column that doesn't exist: {field}.",
    "Hay una llave suelta en la plantilla. Para escribir una llave, ponla doble: {{ o }}.":
        "There is a stray brace in the template. To write a brace, double it: {{ or }}.",
    "Escribe el asunto y el cuerpo del correo.": "Write the email subject and body.",
    "La plantilla es demasiado larga.": "The template is too long.",
    "Una columna que usa la plantilla está vacía en esta fila.":
        "A column used by the template is empty in this row.",
    "Una celda que usa la plantilla contiene un enlace (Ajustes lo bloquea).":
        "A cell used by the template contains a link (Settings blocks it).",
    "Supera el máximo de filas que la IA redacta por lote (Ajustes).":
        "It exceeds the maximum number of rows the AI drafts per batch (Settings).",
    "La IA aún no ha redactado esta fila.": "The AI hasn't drafted this row yet.",
    "La IA no ha podido redactar esta fila. Puedes reintentarlo.":
        "The AI couldn't draft this row. You can try again.",
    "El dominio del destinatario está bloqueado en Ajustes.":
        "The recipient's domain is blocked in Settings.",
    "El dominio del destinatario no está en la lista permitida.":
        "The recipient's domain is not on the allowed list.",
    "El correo resultante es demasiado largo.": "The resulting email is too long.",
    "El correo no pasa las comprobaciones de seguridad.":
        "The email doesn't pass the security checks.",

    # --- core/batch_runner.py
    "Pausado por ti.": "Paused by you.",
    "Google ha avisado de que se ha alcanzado un límite de envío.":
        "Google has warned that a sending limit has been reached.",
    "Han fallado varios envíos seguidos.": "Several sends failed in a row.",
    "El envío está desactivado en Ajustes.": "Sending is turned off in Settings.",
    "Los envíos automáticos están en pausa en Ajustes.":
        "Automatic sending is paused in Settings.",
    "La cuenta de Gmail no está conectada.": "The Gmail account is not connected.",
    "Google ha rechazado el acceso a la cuenta. Vuelve a conectarla.":
        "Google has rejected access to the account. Connect it again.",
    "El conector ya no tiene este lote. Vuelve a aprobarlo.":
        "The connector no longer has this batch. Approve it again.",
    "La aprobación del lote ha caducado. Vuelve a aprobarlo.":
        "The batch approval has expired. Approve it again.",
    "El registro de envíos está dañado.": "The send log is damaged.",
    "Automato se ha cerrado con el lote a medias.": "Automato was closed with the batch half done.",
    "Lote": "Batch",

    # --- core/batch_store.py
    "No se encuentra el lote.": "The batch can't be found.",
    "El lote está dañado o se borró a medias.": "The batch is damaged or was only partly deleted.",
    "El lote está dañado.": "The batch is damaged.",
}
