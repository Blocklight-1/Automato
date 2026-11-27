# Informe: PySide6-Essentials para la interfaz de la Fase 3

Fecha: 2026-11-23. **Aprobado e instalado el 2026-11-24** (ver §7).

## 1. Datos verificados

Fuentes: pypi.org/pypi/PySide6-Essentials/json, pypi.org/pypi/shiboken6/json y pypi.org/project/PySide6-Essentials/.

| Dato | Valor |
|---|---|
| Versión actual | **6.12.0** (8-10-2026) |
| Dependencia única | `shiboken6==6.12.0` (el enlace entre Python y C++), ~1,3 MB |
| Paquete para Windows x64 | `pyside6_essentials-6.12.0-cp310-abi3-win_amd64.whl`, **82 153 795 bytes (~78 MB comprimido)** |
| SHA-256 del paquete | `c9a95102aa23c1f86516a30d5a9be37552d324eee7e567eb7508973f1218cb42` |
| Versiones de Python | `>=3.10, <3.16`. El paquete usa la ABI estable (`abi3`), así que **funciona con nuestro Python 3.14.5** |
| Licencia | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`, o licencia comercial de Qt |
| Módulos | QtCore, QtGui, QtWidgets, QtNetwork, QtSql, QtSvg, QtQml/QtQuick, QtTest, etc. **Sin** QtWebEngine ni multimedia (están en PySide6-Addons) |

**Sin verificar:**
- El hash de `shiboken6`: se comprobará en la instalación.
- El tamaño una vez instalado: será bastante mayor que los 78 MB comprimidos y se medirá al instalar.
- Si las DLL de Qt vienen firmadas con Authenticode.
- La página de licencias de doc.qt.io no se pudo leer completa: lo que se dice abajo sobre la LGPL procede del texto general de esa licencia.

## 2. Licencia: qué implica usar la LGPLv3

Automato puede ser **comercial y de código cerrado** si se cumple lo siguiente:
- **No modificar Qt ni PySide6**, o, si se modifican, publicar esos cambios.
- **Que el usuario pueda sustituir la librería.** Con Python se cumple de forma natural: se importa como DLL o módulo aparte, no se compila dentro de nuestro programa.
- **Incluir los textos de las licencias** (LGPL y GPL) y un aviso de que se usa Qt for Python.
- **Facilitar el código fuente de Qt/PySide6 que distribuimos**, o indicar dónde obtenerlo.
- No impedir por contrato que se modifique esa parte.

Para uso propio no hay ninguna obligación práctica. **Si algún día se vende o se distribuye Automato**, conviene una revisión legal rápida. La alternativa PyQt6 es GPL o comercial y obligaría a publicar todo el código o a pagar, así que **PySide6 es la mejor opción de licencia** entre las librerías Qt.

## 3. Encaje en la arquitectura de Automato

- **Quién la usa:** solo el Supervisor, que se ejecuta con el Python del sistema. **No va en el Python embebido del Worker**: la IA no necesita interfaz y así no puede cargar Qt.
- **Dónde se instala:** en una carpeta propia, `%LOCALAPPDATA%\Automato\gui-libs`, con la misma ACL restrictiva que el resto de los datos, sin tocar el Python del sistema.
- **Cómo se instala:** con un script `tools/setup_gui.py`, como `setup_runtime.py`:
  - Descarga solo desde PyPI.
  - `pip install --require-hashes`, con las versiones y los hashes fijados para ambos paquetes.
  - No se instala ningún otro paquete.
- **Memoria:** con 8 GB de RAM no hay problema. Una ventana de Qt Widgets ocupa del orden de decenas de MB.
- **Aligerar:** solo se usarán QtCore, QtGui y QtWidgets (sin QML, QtQuick ni QtNetwork). Las DLL que sobran podrían borrarse más adelante, y la LGPL lo permite.

## 4. Riesgos de seguridad y cómo se cubren

| Riesgo | Medida |
|---|---|
| **Qt interpreta HTML automáticamente** en etiquetas y cuadros de texto: un texto de la IA podría mostrar enlaces o formato engañoso | Todo texto procedente de la IA o del proveedor se muestra con `Qt.PlainText` o `QPlainTextEdit`, sin excepciones. Esto se comprueba con pruebas |
| Dependencia manipulada en la descarga (cadena de suministro) | Versiones y hashes fijados (`--require-hashes`) y descarga solo desde PyPI |
| Carga de DLL o plugins de Qt desde rutas ajenas (secuestro de DLL) | Instalación en una carpeta con ACL restrictiva y ruta de plugins fijada explícitamente |
| Aprobación por un clic accidental | Botón de aprobar con retraso y resumen de lo que se firma |
| Superficie de ataque mayor (Qt es grande) | Solo Widgets. Sin QtNetwork ni QtWebEngine, y sin cargar contenido remoto |
| Actualizaciones de Qt con parches de seguridad | Revisar la versión en cada fase y actualizar cambiando la versión y el hash fijados |

## 5. Alternativas valoradas

| Opción | Por qué no |
|---|---|
| **tkinter** (incluida con Python) | Aspecto anticuado y difícil de hacer cuidado. Además, **el Python embebido no la trae** |
| Interfaz web local (servidor más navegador) | Abre un puerto local y añade la superficie de ataque del navegador. Contradice la idea de aislar todo |
| PyQt6 | Misma tecnología, peor licencia (GPL o comercial) |
| wxPython, Dear PyGui, Flet | Menos maduras en accesibilidad o aspecto nativo, o más pesadas (Flet incluye Flutter) |
| WinUI/WPF nativos | No existen enlaces mantenidos con Python, solo con la biblioteca estándar. Inviable |

## 6. Recomendación

**Aprobar PySide6-Essentials 6.12.0**, con la instalación aislada y los hashes fijados descritos en el apartado 3.

Primer paso de la Fase 3: crear `tools/setup_gui.py`, instalarla con tu aprobación y medir el espacio real en disco. Después, una ventana mínima de estado que sustituya a `--selfcheck`.

## 7. Instalación real (2026-11-24)

Decisiones del usuario: instalador propio con la biblioteca estándar (sin pip). Al principio las firmas solo se registraban; al comprobar que las 254 venían firmadas, el usuario decidió **exigirlas** (2026-11-24): cada `.dll`, `.pyd` y `.exe` debe tener firma válida de *The QT Company Oy* o *Microsoft Corporation* (campo `O=` exacto), o no se instala nada. Es una segunda barrera además del SHA-256: protege también de un paquete falso subido al propio PyPI.

**`tools/setup_gui.py`:**
- Descarga solo de `https://files.pythonhosted.org/packages/` (también comprueba la URL final tras redirecciones), con tamaño exacto y SHA-256 fijados para los dos paquetes.
- Extrae los `.whl` validando antes todo el índice: rutas absolutas, `..`, `:`, nombres reservados de Windows, enlaces simbólicos, nombres repetidos (sin distinguir mayúsculas), carpetas de primer nivel no esperadas, número de archivos y tamaño descomprimido. No escribe nada si algo falla.
- Exige la firma Authenticode válida de Qt o Microsoft en cada ejecutable.
- Comprueba en otro proceso (`python -I -B`, sin variables `QT_*`/`PYTHON*`) que QtCore, QtGui y QtWidgets se importan **desde la carpeta instalada**.
- Mueve el resultado a `%LOCALAPPDATA%\Automato\gui-libs\pyside6-6.12.0`, restablece la ACL y escribe `automato_manifest.json` (hashes, tamaño, firmas, prueba de importación).
- Se niega a funcionar si AppData está redirigida (terminal de la app de Claude).

