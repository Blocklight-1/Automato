"""Relleno de los marcadores de la IA con los datos del usuario (Fase 4, paso 4a).

Diseño aprobado por el usuario (2026-11-25):
* Lo hace el Bridge, NUNCA la IA, con los datos que el usuario guardó en su
  política (bloque "profile"), y solo si activó el relleno.
* Se hace ANTES de validar la propuesta: los filtros, los avisos y el hash que
  el usuario aprueba (y que firma el Supervisor) cubren el texto final.
* Solo marcadores EXACTOS de una lista cerrada, solo en el asunto y el cuerpo
  (nunca en el destinatario) y solo en las propuestas de la IA.
* Los datos no se envían a la IA: el Worker no los ve.
"""
from __future__ import annotations

# Marcador -> campo del perfil. Español e inglés, como en el prompt del Worker.
PLACEHOLDERS = {
    "[TU NOMBRE]": "name", "[YOUR NAME]": "name",
    "[EMPRESA]": "company", "[TU EMPRESA]": "company",
    "[COMPANY]": "company", "[YOUR COMPANY]": "company",
    "[TU CARGO]": "role", "[CARGO]": "role",
    "[YOUR POSITION]": "role", "[POSITION]": "role",
}
FIELDS_TO_FILL = ("subject", "body")


def fill(args: dict, profile: dict) -> tuple[dict, list[str]]:
    """Devuelve (args con los marcadores sustituidos, campos del perfil usados).

    No toca nada si el relleno está desactivado o falta el dato. El resultado
    debe pasar después por permissions.validate_proposal().
    """
    if not profile.get("fill_placeholders"):
        return args, []
    out, used = dict(args), set()
    for fld in FIELDS_TO_FILL:
        text = out.get(fld)
        if type(text) is not str:
            continue
        for marker, key in PLACEHOLDERS.items():
            value = profile.get(key, "")
            if value and marker in text:
                text = text.replace(marker, value)
                used.add(key)
        out[fld] = text
    return out, sorted(used)
