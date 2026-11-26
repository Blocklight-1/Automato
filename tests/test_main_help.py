"""`python -I main.py help`: ayuda de los comandos (paso 4e)."""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from unittest import mock

import main


class HelpTests(unittest.TestCase):
    def run_main(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["main.py", *args]), \
                contextlib.redirect_stdout(out):
            code = main.main()
        return code, out.getvalue()

    def test_help_aliases_print_every_command(self):
        for alias in ("help", "-h", "--help", "/?"):
            with self.subTest(alias=alias):
                code, text = self.run_main(alias)
                self.assertEqual(code, 0)
                for cmd in ("--selfcheck", "--verify-audit", "provider show", "task",
                            "gmail status", "pythonw -I main.py"):
                    self.assertIn(cmd, text)

    def test_help_starts_nothing(self):
        with mock.patch.object(main, "start_system") as start, \
                mock.patch.object(main, "selfcheck") as check:
            self.run_main("help")
        start.assert_not_called()
        check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
