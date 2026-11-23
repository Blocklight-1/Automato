"""Adaptadores por "dialecto" de API.

openai_compatible: el estándar de facto (OpenAI, NVIDIA NIM, Gemini vía su
capa de compatibilidad, Ollama, LM Studio, Mistral, Groq, OpenRouter, ...).
  - Chat:    POST {base}/chat/completions -> choices[0].message.content
  - Modelos: GET  {base}/models           -> data[].id
  Fuentes y notas: docs/PROVIDERS.md.

Un proveedor con API propia no compatible necesita su propio dialecto aquí;
el resto de Automato no cambia.
"""
from __future__ import annotations

from ai_gateway.http_client import PinnedClient, ProviderError
from ai_gateway.providers_config import MODEL_ID

MAX_MODELS = 2000


def list_models(client: PinnedClient, dialect: str) -> list[str]:
    if dialect != "openai_compatible":
        raise ProviderError("unknown_dialect")
    obj = client.request("GET", "/models")
    data = obj.get("data")
    if not isinstance(data, list):
        raise ProviderError("models_not_supported")
    ids = []
    for item in data[:MAX_MODELS]:
        mid = item.get("id") if isinstance(item, dict) else None
        # Los nombres vienen del proveedor: solo se aceptan identificadores
        # con caracteres seguros, para que no puedan inyectar nada al mostrarse.
        if isinstance(mid, str) and MODEL_ID.fullmatch(mid):
            ids.append(mid)
    return sorted(set(ids))


def complete(client: PinnedClient, provider: dict, messages: list[dict],
             max_output_tokens: int) -> str:
    if provider["dialect"] != "openai_compatible":
        raise ProviderError("unknown_dialect")
    body = {"model": provider["model"], "messages": messages,
            provider["token_param"]: max_output_tokens, "stream": False}
    if provider["json_mode"]:
        body["response_format"] = {"type": "json_object"}
    obj = client.request("POST", "/chat/completions", body)
    try:
        content = obj["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ProviderError("unexpected_response") from None
    if not isinstance(content, str):
        raise ProviderError("unexpected_response")
    return content
