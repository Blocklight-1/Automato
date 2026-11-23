# Automato

Plataforma de automatización con IA cuya prioridad es la seguridad. La IA solo **propone**: un Security Bridge valida cada propuesta, el usuario la aprueba expresamente y un conector aislado la ejecuta.

**Estado: Fase 1 (cimientos y seguridad).** Todavía no hay proveedores de IA, ni Gmail, ni interfaz gráfica.

## Requisitos

- Windows 11 (Windows 10 no se ha probado).
- Python 3.14 para el Supervisor, el Bridge y el Conector.
- Python embebido oficial para el AI Worker; se instala con el script de instalación.
- Ninguna dependencia externa en la Fase 1.

## Instalación

```powershell
cd C:\dev\Automato
python -I tools\setup_runtime.py
```

El script descarga `python-3.14.5-embed-amd64.zip` de python.org, verifica la firma Authenticode de los 32 ejecutables y lo instala en `%LOCALAPPDATA%\Automato\runtime`.

## Uso (Fase 1)

```powershell
python -I main.py --selfcheck
```

Arranca todos los procesos, comprueba que se comunican y los detiene.

```powershell
python -I main.py --verify-audit
```

Verifica las cadenas de auditoría.

```powershell
python -I run_tests.py
```

Ejecuta las 73 pruebas.

## Documentación

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): procesos, flujo, protocolo y decisiones.
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md): activos, atacantes y defensas.
- [docs/ISOLATION_LIMITS.md](docs/ISOLATION_LIMITS.md): qué está verificado y qué no.
- [docs/PHASE1_REPORT.md](docs/PHASE1_REPORT.md): informe de cierre de la Fase 1.
