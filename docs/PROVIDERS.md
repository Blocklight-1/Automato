# Proveedores de IA

## Cómo se configuran

Desde `C:\dev\Automato`, en una terminal normal de Windows:

| Comando | Qué hace |
|---|---|
| `python -I main.py provider show` | Proveedor activo, modelo, **límites** y uso de hoy |
| `python -I main.py provider presets` | Plantillas disponibles |
| `python -I main.py provider add nvidia --preset nvidia` | Añade NVIDIA y pide la API key (no se ve al escribirla) |
| `python -I main.py provider add miapi --base-url https://.../v1 --name "Mi API"` | Cualquier proveedor compatible con OpenAI |
| `python -I main.py provider models nvidia` | Lista los modelos disponibles para tu clave |
| `python -I main.py provider select nvidia` | Muestra la lista numerada y eliges el modelo |
| `python -I main.py provider select nvidia --model <id>` | Elige un modelo escribiendo su nombre |
| `python -I main.py provider limits --rpm 30 --rpd 1000 --max-tokens 2000 --timeout 60` | Ajusta los límites |
| `python -I main.py provider set-key nvidia` | Sustituye la clave |
| `python -I main.py provider remove nvidia` | Elimina el proveedor y su clave |

Las claves se guardan en Windows Credential Manager (`Automato/provider/<id>/api-key`). Nunca se escriben en `providers.json` ni en los registros.

## Dialectos implementados

| Dialecto | Estado | Proveedores |
|---|---|---|
| `openai_compatible` | Implementado y probado con un proveedor falso local | NVIDIA NIM, OpenAI, Gemini (capa de compatibilidad, beta), Ollama, LM Studio y cualquier API compatible |
| `anthropic` | **Pendiente**: la documentación consultada era contradictoria sobre la cabecera de autenticación | Anthropic |

## Fuentes oficiales consultadas (23-11-2026)

- **NVIDIA:** `POST https://integrate.api.nvidia.com/v1/chat/completions` con `Authorization: Bearer`.
  - Fuentes: docs.api.nvidia.com/nim/reference/llm-apis y la página de `meta/llama-3.1-8b-instruct`.
  - `GET /v1/models` en el servicio en la nube: no aparece en la documentación del servicio (solo en la de contenedores locales), pero **funciona**. Comprobado el 23-11-2026 con una clave real gratuita: devolvió 32 modelos. La lista incluye modelos que no son de chat (embeddings, filtros de seguridad, visión, vídeo); para redactar hay que elegir uno de chat.
  - **No documentado:** `response_format` (modo JSON) para el modelo consultado. Por eso la plantilla `nvidia` lo deja desactivado.
- **OpenAI:**
  - `GET /v1/models` devuelve `data[].id`.
  - En `/v1/chat/completions`, `max_tokens` está obsoleto y se usa `max_completion_tokens` (la plantilla lo usa).
  - Admite `response_format`.
  - Fuente: developers.openai.com/api/reference.
- **Gemini:**
  - Capa compatible con OpenAI en `https://generativelanguage.googleapis.com/v1beta/openai/` (beta), con `/models`.
  - Fuente: aistudio.google.com/docs/openai.
- **Ollama:**
  - `http://localhost:11434/v1` es compatible con OpenAI, con `/v1/models` y `max_tokens`. Ignora la clave.
  - Fuente: docs.ollama.com/openai.
- **Anthropic:** `GET /v1/models` y `POST /v1/messages` confirmados, pero hay dudas sobre las cabeceras. No implementado.

## Cómo usa Automato la IA

```
Usuario ─tarea─▶ Supervisor ─▶ Bridge ─▶ AI Worker (AppContainer, sin red)
                                 ▲  │ llm_request (solo mensajes de texto)
                                 │  ▼
                     AI Gateway (única red) ─▶ proveedor configurado
```

- El Worker solo envía **mensajes de texto**. No existe ningún campo para elegir el proveedor, el modelo, la dirección o los tokens; si lo intenta, se considera una violación del protocolo y el Worker se reinicia.
- El Bridge limita cada tarea a 3 llamadas al modelo, una a la vez y con 14 000 caracteres como máximo, y registra en la auditoría el proveedor y el modelo usados, sin guardar el contenido.
- El Gateway aplica los límites por minuto y por día, y borra la API key si el proveedor la devuelve dentro del texto.
- **El destinatario debe aparecer escrito por el usuario en la tarea.** Si el modelo propone otra dirección, por error o por una inyección de prompt, la propuesta se rechaza (`recipient_not_in_task`).
- El borrador sale en el idioma de la tarea y queda pendiente de aprobación expresa.
- Cambiar de proveedor o de modelo surte efecto al reiniciar Automato. Cada ejecución de `main.py task` arranca de nuevo, así que lo aplica al momento.

```powershell
python -I main.py task "Escribe a ana@example.com pidiendo cita para la semana próxima"
```

## Límites por defecto (ajustables)

| Límite | Valor por defecto |
|---|---|
| Peticiones por minuto | 30 |
| Peticiones por día | 1 000 |
| Tokens por respuesta | 2 000 |
| Tiempo máximo de espera | 60 s |
| Tamaño máximo de respuesta | 2 MiB |
