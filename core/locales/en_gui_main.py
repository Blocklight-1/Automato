"""Traducciones al inglés: ventana principal, Ajustes, aviso legal y arranque."""
EN = {
    # --- Ajustes: constantes
    "Conecta tu cuenta arriba.": "Connect your account above.",
    "El historial del portapapeles de Windows (Win+V) no se puede vaciar desde Automato.":
        "Automato cannot clear the Windows clipboard history (Win+V).",
    "Guardado. Se aplica en el siguiente correo.": "Saved. It applies to the next email.",
    "La clave ya se ha borrado de este equipo, pero los procesos de Automato la siguen aceptando "
    "hasta que se reinicien.\n\n¿Reiniciarlos ahora? (Recomendado.) Los lotes en marcha quedarán "
    "en pausa y tendrás que volver a aprobarlos.":
        "The key has already been deleted from this computer, but Automato's processes keep "
        "accepting it until they restart.\n\nRestart them now? (Recommended.) Batches in "
        "progress will be paused and you will have to approve them again.",
    "Si lo activas, la clave que firma los lotes se guarda en el Administrador de credenciales "
    "de Windows para poder reanudarlos al abrir Automato.\n\nRiesgo: un programa que se ejecute "
    "con tu usuario de Windows podría leerla y firmar lotes en tu nombre. Con la opción apagada, "
    "la clave solo vive en la memoria de Automato mientras está abierto.\n\n¿Activarlo?":
        "If you turn this on, the key that signs batches is stored in Windows Credential "
        "Manager so batches can resume when Automato opens.\n\nRisk: a program running under "
        "your Windows user might be able to read it and sign batches in your name. With the "
        "option off, the key only lives in Automato's memory while it is open.\n\nTurn it on?",
    "Un error podría enviar muchos correos antes de que lo veas.":
        "A mistake might send many emails before you notice.",
    "Se admiten PDF, JPG, PNG, TXT, CSV, DOCX, XLSX y PPTX, sin macros.":
        "PDF, JPG, PNG, TXT, CSV, DOCX, XLSX and PPTX files are supported, without macros.",
    "Modo sin aprobación activo: se envía sin que lo revises.":
        "No-approval mode is on: emails are sent without you reviewing them.",
    "Entra en {cloud} con tu cuenta y crea el proyecto en Personal mode.":
        "Go to {cloud} with your account and create the project in Personal mode.",
    "Crea un cliente de tipo «Aplicación de escritorio». Copia el ID y descarga el JSON: el "
    "secreto solo se muestra una vez.":
        "Create a client of type \"Desktop app\". Copy the ID and download the JSON: the secret "
        "is only shown once.",
    "Habilita la API de Gmail: {api}": "Enable the Gmail API: {api}",
    "En «Acceso a los datos», añade el permiso {scope}":
        "Under \"Data access\", add the scope {scope}",
    "Vuelve aquí, pega el ID y el secreto y pulsa «Conectar con Google».":
        "Come back here, paste the ID and the secret, and click \"Connect with Google\".",
    "Supervisor": "Supervisor",
    "Revisión": "Review",
    "Conector": "Connector",
    "Salida a internet": "Internet gateway",
    "Configuración": "Configuration",
    "Gmail en el navegador": "Gmail in the browser",
    "Predeterminado. Google no documenta oficialmente este enlace.":
        "Default. Google does not officially document this link.",
    "Outlook en el navegador": "Outlook in the browser",
    "Para cuentas de Microsoft 365. Microsoft no documenta oficialmente este enlace.":
        "For Microsoft 365 accounts. Microsoft does not officially document this link.",
    "Tu programa de correo": "Your mail app",
    "Outlook, Thunderbird o el que tengas como predeterminado en Windows. Usa el estándar mailto.":
        "Outlook, Thunderbird or whichever is your default in Windows. Uses the mailto standard.",
    "Borrador en Gmail (con tu cuenta conectada)": "Draft in Gmail (with your account connected)",
    "Automato usa tu cuenta para dejar el correo en Borradores o enviarlo, según lo que elijas en "
    "«Qué pasa al aprobar».":
        "Automato uses your account to leave the email in Drafts or send it, depending on what "
        "you choose in \"What happens on approval\".",
    # --- Ajustes: diálogo de envío sin aprobación
    "Envío sin aprobación": "Sending without approval",
    "Entiendo que se enviarán correos que no habré revisado":
        "I understand that emails I have not reviewed will be sent",
    "Cancelar": "Cancel",
    "Activar envío sin aprobación": "Turn on sending without approval",
    # --- Ajustes: pantalla
    "Cómo trabaja Automato. Los cambios de seguridad quedan apuntados en el registro y Automato "
    "se reinicia en unos segundos para aplicarlos.":
        "How Automato works. Security changes are written to the audit log and Automato restarts "
        "in a few seconds to apply them.",
    "Dónde se abre el correo aprobado": "Where the approved email opens",
    "Después de aprobarlo, Automato lo abre ya preparado y tú pulsas Enviar. El texto queda en "
    "el historial del navegador.":
        "After you approve it, Automato opens it ready to go and you click Send. The text stays "
        "in your browser history.",
    "Cuenta de Gmail": "Gmail account",
    "Opcional. Con la cuenta conectada, Automato puede dejar el correo en Borradores o enviarlo.":
        "Optional. With your account connected, Automato can leave the email in Drafts or send it.",
    "Comprobando…": "Checking…",
    "ID de cliente de Google": "Google client ID",
    "Secreto del cliente de Google": "Google client secret",
    "Pegar y vaciar el portapapeles": "Paste and clear the clipboard",
    "Conectar con Google": "Connect with Google",
    "Cancelar conexión": "Cancel connection",
    "Desconectar": "Disconnect",
    "Volver a comprobar": "Check again",
    "Abrir Google Cloud": "Open Google Cloud",
    "Abrir los permisos de mi cuenta de Google": "Open my Google account permissions",
    "Qué pasa al aprobar": "What happens on approval",
    "Solo se aplica con la vía «Borrador en Gmail». Los cambios valen desde el siguiente correo, "
    "sin reiniciar.":
        "Only applies with the \"Draft in Gmail\" route. Changes take effect from the next "
        "email, without restarting.",
    "Máximo ({tope})": "Maximum ({tope})",
    "Límite por hora": "Hourly limit",
    "Límite por día": "Daily limit",
    "Margen para deshacer en segundos": "Undo window in seconds",
    "Pausar envíos automáticos": "Pause automatic sending",
    "En pausa": "Paused",
    "Sin límite": "No limit",
    "Tus datos": "Your details",
    "Para rellenar solos marcadores como [TU NOMBRE] o [EMPRESA] en los correos de la IA.":
        "To automatically fill in placeholders like [TU NOMBRE] or [EMPRESA] in the AI's emails.",
    "Rellenar [TU NOMBRE], [EMPRESA]… en los correos de la IA":
        "Fill in [TU NOMBRE], [EMPRESA]… in the AI's emails",
    "Guardar": "Save",
    "Acerca de Automato": "About Automato",
    "Enlaces en el texto del correo": "Links in the email text",
    "Bloqueados por defecto. Un enlace inventado o colado en el texto de la IA es la forma más "
    "habitual de engaño (phishing).":
        "Blocked by default. A made-up or slipped-in link in the AI's text is the most common "
        "form of deception (phishing).",
    "Permitir enlaces en los correos que escribes tú": "Allow links in emails you write yourself",
    "Cualquier dirección que empiece por https://.": "Any address that starts with https://.",
    "Permitir enlaces en los correos de la IA": "Allow links in the AI's emails",
    "Solo a los dominios de la lista de abajo.": "Only to the domains in the list below.",
    "miempresa.es, proveedor.com": "mycompany.com, supplier.com",
    "Dominios permitidos para la IA": "Domains allowed for the AI",
    "Guardar enlaces": "Save links",
    "Archivos adjuntos": "Attachments",
    "Solo funcionan con la vía «Borrador en Gmail». Con las otras vías, adjunta el archivo a mano "
    "en tu correo antes de pulsar Enviar.":
        "They only work with the \"Draft in Gmail\" route. With the other routes, attach the "
        "file by hand in your email before you click Send.",
    "Permitir adjuntos": "Allow attachments",
    "Eliges tú cada archivo: la IA nunca lo ve. Apagado por defecto.":
        "You choose each file: the AI never sees it. Off by default.",
    "Permitir archivos ZIP": "Allow ZIP files",
    "Sin contraseña, sin programas dentro y sin otros archivos comprimidos.":
        "No password, no programs inside and no other compressed files.",
    "Los correos con adjuntos pueden enviarse solos en los modos automáticos":
        "Emails with attachments can be sent automatically in the automatic modes",
    "Si está apagado, un correo con adjuntos espera siempre tu aprobación.":
        "If off, an email with attachments always waits for your approval.",
    "Envíos por lotes": "Batch sending",
    "Cómo se comportan los lotes que apruebas en \"Envíos por lotes\". Los valores de partida "
    "son los recomendados.":
        "How the batches you approve in \"Batch sending\" behave. The starting values are the "
        "recommended ones.",
    "Los lotes pueden enviar aunque el modo sea \"solo borradores\"":
        "Batches can send even if the mode is \"drafts only\"",
    "Apagado: con ese modo, un lote solo crea borradores.":
        "Off: in that mode, a batch only creates drafts.",
    "Al abrir Automato, reanudar los lotes sin volver a aprobarlos":
        "When Automato opens, resume batches without approving them again",
    "Apagado: lo pendiente espera a que lo apruebes de nuevo. Encenderlo guarda en este equipo "
    "la clave que firma los lotes; se aplica la próxima vez que abras Automato.":
        "Off: anything pending waits for you to approve it again. Turning it on stores the key "
        "that signs batches on this computer; it applies the next time you open Automato.",
    "Permitir enlaces dentro de las celdas de una tabla": "Allow links inside table cells",
    "Apagado: si una columna que usa la plantilla trae un enlace, esa fila no se envía. El texto "
    "de las celdas viene del archivo, no de ti.":
        "Off: if a column used by the template contains a link, that row is not sent. The text "
        "in the cells comes from the file, not from you.",
    "Los borradores de un lote cuentan para el límite diario de borradores":
        "A batch's drafts count toward the daily draft limit",
    "Apagado: un lote es una lista que apruebas tú, y crea todos sus borradores. El tope de 400 "
    "envíos al día se aplica siempre.":
        "Off: a batch is a list that you approve, and it creates all of its drafts. The cap of "
        "400 emails per day always applies.",
    "Sin margen": "No margin",
    "No guardar (se borra al terminar)": "Don't keep (deleted when finished)",
    "Esperan a que haya hueco": "Wait for room",
    "Se saltan": "Are skipped",
    "Registro de seguridad": "Audit log",
    "Automato apunta lo que ocurre, sin el contenido de tus correos, en registros encadenados. "
    "Comprobarlos detecta si alguien los ha modificado.":
        "Automato records what happens, without the content of your emails, in chained logs. "
        "Checking them detects whether anyone has modified them.",
    "Comprobar registros": "Check logs",
    "Avanzado": "Advanced",
    "Para diagnóstico. No hace falta para el uso normal.":
        "For diagnostics. Not needed for normal use.",
    "Mostrar opciones avanzadas": "Show advanced options",
    "Abrir terminal": "Open terminal",
    "A partir de ahora, los correos aprobados se abren en {via}.":
        "From now on, approved emails open in {via}.",
    "Enlaces guardados. Automato se reinicia para aplicarlos.":
        "Links saved. Automato is restarting to apply them.",
    "Atención: algún registro no cuadra. Puede que alguien lo haya modificado.":
        "Warning: a log does not add up. Someone may have modified it.",
    "Todos los registros están íntegros.": "All logs are intact.",
    "Ajustes": "Settings",
    "ID de cliente": "Client ID",
    "Secreto del cliente": "Client secret",
    "Personal mode funciona solo con tu cuenta y no necesita verificación de Google.":
        "Personal mode works only with your own account and does not need Google verification.",
    "Límites": "Limits",
    "Por hora": "Per hour",
    "Por día": "Per day",
    "Margen para deshacer (s)": "Undo window (s)",
    "Nombre": "Name",
    "Empresa": "Company",
    "Cargo": "Job title",
    "Solo se usan en los correos que redacta la IA. No se envían a la IA.":
        "They are only used in emails the AI writes. They are not sent to the AI.",
    "Dominios": "Domains",
    "Pausar el lote tras estos fallos seguidos": "Pause the batch after this many failures in a row",
    "Margen antes del primer envío (s)": "Delay before the first send (s)",
    "Filas que no caben en el límite por hora o día": "Rows that don't fit in the hourly or daily limit",
    "Días que se guarda un lote terminado": "Days a finished batch is kept",
    "Filas que la IA redacta como máximo por lote": "Maximum rows the AI drafts per batch",
    "Si Google avisa de que se ha alcanzado un límite, el lote se pausa al momento. Un correo "
    "que falla no se reintenta solo.":
        "If Google reports that a limit has been reached, the batch pauses immediately. An "
        "email that fails is not retried on its own.",
    "Anular la clave": "Revoke the key",
    "Reiniciar ahora": "Restart now",
    "Terminal de comandos": "Command terminal",
    "Abre PowerShell en la carpeta de Automato para usar los comandos. Para ver la ayuda con "
    "todos ellos, escribe python -I main.py help. Los comandos arrancan sus propios procesos: "
    "mejor con la ventana de Automato cerrada.":
        "Opens PowerShell in the Automato folder so you can use the commands. To see the help "
        "with all of them, type python -I main.py help. The commands start their own processes: "
        "it is best to do it with the Automato window closed.",
    "Sin cuenta conectada, los correos aprobados se abrirán en Gmail en el navegador.":
        "With no account connected, approved emails will open in Gmail in the browser.",
    "Conectando… Mira tu navegador (hasta 5 minutos)":
        "Connecting… Check your browser (up to 5 minutes)",
    "Desconectar Gmail": "Disconnect Gmail",
    "Se revocará el permiso en Google y se borrará el token de este equipo.":
        "The permission will be revoked at Google and the token will be deleted from this "
        "computer.",
    "Cómo crear tu cliente en Google Cloud (5 minutos)":
        "How to create your client in Google Cloud (5 minutes)",
    "Reanudar envíos automáticos": "Resume automatic sending",
    "Hasta {mb} MB en total.": "Up to {mb} MB in total.",
    "No había cambios que guardar.": "There were no changes to save.",
    "A partir de ahora, Automato usará tu cuenta de Gmail al aprobar.":
        "From now on, Automato will use your Gmail account when you approve.",
    "No se pudo comprobar ({tipo}).": "Could not check ({tipo}).",
    "Aún no hay registros.": "There are no logs yet.",
    "Recomendado: tú revisas y envías.": "Recommended: you review and send.",
    "Reanudar sin aprobar": "Resume without approval",
    "Activar": "Turn on",
    "Más tarde": "Later",
    "No se pudo leer la política de seguridad ({error}).":
        "Could not read the security policy ({error}).",
    "Error: {code}": "Error: {code}",
    "Desconectando…": "Disconnecting…",
    "No se pudo abrir el navegador. Copia la dirección a mano: {url}":
        "Could not open the browser. Copy the address by hand: {url}",
    "{name}: correcto ({n} entradas)": "{name}: OK ({n} entries)",
    "{name}: todavía sin registro": "{name}: no log yet",
    "{name}: MODIFICADO O DAÑADO ({error})": "{name}: MODIFIED OR DAMAGED ({error})",
    "Conectada: {cuenta}": "Connected: {cuenta}",
    "Conectada": "Connected",
    "También ZIP.": "ZIP files too.",
    # --- gui/settings.py
    "Cada dato debe tener entre 1 y 80 caracteres.": "Each item must be between 1 and 80 characters.",
    "Escribe cada dato en una sola línea.": "Write each item on a single line.",
    "El dato contiene caracteres no permitidos.": "The item contains characters that are not allowed.",
    "Los datos no pueden llevar enlaces.": "Your details cannot contain links.",
    "Los datos no pueden llevar corchetes [ ].": "Your details cannot contain square brackets [ ].",
    "El dato contiene caracteres invisibles.": "The item contains invisible characters.",
    "Estos dominios no son válidos: {lista}. Escribe solo el dominio, como miempresa.es.":
        "These domains are not valid: {lista}. Write only the domain, like mycompany.com.",
    "Como máximo 200 dominios.": "At most 200 domains.",
    "Para permitir enlaces en los correos de la IA, añade al menos un dominio a la lista.":
        "To allow links in the AI's emails, add at least one domain to the list.",
    "Opción no válida.": "Invalid option.",
    "Ajuste desconocido.": "Unknown setting.",
    "Valor no válido ({code}).": "Invalid value ({code}).",
    "Dato no válido ({code}).": "Invalid item ({code}).",
    # --- aviso legal (texto legal: traducción fiel, sin suavizar ni añadir)
    "Antes de empezar": "Before you start",
    "He leído el aviso y uso Automato bajo mi responsabilidad":
        "I have read the notice and I use Automato at my own responsibility",
    "Aceptar y empezar": "Accept and start",
    "Salir": "Quit",
    "Microsoft, Excel, Outlook y Windows son marcas de Microsoft Corporation. Google y Gmail son "
    "marcas de Google LLC. NVIDIA es una marca de NVIDIA Corporation. Anthropic es una marca de "
    "Anthropic, PBC. Thunderbird es una marca de la Mozilla Foundation. Automato es un proyecto "
    "independiente y no está afiliado, patrocinado ni respaldado por ninguna de ellas.":
        "Microsoft, Excel, Outlook and Windows are trademarks of Microsoft Corporation. Google "
        "and Gmail are trademarks of Google LLC. NVIDIA is a trademark of NVIDIA Corporation. "
        "Anthropic is a trademark of Anthropic, PBC. Thunderbird is a trademark of the Mozilla "
        "Foundation. Automato is an independent project and is not affiliated with, sponsored "
        "by or endorsed by any of them.",
    "Automato es software libre y gratuito, con licencia Apache 2.0. Se ofrece tal cual, sin "
    "garantías de ningún tipo.":
        "Automato is free software, provided at no charge, under the Apache 2.0 license. It is "
        "provided as is, without warranties of any kind.",
    "Tú eres el único responsable de lo que hagas con Automato: de los correos que envíes, de a "
    "quién se los envíes y de cumplir las leyes que te apliquen, como el RGPD o la LSSI si "
    "envías comunicaciones comerciales. Su autor no responde de los daños que cause su uso, "
    "hasta donde lo permita la ley.":
        "You are solely responsible for what you do with Automato: for the emails you send, for "
        "whom you send them to, and for complying with the laws that apply to you, such as the "
        "GDPR or the LSSI if you send commercial communications. Its author is not liable for "
        "any damage caused by its use, to the extent permitted by law.",
    "Por defecto, ningún correo sale sin tu aprobación.":
        "By default, no email is sent without your approval.",
    "Creado por {autor} (GitHub: {github}). Licencia Apache 2.0: puedes usarlo, cambiarlo y "
    "compartirlo, siempre que conserves el archivo NOTICE con la atribución al creador "
    "original. Se ofrece sin garantías y lo usas bajo tu responsabilidad.":
        "Created by {autor} (GitHub: {github}). Apache 2.0 license: you may use, change and "
        "share it, as long as you keep the NOTICE file with the attribution to the original "
        "creator. It is provided without warranties and you use it at your own responsibility.",
    " Repositorio original: {url}": " Original repository: {url}",
    # --- ventana principal
    "Hay un envío programado. Si cierras, se cancela y no se envía.":
        "An email is scheduled to send. If you close, it will be cancelled and not sent.",
    "Terminando el envío…": "Finishing the send…",
    "El envío no terminó a tiempo y su resultado es incierto. Revisa Enviados y Borradores en "
    "Gmail antes de repetirlo.":
        "The send did not finish in time and its result is uncertain. Check Sent and Drafts in "
        "Gmail before repeating it.",
    "Arrancando…": "Starting…",
    "Conectada a {provider}": "Connected to {provider}",
    "Sin proveedor de IA. Añádelo en Proveedores de IA.":
        "No AI provider. Add one in AI providers.",
    "Falta la clave de {provider}. Guárdala en Proveedores de IA.":
        "The key for {provider} is missing. Save it in AI providers.",
    "IA": "AI",
    "Redacta sin red, sin archivos y sin tus claves": "Writes with no network, no files and none of your keys",
    "Comprueba cada propuesta antes de enseñártela": "Checks every proposal before showing it to you",
    "Tú": "You",
    "Lees el correo y decides si se aprueba": "You read the email and decide whether to approve it",
    "Tu correo": "Your email",
    "Solo abre los correos que has aprobado": "Only opens the emails you have approved",
    "La única pieza con red: habla con tu proveedor de IA":
        "The only piece with network access: it talks to your AI provider",
    "En marcha": "Running",
    "No disponible ({estado})": "Unavailable ({estado})",
    "{n} propuesta(s) esperan tu decisión": "{n} proposal(s) waiting for your decision",
    "Nada pendiente de aprobar": "Nothing waiting for approval",
    "Inicio": "Home",
    "Estado de Automato": "Automato status",
    "Pedir a la IA": "Ask the AI",
    "Pedir un correo a la IA": "Ask the AI for an email",
    "Describe el correo que necesitas y para quién. La IA lo redacta, Automato lo revisa y tú "
    "decides si se aprueba. Esta pantalla llega en el siguiente paso.":
        "Describe the email you need and who it is for. The AI writes it, Automato checks it "
        "and you decide whether to approve it. This screen is coming in the next step.",
    "Escribir correo": "Write email",
    "Escribir un correo": "Write an email",
    "Escribe tú el correo, sin IA. Pasará por las mismas comprobaciones y la misma aprobación. "
    "Esta pantalla llega pronto.":
        "Write the email yourself, without AI. It goes through the same checks and the same "
        "approval. This screen is coming soon.",
    "Proveedores de IA": "AI providers",
    "Elige la compañía de IA, el modelo y los límites, y guarda tu clave. Mientras tanto, "
    "puedes usar los comandos provider en la terminal.":
        "Choose the AI company, the model and the limits, and save your key. In the meantime, "
        "you can use the provider commands in the terminal.",
    "Enlaces, adjuntos, dónde se abre el correo y opciones avanzadas. Esta pantalla llega pronto.":
        "Links, attachments, where the email opens and advanced options. This screen is coming "
        "soon.",
    "Aislada y en espera": "Isolated and waiting",
    "Detenido": "Stopped",
    "Detenida": "Stopped",
    "Secciones": "Sections",
    "Automato nunca envía: tú apruebas y tú pulsas Enviar.":
        "Automato never sends: you approve and you click Send.",
    "Comprobar ahora": "Check now",
    "Resultado incierto": "Uncertain result",
    "Entendido": "Got it",
    "Poniendo en marcha las piezas de Automato…": "Starting Automato's components…",
    "Comprobando cada pieza…": "Checking each component…",
    "Hoy a las {hora}": "Today at {hora}",
    "Reintentar": "Retry",
    "Automato no ha podido arrancar.": "Automato could not start.",
    "Un proceso interno se ha detenido y Automato ha dejado de funcionar de forma segura. Pulsa "
    "Reintentar para ponerlo en marcha de nuevo.":
        "An internal process has stopped and Automato has stopped working safely. Click Retry "
        "to start it again.",
    "Estado: {estado}": "Status: {estado}",
    "Logotipo de Automato": "Automato logo",
    "Proveedor y modelo": "Provider and model",
    "Reglas de seguridad": "Security rules",
    "Última comprobación": "Last check",
    "Hay piezas detenidas. Cierra Automato y vuelve a abrirlo.":
        "Some components are stopped. Close Automato and open it again.",
    "Todo en marcha. Cada correo pasa por estos pasos, en este orden, y nada sale sin tu "
    "aprobación.":
        "Everything is running. Every email goes through these steps, in this order, and "
        "nothing goes out without your approval.",
    "{proveedor}, {modelo}": "{proveedor}, {modelo}",
    "Sin configurar": "Not configured",
    "Cargadas (huella {huella})": "Loaded (fingerprint {huella})",
    "Sin datos": "No data",
    "desconocido": "unknown",
    "Llegará en una fase posterior.": "Coming in a later phase.",
    "Envío programado": "Scheduled send",
    "Cancelar envío y cerrar": "Cancel send and close",
    "el proveedor": "the provider",
    "Seguir abierto": "Stay open",
    # --- arranque
    "Automato ya está abierto.": "Automato is already open.",
    "Ya hay una operación de lotes en curso.": "A batch operation is already in progress.",
    "Automato aún no está en marcha.": "Automato is not running yet.",
    "Reiniciar Automato": "Restart Automato",
    "Hay {n} propuesta(s) esperando tu decisión y se descartarán al reiniciar. El cambio ya está "
    "guardado; se aplicará la próxima vez que abras Automato si no reinicias ahora.":
        "{n} proposal(s) are waiting for your decision and will be discarded on restart. The "
        "change is already saved; it will apply the next time you open Automato if you don't "
        "restart now.",
    "Lote": "Batch",
    # --- carga de Qt
    "No está instalada la interfaz gráfica (falta {manifest}). Instálela con: python -I "
    "tools\\setup_gui.py":
        "The graphical interface is not installed ({manifest} is missing). Install it with: "
        "python -I tools\\setup_gui.py",
    "Versión de PySide6 instalada ({instalada}) distinta de la esperada ({esperada}). "
    "Reinstálela con tools\\setup_gui.py":
        "The installed PySide6 version ({instalada}) differs from the expected one ({esperada}). "
        "Reinstall it with tools\\setup_gui.py",
    "Faltan archivos de la interfaz. Reinstálela con tools\\setup_gui.py":
        "Some interface files are missing. Reinstall it with tools\\setup_gui.py",
    "PySide6 ya estaba cargado desde otra carpeta":
        "PySide6 was already loaded from another folder",
    "Manifiesto de la interfaz ilegible: {exc}": "The interface manifest is unreadable: {exc}",
    "{rel} no coincide con el instalado. Reinstale la interfaz.":
        "{rel} does not match the installed one. Reinstall the interface.",
    "Archivo de código no esperado en la interfaz: {rel}":
        "Unexpected code file in the interface: {rel}",
    "Archivo de la interfaz modificado: {rel}": "Interface file modified: {rel}",
    "{modulo} se cargó desde fuera de {root}": "{modulo} was loaded from outside {root}",
    "Falta {rel} en la interfaz instalada": "{rel} is missing from the installed interface",
    "{rel}: algoritmo inesperado": "{rel}: unexpected algorithm",
}
