"""Traducciones al inglés: pantalla de proveedores de IA."""
EN = {
    "Cancelar": "Cancel",
    "Pega aquí la clave": "Paste the key here",
    "Clave del proveedor": "Provider key",
    "Añadir proveedor": "Add provider",
    "Elige la compañía de IA. Necesitarás la clave (API key) que te da en su web, salvo si la IA funciona en tu propio equipo.":
        "Choose the AI company. You will need the API key it gives you on its website, unless the AI runs on your own computer.",
    "Otra compañía compatible con OpenAI": "Another OpenAI-compatible company",
    "Google Gemini (compatibilidad OpenAI, beta)": "Google Gemini (OpenAI compatibility, beta)",
    "Ollama (local)": "Ollama (local)",
    "Nombre": "Name",
    "Dirección de la API": "API address",
    "Clave": "Key",
    "Vaciar el portapapeles al guardar": "Clear the clipboard when saving",
    "Se guarda en el Administrador de credenciales de Windows. Automato no la vuelve a mostrar nunca.":
        "It is saved in the Windows Credential Manager. Automato never shows it again.",
    "Escribe el nombre y la dirección de la API.": "Enter the name and the API address.",
    "Cambiar clave": "Change key",
    "La nueva clave sustituye a la que tengas guardada para {name}.":
        "The new key replaces the one you have saved for {name}.",
    "Guardar clave": "Save key",
    "Elegir modelo": "Choose model",
    "Modelos que {name} ofrece con tu clave. Para redactar correos elige uno de chat.":
        "Models that {name} offers with your key. To write emails, choose a chat model.",
    "Buscar modelo": "Search models",
    "Pidiendo la lista al proveedor…": "Asking the provider for the list…",
    "Modelos disponibles": "Available models",
    "¿No aparece? Escríbelo:": "Not listed? Type it:",
    "Usar este modelo": "Use this model",
    "{n} modelos.": "{n} models.",
    "El proveedor no ha devuelto ningún modelo. Escríbelo abajo.":
        "The provider returned no models. Type it below.",
    "   (no redacta: {kind})": "   (does not write: {kind})",
    "lectura de documentos (OCR)": "document reading (OCR)",
    "embeddings": "embeddings",
    "reranking": "reranking",
    "filtro de seguridad": "safety filter",
    "imagen": "image",
    "audio": "audio",
    "puntuación (reward)": "scoring (reward)",
    "No se pudo obtener la lista: {message} Puedes escribir el modelo abajo.":
        "Could not get the list: {message} You can type the model below.",
    "Elige un modelo de la lista o escribe su nombre exacto.":
        "Choose a model from the list or type its exact name.",
    "Modelo que no es de chat": "Not a chat model",
    "Por su nombre, {model} parece un modelo de {kind}. Lo más probable es que no sepa redactar correos.":
        "Going by its name, {model} looks like a {kind} model. It most likely cannot write emails.",
    "Usarlo igualmente": "Use it anyway",
    "Respuestas de este modelo": "Responses from this model",
    "Los modelos que razonan antes de contestar necesitan más tiempo y más tokens. Estos valores solo afectan a {model}.":
        "Models that reason before answering need more time and more tokens. These values only affect {model}.",
    "Usar los valores generales": "Use the general values",
    "Tiempo máximo de espera": "Maximum wait time",
    "Tokens máximos por respuesta": "Maximum tokens per response",
    "Guardar": "Save",
    "Límites de uso": "Usage limits",
    "Frenan el gasto aunque algo falle. Ponlos por debajo de lo que permita tu plan con el proveedor.":
        "They cap spending even if something goes wrong. Set them below what your plan with the provider allows.",
    "Peticiones por minuto": "Requests per minute",
    "Peticiones al día": "Requests per day",
    "Guardar límites": "Save limits",
    "Proveedores de IA": "AI providers",
    "La compañía de IA que redacta tus borradores. Solo trabaja una a la vez. Al guardar un cambio, Automato se reinicia en unos segundos para usarlo.":
        "The AI company that writes your drafts. Only one works at a time. When you save a change, Automato restarts in a few seconds to apply it.",
    "Tus proveedores": "Your providers",
    "Cambiar límites": "Change limits",
    "Aún no tienes ningún proveedor. Añade uno para que la IA pueda redactar tus correos.":
        "You don't have any provider yet. Add one so the AI can write your emails.",
    "Ajustar": "Adjust",
    "Dirección": "Address",
    "Modelo": "Model",
    "Respuestas": "Responses",
    "Usar este proveedor": "Use this provider",
    "Eliminar": "Delete",
    "No se pudo leer la configuración de proveedores ({e}).":
        "Could not read the provider settings ({e}).",
    "Como máximo {per_minute} peticiones por minuto y {per_day} al día. Hoy llevas {used}.":
        "At most {per_minute} requests per minute and {per_day} per day. Today you have made {used}.",
    "En uso": "In use",
    "Sin usar": "Not in use",
    "En uso: es la IA que redacta tus borradores": "In use: this is the AI that writes your drafts",
    "No necesita (funciona en tu equipo)": "Not needed (runs on your computer)",
    "Guardada": "Saved",
    "Falta. Sin clave no puede trabajar.": "Missing. Without a key it cannot work.",
    "Sin elegir": "Not chosen",
    "Hasta {tokens} tokens y {seconds} s de espera (propios de este modelo)":
        "Up to {tokens} tokens and {seconds} s of waiting (specific to this model)",
    "Hasta {tokens} tokens y {seconds} s de espera":
        "Up to {tokens} tokens and {seconds} s of waiting",
    "Para usarlo, guarda su clave y elige un modelo.": "To use it, save its key and choose a model.",
    "Para usarlo, elige un modelo.": "To use it, choose a model.",
    "Proveedor añadido. Ahora elige el modelo que redactará.":
        "Provider added. Now choose the model that will write.",
    "Clave guardada.": "Key saved.",
    "Ahora {name} redacta con {model}.": "{name} now writes with {model}.",
    "Límites del modelo guardados.": "Model limits saved.",
    "Límites de uso guardados.": "Usage limits saved.",
    "{name} es ahora la IA que redacta tus borradores.": "{name} is now the AI that writes your drafts.",
    "Se eliminará {name} y su clave guardada. No se puede deshacer. Es la IA en uso: hasta que elijas otra, no se podrán redactar correos.":
        "{name} and its saved key will be deleted. This cannot be undone. It is the AI in use: until you choose another one, emails cannot be written.",
    "Se eliminará {name} y su clave guardada. No se puede deshacer.":
        "{name} and its saved key will be deleted. This cannot be undone.",
    "Eliminar proveedor": "Delete provider",
    "{name} eliminado.": "{name} deleted.",
    "Identificador de proveedor no válido.": "Invalid provider identifier.",
    "Ese proveedor ya no existe.": "That provider no longer exists.",
    "El proveedor no respondió a tiempo.": "The provider did not respond in time.",
    "No se pudo obtener la lista de modelos.": "Could not get the list of models.",
    "Error desconocido.": "Unknown error.",
    "La lista de modelos no tiene el formato esperado.": "The model list is not in the expected format.",
}
