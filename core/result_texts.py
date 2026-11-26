"""Textos de los resultados de crear un borrador o enviar (Fase 4).

Los comparten la orden `main.py task` y la interfaz, para no duplicarlos.
GUI_OVERRIDES cambia los textos que en la terminal mandan a una orden: en la
interfaz, la cuenta se conecta en Ajustes.
"""

DRAFT_RESULTS = {
    "not_implemented": "Aprobación válida, pero este conector no crea borradores: "
                       "no se ha creado nada.",
    "gmail_not_connected": "Gmail no está conectado: no se ha creado nada. "
                           "Conéctalo con: python -I main.py gmail connect",
    "gmail_reconnect_needed": "Google ha invalidado el permiso (p. ej., cambio de contraseña): "
                              "no se ha creado nada. Vuelve a conectar con: "
                              "python -I main.py gmail connect",
    "gmail_auth_failed": "No se pudo renovar el acceso a Gmail: no se ha creado nada. "
                         "Inténtalo más tarde.",
    "gmail_forbidden": "Gmail rechazó la operación (permiso insuficiente): no se ha creado nada.",
    "gmail_rate_limited": "Gmail limita las peticiones ahora mismo: no se ha creado nada. "
                          "Espera un momento.",
    "gmail_unsafe_content": "El contenido no superó la comprobación final del conector: "
                            "no se ha creado nada.",
    "gmail_unavailable": "Gmail no respondió con claridad: el borrador PODRÍA haberse creado. "
                         "Revisa tus Borradores antes de repetir la tarea.",
    "gmail_error": "Gmail rechazó la petición: no se ha creado nada.",
    # Envío (paso 3b)
    "gmail_send_uncertain": "Gmail no respondió con claridad: el correo PODRÍA haberse "
                            "enviado. Revisa Enviados antes de repetir.",
    "send_disabled": "El modo de envío es 'borrador': no se ha enviado nada.",
    "auto_not_allowed": "El modo de envío no permite enviar este correo sin aprobación.",
    "auto_with_warnings": "El correo lleva avisos: no se envía sin tu aprobación.",
    "auto_with_attachments": "El correo lleva adjuntos: no se envía sin tu aprobación "
                             "(puedes cambiarlo en Ajustes).",
    # Adjuntos (paso 5)
    "attachment_missing": "No se encontró la copia del adjunto: no se ha creado ni "
                          "enviado nada. Vuelve a adjuntarlo.",
    "attachment_mismatch": "El adjunto no coincide con el que aprobaste: por seguridad no "
                           "se ha creado ni enviado nada.",
    "message_too_large": "El correo con sus adjuntos es demasiado grande para Gmail: no se "
                         "ha creado ni enviado nada.",
    "sending_paused": "Los envíos automáticos están en pausa: no se ha enviado nada.",
    "hourly_send_limit": "Se ha alcanzado tu límite de envíos por hora: no se ha enviado nada.",
    "daily_send_limit": "Se ha alcanzado tu límite de envíos por día: no se ha enviado nada.",
    "send_log_corrupt": "El registro de envíos está dañado: por seguridad no se envía nada.",
    "approval_ttl_too_short": "La aprobación caduca antes de que acabe el margen para "
                              "deshacer: este correo necesita tu aprobación.",
    "auto_send_skipped": "No se pudo leer la política de envío: nada se envía solo.",
}

GUI_OVERRIDES = {
    "gmail_not_connected": "Gmail no está conectado: no se ha creado nada. Conéctalo en "
                           "Ajustes → Cuenta de Gmail.",
    "gmail_reconnect_needed": "Google ha invalidado el permiso (p. ej., cambio de "
                              "contraseña): no se ha creado nada. Vuelve a conectar la "
                              "cuenta en Ajustes → Cuenta de Gmail.",
}


def gui_text(code: str | None) -> str | None:
    """Texto de la interfaz para un código, o None si no hay uno fijo."""
    if not code:
        return None
    return GUI_OVERRIDES.get(code) or DRAFT_RESULTS.get(code)
