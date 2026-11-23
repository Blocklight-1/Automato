"""Prueba 10: la caída del proceso de IA no concede permisos adicionales."""
import secrets
import time
import unittest

from tests.support import LiveSystemTest, valid_args


class WorkerCrashTests(LiveSystemTest):
    breaker_max = 2
    breaker_window = 600.0

    def test_crash_does_not_grant_anything(self):
        start = len(self.recorded())
        policy_before = self.sup.status()["policy_sha256"]

        # Propuesta pendiente y, a continuación, el Worker cae.
        mark = self.run_script({"proposal": {"operation": "gmail.create_draft",
                                             "args": valid_args()}})
        pending = self.sup.wait_for("pending_added", since=mark)
        old_task = pending["task_id"]
        old_gen = self.sup.status()["worker"]["gen"]
        mark = self.run_script({"exit": 3})
        self.sup.wait_for("worker_state", since=mark,
                          predicate=lambda b: b.get("state") == "restarting")
        self.ensure_running()

        st = self.sup.status()
        self.assertGreater(st["worker"]["gen"], old_gen)
        self.assertIn(pending["proposal_id"], st["pending"], "la propuesta dejó de estar pendiente")
        self.assertEqual(st["policy_sha256"], policy_before)
        time.sleep(1)
        self.assertEqual(len(self.recorded()), start, "la caída provocó una ejecución")

        # El Worker nuevo no puede responder a tareas del anterior.
        mark = self.run_script({"proposal": {"operation": "gmail.create_draft",
                                             "args": valid_args(), "task_id": old_task}})
        self.assertEqual(self.sup.wait_for("proposal_rejected", since=mark)["code"],
                         "unknown_task")

        # Segunda caída: el cortacircuitos desactiva el Worker (no se reinicia
        # indefinidamente) y no se aceptan tareas.
        mark = self.run_script({"exit": 3})
        self.sup.wait_for("worker_state", since=mark,
                          predicate=lambda b: b.get("state") == "disabled")
        mark = self.sup.mark()
        self.sup.submit_task("hola")
        self.assertEqual(self.sup.wait_for("task_refused", since=mark)["code"],
                         "worker_unavailable")
        self.assertIn(pending["proposal_id"], self.sup.status()["pending"])
        self.assertEqual(len(self.recorded()), start)

        # Solo una acción del usuario lo reactiva.
        self.sup.reset_worker()
        self.ensure_running()

        # La propuesta antigua sigue necesitando aprobación humana válida.
        mark = self.sup.mark()
        self.sup.control.send("approve", {"proposal_id": pending["proposal_id"],
                                          "sha256": pending["sha256"],
                                          "expires": pending["expires"],
                                          "token": secrets.token_hex(32)})
        self.assertEqual(self.sup.wait_for("executed", since=mark)["code"], "bad_approval")
        self.assertEqual(len(self.recorded()), start)


if __name__ == "__main__":
    unittest.main()
