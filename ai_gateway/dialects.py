"""Adaptadores por "dialecto" de API.

openai_compatible: el estándar de facto (OpenAI, NVIDIA NIM, Gemini vía su
capa de compatibilidad, Ollama, LM Studio, Mistral, Groq, OpenRouter, ...).
  - Chat:    POST {base}/chat/completions -> choices[0].message.content
  - Modelos: GET  {base}/models           -> data[].id
  Fuentes y notas: docs/PROVIDERS.md.

anthropic: API de mensajes de Anthropic (Claude).
  - Chat:    POST {base}/messages -> content[] (bloques "text"; los "thinking"
             solo se cuentan)
  - Modelos: GET  {base}/models   -> data[].id (solo la primera página)
  - Cabeceras: x-api-key y anthropic-version.

Un proveedor con API propia no compatible necesita su propio dialecto aquí;
el resto de Automato no cambia.
"""
from __future__ import annotations

from ai_gateway.http_client import PinnedClient, ProviderError
from ai_gateway.providers_config import MODEL_ID

MAX_MODELS = 2000
ANTHROPIC_VERSION = "2026-10-21"
DIALECTS = ("openai_compatible", "anthropic")


def client_options(dialect: str) -> dict:
    """Forma de autenticarse y cabeceras fijas de cada dialecto."""
    if dialect == "anthropic":
        return {"auth": "x-api-key", "extra_headers": {"anthropic-version": ANTHROPIC_VERSION}}
    return {"auth": "bearer", "extra_headers": {}}


def list_models(client: PinnedClient, dialect: str) -> list[str]:
    if dialect not in DIALECTS:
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


# finish_reason conocidos de la API compatible con OpenAI. Cualquier otro valor
# se registra como "other" para que el proveedor no pueda escribir texto libre
# en la auditoría.
FINISH_REASONS = frozenset({"stop", "length", "content_filter", "tool_calls",
                            "function_call"})
# Campos donde algunos proveedores devuelven el razonamiento del modelo
# (NVIDIA, DeepSeek, vLLM: reasoning_content; OpenRouter y otros: reasoning).
REASONING_FIELDS = ("reasoning_content", "reasoning")


def _diagnose(choice: dict, message: dict) -> dict:
    """Metadatos de la respuesta: motivo de fin y tamaño del razonamiento.
    Nunca guarda el contenido."""
    finish = choice.get("finish_reason")
    if finish is None:
        finish = "none"
    elif finish not in FINISH_REASONS:
        finish = "other"
    reasoning = sum(len(message[f]) for f in REASONING_FIELDS
                    if isinstance(message.get(f), str))
    return {"finish_reason": finish, "reasoning_chars": reasoning}


def complete(client: PinnedClient, provider: dict, messages: list[dict],
             max_output_tokens: int) -> tuple[str, dict]:
    """Devuelve (texto, diagnóstico). Distingue por qué no hay texto útil:
    max_tokens_reached (cortado por el límite de tokens, a menudo porque un
    modelo de razonamiento los gastó pensando), content_filtered y
    empty_content."""
    if provider["dialect"] == "anthropic":
        return _complete_anthropic(client, provider, messages, max_output_tokens)
    if provider["dialect"] != "openai_compatible":
        raise ProviderError("unknown_dialect")
    body = {"model": provider["model"], "messages": messages,
            provider["token_param"]: max_output_tokens, "stream": False}
    if provider["json_mode"]:
        body["response_format"] = {"type": "json_object"}
    obj = client.request("POST", "/chat/completions", body)
    try:
        choice = obj["choices"][0]
        message = choice["message"]
        if not isinstance(choice, dict) or not isinstance(message, dict):
            raise TypeError
    except (KeyError, IndexError, TypeError):
        raise ProviderError("unexpected_response") from None
    info = _diagnose(choice, message)
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise ProviderError("unexpected_response", detail=info)
    if info["finish_reason"] == "content_filter":
        raise ProviderError("content_filtered", detail=info)
    if info["finish_reason"] == "length":
        # Una respuesta cortada no sirve: el JSON quedaría incompleto.
        raise ProviderError("max_tokens_reached", detail=info)
    if not content or not content.strip():
        raise ProviderError("empty_content", detail=info)
    return content, info


# stop_reason de Anthropic traducido al vocabulario común (finish_reason).
_ANTHROPIC_STOP = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length",
                   "refusal": "content_filter", "tool_use": "tool_calls"}


def _complete_anthropic(client: PinnedClient, provider: dict, messages: list[dict],
                        max_output_tokens: int) -> tuple[str, dict]:
    """POST /messages. Los mensajes "system" van al campo `system` de primer
    nivel; el resto (user/assistant) se envía en orden. No se envían
    temperature/top_p/top_k (la versión 2026-10-21 los rechaza) ni thinking:
    cada modelo usa su modo por defecto. Los tokens de razonamiento cuentan
    dentro de max_tokens."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    convo = [{"role": m["role"], "content": m["content"]}
             for m in messages if m["role"] != "system"]
    body = {"model": provider["model"], "max_tokens": max_output_tokens, "messages": convo}
    if system:
        body["system"] = system
    obj = client.request("POST", "/messages", body)
    blocks = obj.get("content")
    if not isinstance(blocks, list):
        raise ProviderError("unexpected_response")
    stop = obj.get("stop_reason")
    finish = "none" if stop is None else _ANTHROPIC_STOP.get(stop, "other")
    texts, reasoning = [], 0
    for b in blocks:
        if not isinstance(b, dict):
            raise ProviderError("unexpected_response")
        if b.get("type") == "text" and isinstance(b.get("text"), str):
            texts.append(b["text"])
        elif b.get("type") == "thinking" and isinstance(b.get("thinking"), str):
            reasoning += len(b["thinking"])
    info = {"finish_reason": finish, "reasoning_chars": reasoning}
    if finish == "content_filter":
        raise ProviderError("content_filtered", detail=info)
    if finish == "length":
        raise ProviderError("max_tokens_reached", detail=info)
    content = "".join(texts)
    if not content.strip():
        raise ProviderError("empty_content", detail=info)
    return content, info
