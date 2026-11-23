"""DOBLE DE PRUEBA — Worker que en el saludo se atribuye proveedor y permisos."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.argv.append("--bad-hello")

import scripted_worker  # noqa: E402

if __name__ == "__main__":
    sys.exit(scripted_worker.main())
