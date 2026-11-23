"""Ejecuta todas las pruebas:  python -I run_tests.py [-k patrón]"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    argv = [sys.argv[0], "discover", "-s", str(ROOT / "tests"), "-t", str(ROOT), "-v", *sys.argv[1:]]
    unittest.main(module=None, argv=argv)
