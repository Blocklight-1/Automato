# Automato

Plataforma de automatización con IA cuya prioridad es la seguridad. La IA solo **propone**: un Security Bridge valida cada propuesta, el usuario la aprueba expresamente y un conector aislado la ejecuta.

**Estado: Fase 4 terminada (conector de Gmail).** Siguiente: Fase 5 (auditoría y pentesting).
- Terminado: la interfaz gráfica, los proveedores de IA, el correo manual, la cuenta de Gmail (borradores y envío) y los modos de envío.
- Terminado también: los adjuntos (vía "Borrador en Gmail").

## Requisitos

- Windows 11 (Windows 10 no se ha probado).
- Python 3.14 para el Supervisor, el Bridge y el Conector.
- Python embebido oficial para el AI Worker; se instala con el script de instalación.
- PySide6-Essentials para la interfaz; se instala con su script, verificando hashes y firmas.

## Instalación

```powershell
cd C:\dev\Automato
python -I tools\setup_runtime.py
python -I tools\setup_gui.py
python -I tools\make_shortcut.py
```

- `setup_runtime.py` descarga `python-3.14.5-embed-amd64.zip` de python.org, verifica la firma Authenticode de los ejecutables y lo instala en `%LOCALAPPDATA%\Automato\runtime`.
- `setup_gui.py` instala la interfaz en `%LOCALAPPDATA%\Automato\gui-libs`.
- `make_shortcut.py` crea el acceso directo en el escritorio.

## Uso

Lo normal es abrir Automato desde el acceso directo del escritorio, o con `pythonw -I main.py`. Todo se hace desde la ventana. Los comandos de la terminal son opcionales:

```powershell
python -I main.py help
```

Muestra la lista de comandos: comprobación del sistema, auditoría, proveedores, tareas y Gmail.

```powershell
python -I run_tests.py
```

Ejecuta las pruebas (473 en el paso 5).

## ⚠️ Modos de envío

Si conectas una cuenta de Gmail, en **Ajustes → Qué pasa al aprobar** puedes elegir entre cuatro modos:

1. **Borrador con aprobación** (por defecto): el correo queda en Borradores y lo envías tú desde Gmail.
2. **Aprobar = enviar:** al aprobarlo en Automato, se envía.
3. **Correos manuales sin aprobación:** lo que escribes tú se envía solo; lo que redacta la IA sigue necesitando tu aprobación.
4. **Todo sin aprobación:** también se envían solos los correos que redacta la IA, **sin que nadie los revise**.

**El modo 4 quita la principal protección de Automato.** Un texto manipulado, un error del modelo o una petición mal escrita pueden acabar en un correo enviado desde tu cuenta. Para activarlo hay que marcar una casilla expresa, y quedan estas salvaguardas:
- un margen para deshacer (30 s por defecto);
- límites por hora y por día (10 y 50 por defecto), con un tope fijo de 400 al día que nunca se supera (Gmail bloquea a partir de 500);
- pausa inmediata;
- un correo con avisos de los filtros nunca sale solo.

Aun así, úsalo solo si entiendes el riesgo.

## Documentación

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): procesos, flujo, protocolo y decisiones.
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md): activos, atacantes y defensas.
- [docs/ISOLATION_LIMITS.md](docs/ISOLATION_LIMITS.md): qué está verificado y qué no.
- [docs/PROVIDERS.md](docs/PROVIDERS.md): proveedores de IA.
- Informes de cierre: [Fase 1](docs/PHASE1_REPORT.md), [Fase 2](docs/PHASE2_REPORT.md), [Fase 3](docs/PHASE3_REPORT.md), [Fase 4](docs/PHASE4_REPORT.md), [Fase 5](docs/PHASE5_REPORT.md).
- [docs/PENTEST_GUIDE.md](docs/PENTEST_GUIDE.md): guía para el pentesting externo, con [docs/ATTACK_SURFACE.md](docs/ATTACK_SURFACE.md) y [docs/PHASE5_FINDINGS.md](docs/PHASE5_FINDINGS.md).
- [docs/PHASE4_PLAN.md](docs/PHASE4_PLAN.md): plan y estado de la Fase 4.

## ⚠️ Sin garantías y bajo tu responsabilidad

Automato se ofrece **"tal cual", sin garantías de ningún tipo**. Su autor **no se hace responsable** de lo que cada persona haga con él: tú eres el único responsable de los correos que envíes, a quién se los envíes y de cumplir las leyes que te apliquen (por ejemplo, el RGPD y la LSSI si envías comunicaciones comerciales). Este aviso se aplica hasta donde lo permita la ley. El texto completo está en las secciones 7 y 8 de la [licencia](LICENSE).

## Autoría y licencia

- **Creador original:** Blocklight ([GitHub: Blocklight-1](https://github.com/Blocklight-1)).
- **Repositorio original:** [ENLACE AL REPOSITORIO]
- **Licencia:** [Apache License 2.0](LICENSE). Puedes usarlo, modificarlo y distribuirlo. Si redistribuyes Automato, con o sin cambios, debes conservar el archivo [NOTICE](NOTICE), con la atribución al creador original, y marcar los archivos que hayas modificado.

## Marcas

Microsoft, Excel, Outlook y Windows son marcas de Microsoft Corporation. Google y Gmail son marcas de Google LLC. NVIDIA es una marca de NVIDIA Corporation. Anthropic es una marca de Anthropic, PBC. Thunderbird es una marca de la Mozilla Foundation. Automato es un proyecto independiente y no está afiliado, patrocinado ni respaldado por ninguna de ellas.