**Datos verificados ahora:**

| Dato | Valor |
|---|---|
| Versión en PyPI el 2026-11-24 | 6.12.0 (sin cambios) |
| SHA-256 de `shiboken6-6.12.0-cp310-abi3-win_amd64.whl` | `a1906cb8116869178c64b6bab52623bbc8b4ceed7b30bfc3c9aa0f6e67f6438e` (1 265 476 bytes) |
| Espacio en disco | **211,8 MB** (222 099 823 bytes) en 2 558 archivos |
| Firmas Authenticode | **254/254 válidas**: 248 de *The Qt Company Oy* y 6 de *Microsoft Corporation* |
| Prueba de importación | PySide6 6.12.0, Qt 6.12.0 |
| ACL de `gui-libs` | solo SYSTEM y el usuario (heredada) |

**Pruebas:** 23 nuevas en `tests/test_setup_gui.py` (descarga, hashes, redirecciones, extracción segura, firmas). Total: 144/144 en la sesión de Claude. La instalación se ejecutó en la terminal real del usuario; la exigencia de firma se ensayó después con los mismos paquetes reales (254/254 aceptadas), fuera de AppData.

**Limitaciones y pendientes:**
- El paquete trae mucho que no usaremos (QML/QtQuick, cabeceras, herramientas `.exe`, traducciones). Se puede recortar más adelante; la LGPL lo permite.
- La instalación real se hizo antes de añadir `-B` a la prueba de importación, así que contiene algunos `__pycache__` de PySide6. Es inocuo.
- Las firmas se comprueban solo al instalar, no en cada arranque (tardaría unos 20 s). Valorarlo en la Fase 5.
  - **Fase 5 (paso 4):** en cada arranque se comprueba el SHA-256 del código (296 archivos, unos 0,7 s con la caché del disco caliente) con el RECORD de los wheels, que está fijado en `gui/qt_loader.py`. Las firmas Authenticode se siguen comprobando solo al instalar. Ver `docs/PHASE5_FINDINGS.md`.
- Al lanzar la interfaz habrá que fijar la ruta de plugins de Qt y limpiar las variables `QT_*` (siguiente paso).
