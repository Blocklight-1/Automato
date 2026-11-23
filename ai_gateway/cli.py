"""Comandos `python -I main.py provider ...` (configuración hasta la Fase 3).

La API key se introduce con getpass: no se ve en pantalla, no queda en el
historial de la terminal y se guarda directamente en Credential Manager.
Cada cambio de configuración queda registrado en la auditoría (cadena
"config"), sin secretos.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys

from ai_gateway import dialects
from ai_gateway import providers_config as pc
from ai_gateway.http_client import PinnedClient, ProviderError
from ai_gateway.rate_limit import RateLimiter
from core import paths, secrets_store, winsec
from core import validation as v
from core.audit_log import AuditLog


class CliError(Exception):
    pass


def obtain_key(prompt: str, from_clipboard: bool, read_key) -> str:
    """Obtiene la API key oculta o desde el portapapeles y la valida.

    Nunca la muestra: solo confirma cuántos caracteres se han recibido.
    """
    if from_clipboard:
        from ai_gateway.clipboard import ClipboardError, take_text
        try:
            key = take_text().strip()
        except ClipboardError as e:
            raise CliError(str(e)) from None
        print("Clave leída del portapapeles (el portapapeles se ha vaciado).")
    else:
        print("(Al escribir o pegar no se verá nada; es normal. Pegue con clic derecho "
              "y pulse Enter.)")
        key = read_key(prompt).strip()
    if any(not c.isprintable() for c in key):
        raise CliError("Se recibió un carácter de control: probablemente Ctrl+V no pegó la "
                       "clave. Copie la clave y repita el comando añadiendo --from-clipboard.")
    if not key:
        raise CliError("No se recibió ninguna clave.")
    if not 8 <= len(key) <= 2000:
        raise CliError(f"La clave recibida tiene {len(key)} caracteres: longitud no válida.")
    bad = [(i, c) for i, c in enumerate(key, 1) if not c.isascii() or c.isspace()]
    if bad:
        # Se describe SOLO el carácter extraño (espacio, guion tipográfico...),
        # nunca la clave: esos caracteres no forman parte de una clave real.
        import unicodedata
        detail = ", ".join(f"posición {i}: U+{ord(c):04X} {unicodedata.name(c, 'sin nombre')}"
                           for i, c in bad[:3])
        raise CliError(f"La clave contiene caracteres que no pueden ser parte de una API key "
                       f"({detail}). Suele ocurrir al copiar desde una web: copie de nuevo "
                       f"solo la clave, o péguela con clic derecho sin --from-clipboard.")
    print(f"Clave recibida: {len(key)} caracteres.")
    return key


class ProviderCli:
    def __init__(self, data: paths.DataPaths, audit_key: str | None = None):
        self.data = data
        for d in data.all_dirs():
            d.mkdir(parents=True, exist_ok=True)
        self.cfg = pc.load(data.config_dir)
        kwargs = {"key_name": audit_key} if audit_key else {}
        self.audit = AuditLog.open(data.audit_dir / "config.jsonl", "config", **kwargs)

    # ------------------------------------------------------------ utilidades
    def _save(self, event: str, **info) -> None:
        pc.save(self.data.config_dir, self.cfg)
        self.audit.write(event, **info)

    def _get(self, pid: str) -> dict:
        if pid not in self.cfg.data["providers"]:
            raise CliError(f"No existe el proveedor '{pid}'. Use: provider list")
        return self.cfg.provider(pid)

    def client(self, pid: str) -> PinnedClient:
        p = self._get(pid)
        key = None
        if p["requires_key"]:
            raw = secrets_store.get(pc.key_name(pid))
            if raw is None:
                raise CliError(f"'{pid}' no tiene API key guardada. Use: provider set-key {pid}")
            key = raw.decode("utf-8")
        lim = self.cfg.limits
        return PinnedClient(p["base_url"], api_key=key, timeout=lim["timeout_seconds"],
                            max_response_bytes=lim["max_response_kib"] * 1024,
                            **dialects.client_options(p["dialect"]))

    # ------------------------------------------------------------ comandos
    def add(self, pid: str, preset: str | None, base_url: str | None, name: str | None,
            token_param: str | None, json_mode: bool | None, no_key: bool,
            read_key=getpass.getpass, from_clipboard: bool = False) -> None:
        if not pc.PROVIDER_ID.fullmatch(pid):
            raise CliError("Identificador no válido: minúsculas, números, '-' o '_' (2-32).")
        if pid in self.cfg.data["providers"]:
            raise CliError(f"'{pid}' ya existe.")
        if preset:
            if preset not in pc.PRESETS:
                raise CliError(f"Plantilla desconocida. Disponibles: {', '.join(pc.PRESETS)}")
            p = dict(pc.PRESETS[preset])
        else:
            if not base_url:
                raise CliError("Indique --preset o --base-url.")
            p = {"name": name or pid, "dialect": "openai_compatible", "base_url": base_url,
                 "token_param": "max_tokens", "json_mode": False, "requires_key": True}
        if base_url:
            p["base_url"] = base_url
        if name:
            p["name"] = name
        if token_param:
            p["token_param"] = token_param
        if json_mode is not None:
            p["json_mode"] = json_mode
        if no_key:
            p["requires_key"] = False
        p["model"] = ""
        try:
            p["base_url"] = pc.validate_base_url(p["base_url"])
            pc.validate_provider(p)
        except v.ValidationError as e:
            raise CliError(f"Configuración no válida ({e.code}).") from None
        if p["requires_key"]:
            key = obtain_key(f"API key de {p['name']}: ", from_clipboard, read_key)
            secrets_store.put(pc.key_name(pid), key.encode("utf-8"))
        self.cfg.data["providers"][pid] = p
        if not self.cfg.active_id:
            self.cfg.data["active"] = pid
        self._save("provider_added", provider=pid, base_url=p["base_url"],
                   key_stored=p["requires_key"])
        print(f"Proveedor '{pid}' añadido ({p['base_url']}).")
        print(f"Siguiente paso: python -I main.py provider select {pid}")

    def set_key(self, pid: str, read_key=getpass.getpass, from_clipboard: bool = False) -> None:
        p = self._get(pid)
        key = obtain_key(f"Nueva API key de {p['name']}: ", from_clipboard, read_key)
        secrets_store.put(pc.key_name(pid), key.encode("utf-8"))
        self.audit.write("provider_key_replaced", provider=pid)
        print("Clave guardada en Windows Credential Manager.")

    def models(self, pid: str) -> list[str]:
        p = self._get(pid)
        try:
            ids = dialects.list_models(self.client(pid), p["dialect"])
        except ProviderError as e:
            self.audit.write("models_list_failed", provider=pid, code=e.code, status=e.status)
            raise CliError(self._explain(e)) from None
        self.audit.write("models_listed", provider=pid, count=len(ids))
        return ids

    def select(self, pid: str, model: str | None, ask=input) -> None:
        p = self._get(pid)
        if not model:
            ids = self.models(pid)
            if not ids:
                raise CliError("El proveedor no ha devuelto modelos. Indíquelo con --model.")
            for i, mid in enumerate(ids, 1):
                kind = pc.non_chat_kind(mid)
                print(f"{i:4}  {mid}" + (f"   (no es de chat: {kind})" if kind else ""))
            choice = ask("Número del modelo: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(ids):
                raise CliError("Selección no válida.")
            model = ids[int(choice) - 1]
        if not pc.MODEL_ID.fullmatch(model):
            raise CliError("Nombre de modelo no válido.")
        kind = pc.non_chat_kind(model)
        if kind:
            print(f"AVISO: por su nombre, '{model}' parece un modelo de {kind}, no de chat: "
                  "probablemente no sepa redactar correos.")
            if ask("¿Elegirlo de todas formas? Escriba 'si': ").strip().lower() != "si":
                print("Cancelado. No se ha cambiado el modelo.")
                return
        p["model"] = model
        self.cfg.data["active"] = pid
        self._save("provider_selected", provider=pid, model=model)
        print(f"Activo: {p['name']} · modelo {model}")

    def limits(self, rpm, rpd, max_tokens, timeout) -> None:
        lim = dict(self.cfg.limits)
        for key, value in (("requests_per_minute", rpm), ("requests_per_day", rpd),
                           ("max_output_tokens", max_tokens), ("timeout_seconds", timeout)):
            if value is not None:
                lim[key] = value
        old = self.cfg.data["limits"]
        self.cfg.data["limits"] = lim
        try:
            pc.parse(__import__("json").dumps(self.cfg.data).encode())
        except v.ValidationError:
            self.cfg.data["limits"] = old
            raise CliError("Valor fuera de rango (ver: provider show).") from None
        self._save("limits_changed", before=old, after=lim)
        self.show()

    def model_limits(self, timeout, max_tokens, reset: bool,
                     pid: str | None = None, model: str | None = None) -> None:
        """Tiempo de espera y tokens para un modelo concreto (por defecto, el
        activo). Prevalecen sobre los límites globales."""
        if pid is None:
            active = self.cfg.active()
            if not active:
                raise CliError("No hay proveedor activo. Use: provider select <id>")
            pid = active[0]
        p = self._get(pid)
        model = model or p["model"]
        if not model or not pc.MODEL_ID.fullmatch(model):
            raise CliError("Indique un modelo válido con --model (o elija uno con provider select).")
        old = {m: dict(lim) for m, lim in p.get("model_limits", {}).items()}
        per_model = {m: dict(lim) for m, lim in old.items()}
        if reset:
            per_model.pop(model, None)
        else:
            if timeout is None and max_tokens is None:
                raise CliError("Indique --timeout, --max-tokens o --reset.")
            lim = per_model.setdefault(model, {})
            if timeout is not None:
                lim["timeout_seconds"] = timeout
            if max_tokens is not None:
                lim["max_output_tokens"] = max_tokens
        if per_model:
            p["model_limits"] = per_model
        else:
            p.pop("model_limits", None)
        try:
            pc.parse(json.dumps(self.cfg.data).encode())
        except v.ValidationError:
            if old:
                p["model_limits"] = old
            else:
                p.pop("model_limits", None)
            raise CliError(f"Valor fuera de rango: tiempo {pc.TIMEOUT_RANGE[0]}-"
                           f"{pc.TIMEOUT_RANGE[1]} s, tokens {pc.TOKENS_RANGE[0]}-"
                           f"{pc.TOKENS_RANGE[1]}.") from None
        self._save("model_limits_changed", provider=pid, model=model,
                   before=old.get(model, {}), after=per_model.get(model, {}))
        self.show()

    def remove(self, pid: str, ask=input) -> None:
        p = self._get(pid)
        if ask(f"¿Eliminar '{pid}' ({p['name']}) y su API key? Escriba 'si': ").strip().lower() != "si":
            print("Cancelado.")
            return
        secrets_store.delete(pc.key_name(pid))
        del self.cfg.data["providers"][pid]
        if self.cfg.active_id == pid:
            self.cfg.data["active"] = ""
        self._save("provider_removed", provider=pid)
        print(f"'{pid}' eliminado.")

    def show(self) -> None:
        lim = self.cfg.limits
        usage = RateLimiter(self.data.state_dir / "gateway_usage.json",
                            lim["requests_per_minute"], lim["requests_per_day"]).usage()
        active = self.cfg.active()
        print("PROVEEDOR ACTIVO")
        if active:
            pid, p = active
            print(f"  {pid}: {p['name']}  ·  modelo: {p['model'] or '(sin elegir)'}")
        else:
            print("  (ninguno)  ->  python -I main.py provider add ...")
        print("\nLÍMITES (ajustables con: provider limits ...)")
        print(f"  Peticiones por minuto ...... {lim['requests_per_minute']:>8}   --rpm")
        print(f"  Peticiones por día ......... {lim['requests_per_day']:>8}   --rpd"
              f"   (usadas hoy: {usage['today']})")
        print(f"  Tokens máximos por respuesta {lim['max_output_tokens']:>8}   --max-tokens")
        print(f"  Tiempo máximo de espera (s)  {lim['timeout_seconds']:>8}   --timeout")
        if active and active[1]["model"]:
            p = active[1]
            own = p.get("model_limits", {}).get(p["model"], {})
            eff = pc.effective_limits(lim, p)
            print(f"\nMODELO ACTIVO {p['model']}  (ajustable con: provider model-limits ...)")
            for key, label, flag in (
                    ("max_output_tokens", "Tokens máximos por respuesta", "--max-tokens"),
                    ("timeout_seconds", "Tiempo máximo de espera (s) ", "--timeout")):
                origin = "propio del modelo" if key in own else "global"
                print(f"  {label} {eff[key]:>8}   {flag}   ({origin})")
            print(f"  Espera máxima de una tarea   {pc.task_wait_seconds(eff):>8} s   "
                  f"({pc.MAX_LLM_CALLS_PER_TASK} llamadas como máximo)")
        print("\nPROVEEDORES")
        if not self.cfg.data["providers"]:
            print("  (ninguno)")
        for pid, p in sorted(self.cfg.data["providers"].items()):
            key = "no necesita" if not p["requires_key"] else (
                "guardada" if secrets_store.get(pc.key_name(pid)) else "FALTA")
            mark = "*" if pid == self.cfg.active_id else " "
            print(f" {mark} {pid:<12} {p['name']}")
            print(f"     dirección: {p['base_url']}   clave: {key}   modelo: {p['model'] or '-'}")
            for m, ml in sorted(p.get("model_limits", {}).items()):
                parts = []
                if "timeout_seconds" in ml:
                    parts.append(f"{ml['timeout_seconds']} s")
                if "max_output_tokens" in ml:
                    parts.append(f"{ml['max_output_tokens']} tokens")
                print(f"     límites de {m}: {', '.join(parts)}")

    @staticmethod
    def _explain(e: ProviderError) -> str:
        return {
            "unauthorized": "El proveedor rechaza la clave (401). Revísela con provider set-key.",
            "forbidden": "Acceso denegado por el proveedor (403).",
            "not_found": "Este proveedor no ofrece listado de modelos (404). Use --model.",
            "models_not_supported": "La respuesta no es un listado de modelos. Use --model.",
            "rate_limited": "El proveedor limita las peticiones (429). Espere un momento.",
            "redirect_refused": "El proveedor intentó redirigir a otra dirección: bloqueado.",
            "tls_error": "Certificado TLS no válido: conexión rechazada.",
            "timeout": "El proveedor no respondió a tiempo.",
            "connection_failed": "No se pudo conectar con el proveedor.",
            "response_too_large": "Respuesta demasiado grande: cortada.",
        }.get(e.code, f"Error del proveedor ({e.code}).")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="main.py provider",
                                 description="Gestión de proveedores de IA")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help="proveedor activo, límites y proveedores")
    sub.add_parser("list", help="igual que show")
    sub.add_parser("presets", help="plantillas disponibles")
    a = sub.add_parser("add", help="añadir proveedor")
    a.add_argument("id")
    a.add_argument("--preset", choices=sorted(pc.PRESETS))
    a.add_argument("--base-url")
    a.add_argument("--name")
    a.add_argument("--token-param", choices=pc.TOKEN_PARAMS)
    a.add_argument("--json-mode", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--no-key", action="store_true")
    a.add_argument("--from-clipboard", action="store_true",
                   help="leer la clave del portapapeles (y vaciarlo)")
    k = sub.add_parser("set-key", help="sustituir la API key")
    k.add_argument("id")
    k.add_argument("--from-clipboard", action="store_true",
                   help="leer la clave del portapapeles (y vaciarlo)")
    m = sub.add_parser("models", help="listar modelos disponibles para la clave")
    m.add_argument("id")
    s = sub.add_parser("select", help="elegir proveedor y modelo activos")
    s.add_argument("id")
    s.add_argument("--model")
    lim = sub.add_parser("limits", help="ajustar límites")
    lim.add_argument("--rpm", type=int)
    lim.add_argument("--rpd", type=int)
    lim.add_argument("--max-tokens", type=int)
    lim.add_argument("--timeout", type=int)
    ml = sub.add_parser("model-limits",
                        help="tiempo de espera y tokens de un modelo (por defecto, el activo)")
    ml.add_argument("--timeout", type=int, help="segundos de espera por respuesta")
    ml.add_argument("--max-tokens", type=int, help="tokens máximos por respuesta")
    ml.add_argument("--reset", action="store_true", help="volver a los límites globales")
    ml.add_argument("--provider", dest="pid")
    ml.add_argument("--model")
    r = sub.add_parser("remove", help="eliminar proveedor y su clave")
    r.add_argument("id")
    return ap


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    data = paths.production_data()
    if winsec.appdata_redirection(data.root):
        print("ERROR: AppData redirigida (terminal de una app empaquetada). "
              "Use una terminal normal de Windows.")
        return 2
    try:
        cli = ProviderCli(data)
        if args.cmd in ("show", "list"):
            cli.show()
        elif args.cmd == "presets":
            for name, p in pc.PRESETS.items():
                print(f"  {name:<8} {p['name']:<45} {p['base_url']}")
        elif args.cmd == "add":
            cli.add(args.id, args.preset, args.base_url, args.name, args.token_param,
                    args.json_mode, args.no_key, from_clipboard=args.from_clipboard)
        elif args.cmd == "set-key":
            cli.set_key(args.id, from_clipboard=args.from_clipboard)
        elif args.cmd == "models":
            ids = cli.models(args.id)
            print(f"{len(ids)} modelos disponibles:")
            for mid in ids:
                print(f"  {mid}")
        elif args.cmd == "select":
            cli.select(args.id, args.model)
        elif args.cmd == "limits":
            cli.limits(args.rpm, args.rpd, args.max_tokens, args.timeout)
        elif args.cmd == "model-limits":
            cli.model_limits(args.timeout, args.max_tokens, args.reset, args.pid, args.model)
        elif args.cmd == "remove":
            cli.remove(args.id)
    except CliError as e:
        print(f"ERROR: {e}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
