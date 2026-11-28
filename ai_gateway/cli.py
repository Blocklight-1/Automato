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
from core.i18n import N_, t


PROVIDER_ERRORS = {
    "unauthorized": N_("El proveedor rechaza la clave (401). Revísela con provider set-key."),
    "forbidden": N_("Acceso denegado por el proveedor (403)."),
    "not_found": N_("Este proveedor no ofrece listado de modelos (404). Use --model."),
    "models_not_supported": N_("La respuesta no es un listado de modelos. Use --model."),
    "rate_limited": N_("El proveedor limita las peticiones (429). Espere un momento."),
    "redirect_refused": N_("El proveedor intentó redirigir a otra dirección: bloqueado."),
    "tls_error": N_("Certificado TLS no válido: conexión rechazada."),
    "timeout": N_("El proveedor no respondió a tiempo."),
    "connection_failed": N_("No se pudo conectar con el proveedor."),
    "response_too_large": N_("Respuesta demasiado grande: cortada."),
}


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
        print(t("Clave leída del portapapeles (el portapapeles se ha vaciado)."))
    else:
        print(t("(Al escribir o pegar no se verá nada; es normal. Pegue con clic derecho "
                "y pulse Enter.)"))
        key = read_key(prompt).strip()
    if any(not c.isprintable() for c in key):
        raise CliError(t("Se recibió un carácter de control: probablemente Ctrl+V no pegó la "
                         "clave. Copie la clave y repita el comando añadiendo --from-clipboard."))
    if not key:
        raise CliError(t("No se recibió ninguna clave."))
    if not 8 <= len(key) <= 2000:
        raise CliError(t("La clave recibida tiene {n} caracteres: longitud no válida.", n=len(key)))
    bad = [(i, c) for i, c in enumerate(key, 1) if not c.isascii() or c.isspace()]
    if bad:
        # Se describe SOLO el carácter extraño (espacio, guion tipográfico...),
        # nunca la clave: esos caracteres no forman parte de una clave real.
        import unicodedata
        detail = ", ".join(t("posición {i}: U+{code} {name}", i=i, code=f"{ord(c):04X}",
                             name=unicodedata.name(c, t("sin nombre")))
                           for i, c in bad[:3])
        raise CliError(t("La clave contiene caracteres que no pueden ser parte de una API key "
                         "({detail}). Suele ocurrir al copiar desde una web: copie de nuevo "
                         "solo la clave, o péguela con clic derecho sin --from-clipboard.",
                         detail=detail))
    print(t("Clave recibida: {n} caracteres.", n=len(key)))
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
            raise CliError(t("No existe el proveedor '{pid}'. Use: provider list", pid=pid))
        return self.cfg.provider(pid)

    def client(self, pid: str) -> PinnedClient:
        p = self._get(pid)
        key = None
        if p["requires_key"]:
            raw = secrets_store.get(pc.key_name(pid))
            if raw is None:
                raise CliError(t("'{pid}' no tiene API key guardada. Use: provider set-key {pid}",
                                 pid=pid))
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
            raise CliError(t("Identificador no válido: minúsculas, números, '-' o '_' (2-32)."))
        if pid in self.cfg.data["providers"]:
            raise CliError(t("'{pid}' ya existe.", pid=pid))
        if preset:
            if preset not in pc.PRESETS:
                raise CliError(t("Plantilla desconocida. Disponibles: {names}",
                                 names=", ".join(pc.PRESETS)))
            p = dict(pc.PRESETS[preset])
        else:
            if not base_url:
                raise CliError(t("Indique --preset o --base-url."))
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
            raise CliError(t("Configuración no válida ({code}).", code=e.code)) from None
        if p["requires_key"]:
            key = obtain_key(t("API key de {name}: ", name=p["name"]), from_clipboard, read_key)
            secrets_store.put(pc.key_name(pid), key.encode("utf-8"))
        self.cfg.data["providers"][pid] = p
        if not self.cfg.active_id:
            self.cfg.data["active"] = pid
        self._save("provider_added", provider=pid, base_url=p["base_url"],
                   key_stored=p["requires_key"])
        print(t("Proveedor '{pid}' añadido ({url}).", pid=pid, url=p["base_url"]))
        print(t("Siguiente paso: python -I main.py provider select {pid}", pid=pid))

    def set_key(self, pid: str, read_key=getpass.getpass, from_clipboard: bool = False) -> None:
        p = self._get(pid)
        key = obtain_key(t("Nueva API key de {name}: ", name=p["name"]), from_clipboard, read_key)
        secrets_store.put(pc.key_name(pid), key.encode("utf-8"))
        self.audit.write("provider_key_replaced", provider=pid)
        print(t("Clave guardada en Windows Credential Manager."))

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
                raise CliError(t("El proveedor no ha devuelto modelos. Indíquelo con --model."))
            for i, mid in enumerate(ids, 1):
                kind = pc.non_chat_kind(mid)
                print(f"{i:4}  {mid}" + (t("   (no es de chat: {kind})", kind=t(kind)) if kind else ""))
            choice = ask(t("Número del modelo: ")).strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(ids):
                raise CliError(t("Selección no válida."))
            model = ids[int(choice) - 1]
        if not pc.MODEL_ID.fullmatch(model):
            raise CliError(t("Nombre de modelo no válido."))
        kind = pc.non_chat_kind(model)
        if kind:
            print(t("AVISO: por su nombre, '{model}' parece un modelo de {kind}, no de chat: "
                    "probablemente no sepa redactar correos.", model=model, kind=t(kind)))
            if ask(t("¿Elegirlo de todas formas? Escriba 'si': ")).strip().lower() \
                    not in ("si", "yes"):
                print(t("Cancelado. No se ha cambiado el modelo."))
                return
        p["model"] = model
        self.cfg.data["active"] = pid
        self._save("provider_selected", provider=pid, model=model)
        print(t("Activo: {name} · modelo {model}", name=p["name"], model=model))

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
            raise CliError(t("Valor fuera de rango (ver: provider show).")) from None
        self._save("limits_changed", before=old, after=lim)
        self.show()

    def model_limits(self, timeout, max_tokens, reset: bool,
                     pid: str | None = None, model: str | None = None) -> None:
        """Tiempo de espera y tokens para un modelo concreto (por defecto, el
        activo). Prevalecen sobre los límites globales."""
        if pid is None:
            active = self.cfg.active()
            if not active:
                raise CliError(t("No hay proveedor activo. Use: provider select <id>"))
            pid = active[0]
        p = self._get(pid)
        model = model or p["model"]
        if not model or not pc.MODEL_ID.fullmatch(model):
            raise CliError(t("Indique un modelo válido con --model (o elija uno con provider select)."))
        old = {m: dict(lim) for m, lim in p.get("model_limits", {}).items()}
        per_model = {m: dict(lim) for m, lim in old.items()}
        if reset:
            per_model.pop(model, None)
        else:
            if timeout is None and max_tokens is None:
                raise CliError(t("Indique --timeout, --max-tokens o --reset."))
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
            raise CliError(t("Valor fuera de rango: tiempo {t0}-{t1} s, tokens {k0}-{k1}.",
                             t0=pc.TIMEOUT_RANGE[0], t1=pc.TIMEOUT_RANGE[1],
                             k0=pc.TOKENS_RANGE[0], k1=pc.TOKENS_RANGE[1])) from None
        self._save("model_limits_changed", provider=pid, model=model,
                   before=old.get(model, {}), after=per_model.get(model, {}))
        self.show()

    def remove(self, pid: str, ask=input) -> None:
        p = self._get(pid)
        if ask(t("¿Eliminar '{pid}' ({name}) y su API key? Escriba 'si': ",
                 pid=pid, name=p["name"])).strip().lower() not in ("si", "yes"):
            print(t("Cancelado."))
            return
        secrets_store.delete(pc.key_name(pid))
        del self.cfg.data["providers"][pid]
        if self.cfg.active_id == pid:
            self.cfg.data["active"] = ""
        self._save("provider_removed", provider=pid)
        print(t("'{pid}' eliminado.", pid=pid))

    def show(self) -> None:
        lim = self.cfg.limits
        usage = RateLimiter(self.data.state_dir / "gateway_usage.json",
                            lim["requests_per_minute"], lim["requests_per_day"]).usage()
        active = self.cfg.active()
        print(t("PROVEEDOR ACTIVO"))
        if active:
            pid, p = active
            print(t("  {pid}: {name}  ·  modelo: {model}", pid=pid, name=p["name"],
                    model=p["model"] or t("(sin elegir)")))
        else:
            print(t("  (ninguno)  ->  python -I main.py provider add ..."))
        print("\n" + t("LÍMITES (ajustables con: provider limits ...)"))
        print(t("  Peticiones por minuto ......") + f" {lim['requests_per_minute']:>8}   --rpm")
        print(t("  Peticiones por día .........") + f" {lim['requests_per_day']:>8}   --rpd"
              + t("   (usadas hoy: {n})", n=usage["today"]))
        print(t("  Tokens máximos por respuesta") + f" {lim['max_output_tokens']:>8}   --max-tokens")
        print(t("  Tiempo máximo de espera (s) ") + f" {lim['timeout_seconds']:>8}   --timeout")
        if active and active[1]["model"]:
            p = active[1]
            own = p.get("model_limits", {}).get(p["model"], {})
            eff = pc.effective_limits(lim, p)
            print("\n" + t("MODELO ACTIVO {model}  (ajustable con: provider model-limits ...)",
                            model=p["model"]))
            for key, label, flag in (
                    ("max_output_tokens", t("Tokens máximos por respuesta"), "--max-tokens"),
                    ("timeout_seconds", t("Tiempo máximo de espera (s) "), "--timeout")):
                origin = t("propio del modelo") if key in own else t("global")
                print(f"  {label} {eff[key]:>8}   {flag}   ({origin})")
            print(t("  Espera máxima de una tarea  ") + f" {pc.task_wait_seconds(eff):>8} s   "
                  + t("({n} llamadas como máximo)", n=pc.MAX_LLM_CALLS_PER_TASK))
        print("\n" + t("PROVEEDORES"))
        if not self.cfg.data["providers"]:
            print(t("  (ninguno)"))
        for pid, p in sorted(self.cfg.data["providers"].items()):
            key = t("no necesita") if not p["requires_key"] else (
                t("guardada") if secrets_store.get(pc.key_name(pid)) else t("FALTA"))
            mark = "*" if pid == self.cfg.active_id else " "
            print(f" {mark} {pid:<12} {p['name']}")
            print(t("     dirección: {url}   clave: {key}   modelo: {model}",
                    url=p["base_url"], key=key, model=p["model"] or "-"))
            for m, ml in sorted(p.get("model_limits", {}).items()):
                parts = []
                if "timeout_seconds" in ml:
                    parts.append(f"{ml['timeout_seconds']} s")
                if "max_output_tokens" in ml:
                    parts.append(t("{n} tokens", n=ml["max_output_tokens"]))
                print(t("     límites de {m}: {parts}", m=m, parts=", ".join(parts)))

    @staticmethod
    def _explain(e: ProviderError) -> str:
        text = PROVIDER_ERRORS.get(e.code)
        return t(text) if text else t("Error del proveedor ({code}).", code=e.code)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="main.py provider",
                                 description=t("Gestión de proveedores de IA"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help=t("proveedor activo, límites y proveedores"))
    sub.add_parser("list", help=t("igual que show"))
    sub.add_parser("presets", help=t("plantillas disponibles"))
    a = sub.add_parser("add", help=t("añadir proveedor"))
    a.add_argument("id")
    a.add_argument("--preset", choices=sorted(pc.PRESETS))
    a.add_argument("--base-url")
    a.add_argument("--name")
    a.add_argument("--token-param", choices=pc.TOKEN_PARAMS)
    a.add_argument("--json-mode", action=argparse.BooleanOptionalAction, default=None)
    a.add_argument("--no-key", action="store_true")
    a.add_argument("--from-clipboard", action="store_true",
                   help=t("leer la clave del portapapeles (y vaciarlo)"))
    k = sub.add_parser("set-key", help=t("sustituir la API key"))
    k.add_argument("id")
    k.add_argument("--from-clipboard", action="store_true",
                   help=t("leer la clave del portapapeles (y vaciarlo)"))
    m = sub.add_parser("models", help=t("listar modelos disponibles para la clave"))
    m.add_argument("id")
    s = sub.add_parser("select", help=t("elegir proveedor y modelo activos"))
    s.add_argument("id")
    s.add_argument("--model")
    lim = sub.add_parser("limits", help=t("ajustar límites"))
    lim.add_argument("--rpm", type=int)
    lim.add_argument("--rpd", type=int)
    lim.add_argument("--max-tokens", type=int)
    lim.add_argument("--timeout", type=int)
    ml = sub.add_parser("model-limits",
                        help=t("tiempo de espera y tokens de un modelo (por defecto, el activo)"))
    ml.add_argument("--timeout", type=int, help=t("segundos de espera por respuesta"))
    ml.add_argument("--max-tokens", type=int, help=t("tokens máximos por respuesta"))
    ml.add_argument("--reset", action="store_true", help=t("volver a los límites globales"))
    ml.add_argument("--provider", dest="pid")
    ml.add_argument("--model")
    r = sub.add_parser("remove", help=t("eliminar proveedor y su clave"))
    r.add_argument("id")
    return ap


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    data = paths.production_data()
    if winsec.appdata_redirection(data.root):
        print(t("ERROR: AppData redirigida (terminal de una app empaquetada). "
                "Use una terminal normal de Windows."))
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
            print(t("{n} modelos disponibles:", n=len(ids)))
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
        print(t("ERROR: {e}", e=e))
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\n" + t("Cancelado."))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
