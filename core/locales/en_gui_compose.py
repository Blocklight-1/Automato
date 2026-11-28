"""Traducciones al inglés: pantallas de correo (Pedir a la IA, Escribir correo), adjuntos, agenda y piezas comunes."""
EN = {
    # --- task_page: operaciones y avisos
    "Enviar este correo desde tu cuenta de Gmail cuando llegue a cero, salvo que pulses Deshacer.":
        "Send this email from your Gmail account when the countdown reaches zero, unless you press Undo.",
    "Se ENVIARÁ al aprobar, desde tu cuenta de Gmail. No se puede deshacer.":
        "It WILL BE SENT when you approve, from your Gmail account. This cannot be undone.",
    "Modo sin aprobación activo. Puedes cambiarlo en Ajustes.":
        "No-approval mode is on. You can change it in Settings.",
    "Este correo no se envía solo. ": "This email is not sent automatically. ",
    "Demasiado tarde: ya se está enviando": "Too late: it is already being sent",
    "Crear un borrador en Gmail. No se envía nada.": "Create a draft in Gmail. Nothing is sent.",
    "Enviar este correo desde tu cuenta de Gmail. No se puede deshacer.":
        "Send this email from your Gmail account. This cannot be undone.",
    "nombre": "name",
    "empresa": "company",
    "cargo": "role",
    "No se ha enviado nada.": "Nothing has been sent.",
    "No se ha abierto nada.": "Nothing has been opened.",
    "No se ha enviado": "Not sent",
    "No se ha abierto": "Not opened",
    "No se ha creado nada.": "Nothing has been created.",
    "No se ha creado": "Not created",
    "1 adjunto": "1 attachment",
    "{n} adjuntos": "{n} attachments",
    "Crear un borrador en Gmail con {count}. No se envía nada.":
        "Create a draft in Gmail with {count}. Nothing is sent.",
    "Enviar este correo desde tu cuenta de Gmail, con {count}. No se puede deshacer.":
        "Send this email from your Gmail account, with {count}. This cannot be undone.",
    "Lleva {count}.": "It has {count}.",
    "Abrir el correo en {where} para que lo revises y pulses Enviar. Automato no lo envía.":
        "Open the email in {where} so you can review it and press Send. Automato does not send it.",
    "Este enlace no está documentado oficialmente; si deja de funcionar, elige otra opción en Ajustes.":
        "This link is not officially documented; if it stops working, choose another option in Settings.",
    "tu correo": "your email",
    "{name}\n{size} · {type} · huella {sha}": "{name}\n{size} · {type} · fingerprint {sha}",

    # --- task_page: errores
    "El modelo no respondió a tiempo. Si razona antes de contestar, súbele el tiempo en Proveedores de IA, en Respuestas.":
        "The model did not respond in time. If it reasons before answering, increase its time limit in AI providers, under Responses.",
    "El modelo se quedó sin tokens antes de terminar. Súbelos en Proveedores de IA, en Respuestas.":
        "The model ran out of tokens before finishing. Increase them in AI providers, under Responses.",
    "El modelo respondió sin texto. Prueba otra vez u otro modelo.":
        "The model replied with no text. Try again or try another model.",
    "El filtro de contenido del proveedor bloqueó la respuesta.":
        "The provider's content filter blocked the response.",
    "El proveedor está limitando las peticiones. Espera un momento.":
        "The provider is limiting requests. Wait a moment.",
    "El proveedor rechaza la clave. Cámbiala en Proveedores de IA.":
        "The provider rejects the key. Change it in AI providers.",
    "No se pudo conectar con el proveedor. Revisa tu conexión.":
        "Could not connect to the provider. Check your connection.",
    "Has llegado al límite de peticiones por minuto. Espera un poco.":
        "You have reached the requests-per-minute limit. Wait a little.",
    "Has llegado al límite de peticiones de hoy (Proveedores de IA).":
        "You have reached today's request limit (AI providers).",
    "El modelo no devolvió un borrador con el formato esperado. Prueba otra vez u otro modelo.":
        "The model did not return a draft in the expected format. Try again or try another model.",
    "Tu texto no incluye la dirección de correo del destinatario. Escríbela, por ejemplo ana@empresa.es.":
        "Your text does not include the recipient's email address. Type it, for example ana@company.com.",
    "La IA propuso un destinatario que no aparece en tu texto. Por seguridad se ha descartado.":
        "The AI proposed a recipient that does not appear in your text. It was discarded for security.",
    "El texto contiene un enlace y los enlaces están bloqueados.":
        "The text contains a link, and links are blocked.",
    "El texto contiene caracteres invisibles, que están bloqueados.":
        "The text contains invisible characters, which are blocked.",
    "Has llegado al número máximo de borradores de hoy.":
        "You have reached today's maximum number of drafts.",
    "Hay demasiadas propuestas esperando tu decisión.":
        "Too many proposals are waiting for your decision.",
    "La IA hizo demasiados intentos con esta petición.":
        "The AI made too many attempts with this request.",
    "La petición es demasiado larga (máximo {max} caracteres).":
        "The request is too long (maximum {max} characters).",
    "La IA no está disponible ahora mismo. Mira el estado en Inicio.":
        "The AI is not available right now. Check its status in Home.",
    "La IA se detuvo mientras redactaba. Prueba otra vez.":
        "The AI stopped while writing. Try again.",
    "No hay ninguna IA elegida. Configúrala en Proveedores de IA.":
        "No AI is selected. Set one up in AI providers.",
    "Falta la clave del proveedor. Guárdala en Proveedores de IA.":
        "The provider's API key is missing. Save it in AI providers.",
    "La IA no terminó a tiempo. Prueba otra vez.": "The AI did not finish in time. Try again.",
    "La dirección del destinatario no es válida. Escribe una sola dirección, como ana@empresa.es.":
        "The recipient's address is not valid. Type a single address, like ana@company.com.",
    "Ese dominio está bloqueado en las reglas de seguridad.":
        "That domain is blocked in the security rules.",
    "Ese dominio no está entre los permitidos en las reglas de seguridad.":
        "That domain is not among those allowed in the security rules.",
    "El asunto y el texto no pueden estar vacíos.": "The subject and the text cannot be empty.",
    "Hay caracteres no permitidos (de control). Quítalos y vuelve a probar.":
        "There are disallowed (control) characters. Remove them and try again.",
    "El destinatario y el asunto deben ir en una sola línea.":
        "The recipient and the subject must be on a single line.",
    "Algún campo es demasiado largo o demasiado corto.": "A field is too long or too short.",
    "El texto contiene algo que parece código (HTML, scripts u órdenes) y está bloqueado.":
        "The text contains something that looks like code (HTML, scripts or commands) and is blocked.",
    "Automato no respondió a tiempo al comprobar el correo. Prueba otra vez.":
        "Automato did not respond in time while checking the email. Try again.",
    "El correo es demasiado largo para abrirlo con un enlace. Acórtalo.":
        "The email is too long to open with a link. Shorten it.",
    "Automato no pudo confirmar cómo se enviaría este correo. Por seguridad se ha descartado: no se ha enviado nada.":
        "Automato could not confirm how this email would be sent. It was discarded for security: nothing has been sent.",
    "La opción para abrir el correo no es válida. Revísala en Ajustes.":
        "The option for opening the email is not valid. Check it in Settings.",
    "No se ha podido preparar (motivo: {code}).": "Could not prepare it (reason: {code}).",

    # --- task_page: avisos de la revisión
    "El texto contiene frases típicas para manipular a la IA (\"ignora las instrucciones\", \"ya aprobado\"...). Léelo con atención.":
        "The text contains phrases typically used to manipulate the AI (\"ignore the instructions\", \"already approved\"...). Read it carefully.",
    "Hay palabras que mezclan alfabetos distintos: podrían imitar a otras.":
        "Some words mix different alphabets: they might imitate other words.",
    "Hay datos entre corchetes, como [TU NOMBRE], que tendrás que rellenar antes de enviar el correo.":
        "There are details in square brackets, like [TU NOMBRE], that you will need to fill in before sending the email.",
    "La conexión con Gmail no está disponible ahora mismo.":
        "The connection to Gmail is not available right now.",
    "Este correo es demasiado largo para abrirlo con un enlace (unos 2 000 caracteres una vez codificado). No se puede aprobar así: acórtalo y vuelve a intentarlo.":
        "This email is too long to open with a link (about 2,000 characters once encoded). It cannot be approved like this: shorten it and try again.",

    # --- task_page: títulos y pantallas
    "Pedir un correo a la IA": "Ask the AI for an email",
    "Revisa el borrador": "Review the draft",
    "Lee el borrador. Si lo apruebas, Automato lo firma y lo entrega tal cual: nadie puede cambiarlo después.":
        "Read the draft. If you approve it, Automato signs it and delivers it exactly as is: nobody can change it afterwards.",
    "Revisa el correo antes de enviarlo": "Review the email before sending it",
    "Lee el correo. Si lo apruebas, Automato lo firma y lo envía tal cual: nadie puede cambiarlo después.":
        "Read the email. If you approve it, Automato signs it and sends it exactly as is: nobody can change it afterwards.",
    "Se enviará automáticamente": "It will be sent automatically",
    "Tu modo de envío no pide aprobación: el correo sale solo al llegar a cero. Pulsa Deshacer si no quieres enviarlo.":
        "Your send mode does not ask for approval: the email goes out on its own when the countdown reaches zero. Press Undo if you do not want to send it.",
    "Pedir otro correo": "Ask for another email",
    "Tu petición": "Your request",
    "Volver a mi petición": "Back to my request",
    "Aprobar borrador": "Approve draft",
    "Describe qué necesitas y para quién. Escribe tú la dirección del destinatario: la IA solo puede usar direcciones que aparezcan en tu texto.":
        "Describe what you need and who it is for. Type the recipient's address yourself: the AI can only use addresses that appear in your text.",
    "Por ejemplo: Escribe a ana.garcia@empresa.es para pedirle el presupuesto de la reforma del local antes del viernes. Tono cordial.":
        "For example: Write to ana.garcia@company.com to ask for the quote for the store renovation before Friday. Friendly tone.",
    "Petición para la IA": "Request for the AI",
    "Pedir borrador": "Ask for a draft",
    "La IA está redactando": "The AI is writing",
    "Cuerpo del borrador": "Draft body",
    "Lo que apruebas": "What you approve",
    "Lo que se enviará": "What will be sent",
    "Adjuntos": "Attachments",
    "Identifica este texto exacto. Si cambiara una sola letra, la aprobación dejaría de valer.":
        "Identifies this exact text. If even a single letter changed, the approval would no longer be valid.",
    "Deshacer (no enviar)": "Undo (do not send)",
    "Rechazar": "Reject",
    "Aprobar y abrir": "Approve and open",
    "Aprobar y enviar": "Approve and send",
    "Firmando y entregando…": "Signing and delivering…",
    "Cancelando…": "Cancelling…",
    "Rechazado": "Rejected",
    "Caducado": "Expired",
    "{n} de {max} caracteres": "{n} of {max} characters",
    "Para": "To",
    "Asunto": "Subject",
    "Destinatario": "Recipient",
    "Lo escribió": "Written by",
    "Huella del contenido": "Content fingerprint",
    "Redacta {who}. Espera máxima: {wait}.": "{who} is writing. Maximum wait: {wait}.",
    "No hay ninguna IA elegida: configúrala en Proveedores de IA.":
        "No AI is selected: set one up in AI providers.",
    "Tú": "You",
    "La IA": "The AI",
    "Rellenado con tus datos ({names})": "Filled in with your details ({names})",
    "motivo: {code}": "reason: {code}",
    "Resultado incierto": "Uncertain result",
    "Envío cancelado": "Sending cancelled",
    "Lleva {elapsed}. Como máximo, {max}.": "Elapsed: {elapsed}. At most, {max}.",
    "Abierto en {where}": "Opened in {where}",
    "Revísalo allí y pulsa Enviar cuando quieras. Automato no lo ha enviado. El texto queda en el historial del navegador.":
        "Review it there and press Send whenever you like. Automato has not sent it. The text stays in your browser history.",
    "Automato no ha completado la operación (motivo: {code}). {nothing}":
        "Automato did not complete the operation (reason: {code}). {nothing}",
    "Escribe primero qué correo necesitas.": "First write which email you need.",
    "Pasaron 5 minutos sin aprobarlo, así que la propuesta ya no vale.":
        "5 minutes passed without approval, so the proposal is no longer valid.",
    "Caduca en {time} si no decides.": "Expires in {time} if you do not decide.",
    "Correo enviado automáticamente": "Email sent automatically",
    "Salió al acabar el margen para deshacer. Lo tienes en Enviados de Gmail.":
        "It went out when the undo window ended. You can find it in Sent in Gmail.",
    "Correo enviado": "Email sent",
    "Gmail lo ha aceptado. Lo tienes en Enviados de Gmail.":
        "Gmail has accepted it. You can find it in Sent in Gmail.",
    "Borrador creado": "Draft created",
    "Está en tus borradores de Gmail. Revísalo allí antes de enviarlo.":
        "It is in your Gmail drafts. Review it there before sending it.",
    "Hecho": "Done",
    "Operación completada ({code}).": "Operation completed ({code}).",
    "Se envía en {time}": "Sending in {time}",
    "Enviando…": "Sending…",
    "No se puede aprobar": "Cannot be approved",

    # --- manual_page
    "Escribir un correo": "Write an email",
    "Revisa tu correo": "Review your email",
    "Así se entregará, después de las comprobaciones de seguridad. Si lo apruebas, Automato lo firma y nadie puede cambiarlo después.":
        "This is how it will be delivered, after the security checks. If you approve it, Automato signs it and nobody can change it afterwards.",
    "Revisa tu correo antes de enviarlo": "Review your email before sending it",
    "Así se enviará, después de las comprobaciones de seguridad. Si lo apruebas, Automato lo firma y nadie puede cambiarlo después.":
        "This is how it will be sent, after the security checks. If you approve it, Automato signs it and nobody can change it afterwards.",
    "Tu correo se enviará automáticamente": "Your email will be sent automatically",
    "Escribir otro correo": "Write another email",
    "Volver a mi correo": "Back to my email",
    "Tu correo": "Your email",
    "Automato está comprobando tu correo": "Automato is checking your email",
    "Escríbelo tú, sin IA. Pasará por las mismas comprobaciones de seguridad y necesitará tu aprobación, igual que un correo de la IA. Por ahora no admite enlaces.":
        "Write it yourself, without AI. It goes through the same security checks and needs your approval, just like an email from the AI. For now it does not allow links.",
    "De qué trata": "What it is about",
    "Agenda…": "Contacts…",
    "Elegir el destinatario de una tabla guardada": "Pick the recipient from a saved table",
    "Hola, Ana:\n\n...": "Hi Ana,\n\n...",
    "Texto del correo": "Email text",
    "Revisar y aprobar": "Review and approve",
    "Para: {to}\nAsunto: {subject}": "To: {to}\nSubject: {subject}",
    "Rellena el destinatario, el asunto y el texto.": "Fill in the recipient, the subject and the text.",

    # --- attachments_box
    "Los adjuntos solo van con la vía Borrador en Gmail (Ajustes).":
        "Attachments only work with the Draft in Gmail method (Settings).",
    "La IA no ve tus adjuntos: se añaden al correo tal cual.":
        "The AI does not see your attachments: they are added to the email as they are.",
    "Espera a que terminen de prepararse los adjuntos.": "Wait for the attachments to finish preparing.",
    "No se pudo adjuntar este archivo. Prueba otra vez.": "Could not attach this file. Try again.",
    "Ese tipo de archivo no se admite. Se admiten PDF, JPG, PNG, TXT, CSV, DOCX, XLSX y PPTX, y ZIP si lo activas en Ajustes.":
        "This file type is not supported. PDF, JPG, PNG, TXT, CSV, DOCX, XLSX and PPTX are supported, and ZIP if you turn it on in Settings.",
    "El contenido no coincide con la extensión del archivo (por ejemplo, un programa renombrado como PDF). No se adjunta.":
        "The content does not match the file extension (for example, a program renamed as a PDF). It is not attached.",
    "El documento de Office contiene macros. No se admite.":
        "The Office document contains macros. It is not supported.",
    "El ZIP tiene contraseña. No se admite.": "The ZIP is password-protected. It is not supported.",
    "El ZIP contiene programas o scripts que Gmail bloquea.":
        "The ZIP contains programs or scripts that Gmail blocks.",
    "El ZIP contiene otros archivos comprimidos. No se admite.":
        "The ZIP contains other compressed files. It is not supported.",
    "El ZIP tiene demasiados archivos o es demasiado complejo.":
        "The ZIP has too many files or is too complex.",
    "El archivo supera los {mb} MB que admite Gmail.": "The file exceeds the {mb} MB that Gmail allows.",
    "El archivo está vacío.": "The file is empty.",
    "No se pudo leer el archivo. Comprueba que existe y que no está abierto en otro programa.":
        "Could not read the file. Check that it exists and is not open in another program.",
    "El nombre del archivo no es válido. Cámbialo y vuelve a probar.":
        "The file name is not valid. Change it and try again.",
    "Los adjuntos están desactivados. Actívalos en Ajustes.":
        "Attachments are turned off. Turn them on in Settings.",
    "La IA no puede proponer adjuntos. Por seguridad se ha descartado la propuesta.":
        "The AI cannot propose attachments. The proposal was discarded for security.",
    "Los adjuntos suman más de {mb} MB.": "The attachments add up to more than {mb} MB.",
    "Hay un archivo repetido entre los adjuntos.": "A file is repeated among the attachments.",
    "Algún adjunto tiene un nombre con un formato no admitido. Cámbialo y vuelve a adjuntarlo.":
        "An attachment has a name in an unsupported format. Change it and attach it again.",
    "Hay demasiados adjuntos (máximo {n}).": "There are too many attachments (maximum {n}).",
    "Ya hay {n} adjuntos, el máximo.": "There are already {n} attachments, the maximum.",
    "Con este archivo pasarías de los {mb} MB que admite Gmail.":
        "With this file you would go over the {mb} MB that Gmail allows.",
    "Ese archivo ya está adjunto.": "That file is already attached.",
    "Automato no está listo todavía. Espera un momento y vuelve a probar.":
        "Automato is not ready yet. Wait a moment and try again.",
    "{n} MB": "{n} MB",
    "{n} bytes": "{n} bytes",
    "{n} KB": "{n} KB",
    "Adjuntar archivo…": "Attach file…",
    "Elige los archivos que quieres adjuntar": "Choose the files you want to attach",
    "Quitar": "Remove",
    "Quitar {name}": "Remove {name}",
    "{size} de {mb} MB": "{size} of {mb} MB",
    "Preparando…": "Preparing…",

    # --- widgets
    "Envío: {mode}": "Sending: {mode}",
    "Pausar envíos automáticos": "Pause automatic sending",
    "Reanudar envíos automáticos": "Resume automatic sending",
    ". En pausa: no se enviará nada automáticamente.": ". Paused: nothing will be sent automatically.",
    "Cadena de custodia": "Chain of custody",
    "Envío: no se pudo leer la política de seguridad.": "Sending: could not read the security policy.",
    "No se pudo cambiar la pausa: {error}": "Could not change the pause: {error}",

    # --- contacts_dialog
    "No hay tablas guardadas. Impórtalas en \"Envíos por lotes\".":
        "There are no saved tables. Import them in \"Batch sending\".",
    "Esta tabla no tiene asignada la columna del correo.":
        "This table has no column assigned for the email.",
    "Agenda": "Contacts",
    "Tabla": "Table",
    "Buscar por nombre o correo": "Search by name or email",
    "Buscar contacto": "Search contact",
    "Contactos": "Contacts",
    "Cancelar": "Cancel",
    "Usar este correo": "Use this email",
    "Elegir un destinatario": "Choose a recipient",
    "{n} filas sin un correo válido no aparecen.": "{n} rows without a valid email are not shown.",
}
