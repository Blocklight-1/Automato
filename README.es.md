<p align="center">
  <img src="gui/assets/automato.png" alt="Logotipo de Automato" width="128">
</p>

<h1 align="center">Automato</h1>

<p align="center"><a href="README.md">English</a> · <b>Español</b></p>

<p align="center">
  <strong>Correo con IA para Windows en el que la IA solo propone y tú decides.</strong><br>
  Cada propuesta pasa por una frontera de seguridad, espera tu aprobación expresa y
  la ejecuta un conector aislado.
</p>

<p align="center">
  Windows 11 · Python 3.14 · Solo biblioteca estándar + PySide6 · Licencia Apache 2.0
</p>

---

> **Estado:** en desarrollo activo; la Fase 6 (envíos por lotes) está terminada.
> Funciona y tiene 631 pruebas automáticas, pero **no ha pasado una auditoría externa** y
> solo se ha probado en un equipo. Lee [Limitaciones actuales](#limitaciones-actuales)
> antes de usarlo con tu cuenta real.

## Índice
- [Qué hace](#qué-hace)
- [Por qué es distinto](#por-qué-es-distinto)
- [Cómo funciona](#cómo-funciona)
- [Requisitos](#requisitos)
- [Instalación](#instalación)
- [Primeros pasos](#primeros-pasos)
- [Modos de envío](#️-modos-de-envío)
- [Envíos por lotes](#envíos-por-lotes)
- [Limitaciones actuales](#limitaciones-actuales)
- [Pruebas](#pruebas)
- [Documentación](#documentación)
- [Sin garantías](#️-sin-garantías-y-bajo-tu-responsabilidad)
- [Autoría y licencia](#autoría-y-licencia)

## Qué hace
- **Pedir un correo a la IA.** Describes lo que necesitas y para quién. La IA redacta un borrador en el idioma de tu petición y tú lo revisas antes de que pase nada.
- **Escribir tú el correo**, sin IA, con una **agenda** sacada de tus tablas. Pasa por las mismas comprobaciones y la misma aprobación.
- **Entregarlo como prefieras:**
  - como borrador en Gmail (por la API de Google);
  - abierto en Gmail web, en Outlook web o en tu programa de correo, para que pulses Enviar tú.
- **Envíos por lotes desde un Excel o un CSV:**
  - con una plantilla `{Nombre}`, `{Empresa}`... o con un correo a medida redactado por la IA para cada fila;
  - cada uno a su hora, con revisión de todos los correos y una sola aprobación firmada.
- **Cualquier proveedor de IA** compatible (NVIDIA NIM, Anthropic, OpenAI y otros), con el modelo y los límites que elijas.
- **Adjuntos** comprobados por su contenido, **tus datos** (`[TU NOMBRE]`, `[EMPRESA]`) rellenados solos si quieres, y **modos de envío** con margen para deshacer, límites y pausa.

## Por qué es distinto
La mayoría de las herramientas de correo con IA le dan a la IA las llaves de tu cuenta. Automato hace lo contrario:

- **La IA no puede hacer nada sola.** Se ejecuta en un **AppContainer de Windows sin capacidades**: sin red, sin archivos, sin el Administrador de credenciales y sin poder crear procesos. Solo puede devolver texto.
- **La IA no elige el destinatario.** La dirección tiene que haberla escrito el usuario en la petición, y en los lotes la fija la tabla. La IA no ve las direcciones de los lotes.
- **Lo que apruebas es exactamente lo que sale.** El Supervisor firma la aprobación sobre el hash del contenido, con una clave que solo existe en memoria, y el conector lo vuelve a comprobar todo antes de actuar.
- **Los archivos que subes son datos hostiles.** Los CSV y XLSX se leen en otro proceso aislado, con límites, y su XML se lee sin DTD ni entidades.
- **Todo queda registrado sin contenido.** Cadenas de auditoría con HMAC que detectan manipulaciones y guardan solo hashes y tamaños, nunca textos ni direcciones.
- **Sin dependencias de terceros** salvo PySide6 para la interfaz, que se instala verificando sus hashes y se comprueba en cada arranque.

## Cómo funciona
```
Supervisor (ventana · firma las aprobaciones · Job de Windows que cierra todo al salir)
 └─ Security Bridge — la frontera: esquemas cerrados, filtros y reglas
     ├─ AI Worker    — AppContainer SIN capacidades (ni red, ni archivos, ni secretos)
     ├─ AI Gateway   — red SOLO hacia tu proveedor de IA; guarda tu clave; límites
     └─ Conector     — red SOLO hacia Google; revalida cada orden antes de actuar
 └─ Lector de tablas — AppContainer sin capacidades; lee tus CSV y XLSX y nada más
```
Los procesos se hablan por pipes anónimos con mensajes JSON estrictos y numerados. El detalle está en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) y en [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Requisitos
- **Windows 11.** Probado en Windows 11 Home; Windows 10 no se ha probado.
- **Python 3.14** de [python.org](https://www.python.org/), para el Supervisor, el Bridge y el conector.
- **Opcional:**
  - una **clave de un proveedor de IA**, solo si quieres que la IA redacte;
  - una **cuenta de Gmail** y **un proyecto propio en Google Cloud**, solo para crear borradores o enviar por la API.
- **No hace falta nada más:** las piezas son opcionales y Automato funciona sin IA y sin Gmail.

## Instalación
```powershell
git clone [ENLACE AL REPOSITORIO] Automato
cd Automato
python -I tools\setup_runtime.py
python -I tools\setup_gui.py
python -I tools\make_shortcut.py
```
| Script | Qué hace |
|---|---|
| `setup_runtime.py` | Descarga el Python embebido oficial de python.org, verifica la firma Authenticode de sus ejecutables y lo instala en `%LOCALAPPDATA%\Automato\runtime`. Lo usan los procesos aislados. |
| `setup_gui.py` | Instala PySide6-Essentials en `%LOCALAPPDATA%\Automato\gui-libs`, comprobando hashes y firmas. |
| `make_shortcut.py` | Crea el acceso directo en el escritorio. |

> **Ojo:** ejecuta Automato desde una terminal normal de Windows (PowerShell o Terminal), no desde la terminal integrada de otra aplicación empaquetada. Si Windows redirige su carpeta AppData, Automato lo detecta y se niega a arrancar.

## Primeros pasos
1. Abre Automato desde el acceso directo (o con `pythonw -I main.py`). La primera vez verás el aviso de responsabilidad.
2. **IA (opcional):** en *Proveedores de IA*, elige la compañía, guarda tu clave y escoge un modelo de la lista real de tu clave.
3. **Gmail (opcional):** en *Ajustes → Cuenta de Gmail*, conecta tu cuenta con el identificador y el secreto de **tu propio** proyecto de Google Cloud. La guía paso a paso está en la propia pantalla.
4. Escribe una petición en *Pedir a la IA*, revisa el borrador y apruébalo.

La interfaz está en español e inglés. Se elige en *Ajustes → Idioma* (*Automático* sigue el idioma de Windows) y se aplica al reiniciar Automato.

Los comandos de la terminal son opcionales (`python -I main.py help`).

## ⚠️ Modos de envío
Con una cuenta de Gmail conectada, en **Ajustes → Qué pasa al aprobar** eliges entre cuatro modos:

1. **Borrador con aprobación** (por defecto): el correo queda en Borradores y lo envías tú desde Gmail.
2. **Aprobar = enviar:** al aprobarlo en Automato, se envía.
3. **Correos manuales sin aprobación:** lo que escribes tú se envía solo; lo que redacta la IA sigue necesitando tu aprobación.
4. **Todo sin aprobación:** también se envían solos los correos de la IA, **sin que nadie los revise**.

**El modo 4 quita la principal protección de Automato.** Un texto manipulado, un error del modelo o una petición mal escrita pueden acabar en un correo enviado desde tu cuenta. Para activarlo hay que marcar una casilla expresa, y quedan estas salvaguardas:
- un margen para deshacer (30 s por defecto);
- límites por hora y por día (10 y 50 por defecto);
- un **tope fijo de 400 envíos al día** que nunca se supera (Gmail bloquea a partir de 500);
- pausa inmediata;
- un correo con avisos de los filtros nunca sale solo.

## Envíos por lotes
1. **Importa** un Excel (`.xlsx`) o un CSV en *Envíos por lotes*, o descarga una plantilla y rellénala. Automato te dice qué fila falla y por qué.
2. **Prepara** el envío con una plantilla o pidiendo a la IA un correo para cada fila. La IA solo ve la petición y las columnas que tú elijas.
3. **Revisa** todos los correos. Las filas con avisos se aprueban una a una, y puedes editar cualquiera.
4. **Aprueba.** Automato firma la lista: el conector solo envía lo que coincide byte a byte, a su hora y una sola vez.
5. **Sigue** el avance en *Envíos en curso*: pausar, reanudar o cancelar.

Las tablas y los lotes se guardan **cifrados** y se borran de verdad (borrado criptográfico). Todos los comportamientos se ajustan en *Ajustes → Envíos por lotes*.

> **Ley:** si envías comunicaciones comerciales, la LSSI y el RGPD (o la ley de tu país) pueden exigir el consentimiento de los destinatarios. Tú eres el responsable de cumplirla.

## Limitaciones actuales
Lo que **todavía no** hace o no se ha comprobado, sin adornos:

**Plataforma e instalación**
- Solo **Windows**, y solo se ha probado en un equipo con Windows 11 Home.
- No hay instalador: se instala con scripts de Python desde la terminal.
- La interfaz solo está en **español e inglés**.

**Seguridad**
- **No ha pasado una auditoría externa (pentest).** Cada fase cierra con una revisión de seguridad propia, fuzzing y pruebas de ataque.
- Las limitaciones conocidas del aislamiento están documentadas en [docs/PHASE5_FINDINGS.md](docs/PHASE5_FINDINGS.md) (I1 a I5) y en [docs/ISOLATION_LIMITS.md](docs/ISOLATION_LIMITS.md). Por ejemplo: un programa que se ejecute con tu mismo usuario de Windows puede leer el Administrador de credenciales.
- Con el modo "todo sin aprobación", un Bridge comprometido podría hacer salir correos (I1).

**Correo y Gmail**
- La API solo funciona con **Gmail**. Cada usuario necesita **su propio proyecto de Google Cloud**, porque Automato no trae credenciales de Google.
- Con el permiso `gmail.compose`, Automato **no lee tu bandeja**: no detecta los rebotes que llegan como correo, solo los errores de la API.
- No se sabe si el límite diario de Gmail (500) se aplica igual por la API: Automato lo trata como si sí.
- Abrir el correo en Gmail web u Outlook web lo deja en el historial del navegador. Es una decisión de diseño.

**IA**
- Probado a fondo con **NVIDIA NIM**. Anthropic no se ha probado con una clave real, y algunos modelos fallan o devuelven respuestas vacías (ver [docs/PHASE2_REPORT.md](docs/PHASE2_REPORT.md)).
- La IA no puede escribir enlaces. Si un correo necesita uno, escríbelo tú.

**Envíos por lotes**
- Solo avanzan **con Automato abierto**. Al cerrarlo, lo pendiente queda en pausa.
- La IA redacta como máximo 200 filas por lote (ajustable). Con muchas filas, la revisión depende de tu atención.
- No se admite el `.xls` antiguo (hay que guardarlo como `.xlsx`). Las fechas de los libros de Excel "desde 1904" (Mac antiguo) no se interpretan bien: esas filas quedan en error.
- Las pantallas de lotes son recientes y aún no se han usado con envíos reales.

## Pruebas
```powershell
python -I run_tests.py
python -I run_tests.py -k test_tables
python -I tools\fuzz.py 60
```
- `run_tests.py` ejecuta las **631 pruebas**, que incluyen aislamiento real en AppContainer, ataques simulados y la interfaz sin pantalla.
- `-k` filtra por nombre.
- `fuzz.py` hace fuzzing de los lectores (IPC, validación, política, adjuntos, CSV y XLSX).

`tests/test_static_guards.py` vigila que no aparezcan rutas de red, procesos, envíos ni auditoría con contenido sin revisar.

## Documentación
Los documentos técnicos de `docs/` están **solo en español**.

| Documento | Contenido |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Procesos, flujo, protocolo y decisiones |
| [THREAT_MODEL.md](docs/THREAT_MODEL.md) | Activos, atacantes y defensas |
| [ATTACK_SURFACE.md](docs/ATTACK_SURFACE.md) | Mapa de la superficie de ataque, incluida la de los lotes |
| [ISOLATION_LIMITS.md](docs/ISOLATION_LIMITS.md) | Qué está verificado del aislamiento y qué no |
| [PENTEST_GUIDE.md](docs/PENTEST_GUIDE.md) | Guía para quien quiera auditarlo |
| [PROVIDERS.md](docs/PROVIDERS.md) | Proveedores de IA |
| Informes de cierre | [Fase 1](docs/PHASE1_REPORT.md) · [Fase 2](docs/PHASE2_REPORT.md) · [Fase 3](docs/PHASE3_REPORT.md) · [Fase 4](docs/PHASE4_REPORT.md) · [Fase 5](docs/PHASE5_REPORT.md) · [Fase 6](docs/PHASE6_REPORT.md) |

## ⚠️ Sin garantías y bajo tu responsabilidad
Automato se ofrece **"tal cual", sin garantías de ningún tipo**. Su autor **no se hace responsable** de lo que cada persona haga con él: tú eres el único responsable de los correos que envíes, de a quién se los envíes y de cumplir las leyes que te apliquen (por ejemplo, el RGPD y la LSSI si envías comunicaciones comerciales). Este aviso se aplica hasta donde lo permita la ley. El texto completo está en las secciones 7 y 8 de la [licencia](LICENSE).

## Autoría y licencia
- **Creador original:** Blocklight ([GitHub: Blocklight-1](https://github.com/Blocklight-1)).
- **Repositorio original:** [ENLACE AL REPOSITORIO]
- **Licencia:** [Apache License 2.0](LICENSE). Puedes usarlo, modificarlo y distribuirlo. Si redistribuyes Automato, con o sin cambios, debes conservar el archivo [NOTICE](NOTICE), con la atribución al creador original, y marcar los archivos que hayas modificado.

## Marcas
Microsoft, Excel, Outlook y Windows son marcas de Microsoft Corporation. Google y Gmail son marcas de Google LLC. NVIDIA es una marca de NVIDIA Corporation. Anthropic es una marca de Anthropic, PBC. Thunderbird es una marca de la Mozilla Foundation. Automato es un proyecto independiente y no está afiliado, patrocinado ni respaldado por ninguna de ellas.
