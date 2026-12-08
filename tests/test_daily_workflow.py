import io
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Scripts")))

import daily_workflow


class DailyWorkflowTests(unittest.TestCase):
    def test_run_command_logs_output_and_failure_code(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(sys, "stdout", io.StringIO()):
            logger, log_path = daily_workflow.create_logger(Path(temp_dir))
            try:
                exit_code = daily_workflow.run_command(
                    logger,
                    [
                        sys.executable,
                        "-c",
                        "import sys; print('stdout message'); print('stderr message', file=sys.stderr); sys.exit(7)",
                    ],
                    Path(temp_dir),
                    os.environ.copy(),
                )
                for handler in logger.handlers:
                    handler.flush()

                contents = log_path.read_text(encoding="utf-8")
                self.assertEqual(exit_code, 7)
                self.assertIn("stdout message", contents)
                self.assertIn("stderr message", contents)
                self.assertIn("Command exited with code 7", contents)
            finally:
                for handler in logger.handlers:
                    logger.removeHandler(handler)
                    handler.close()

    def test_create_logger_uses_unique_files_in_logs_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(sys, "stdout", io.StringIO()):
            logger, log_path = daily_workflow.create_logger(Path(temp_dir) / "logs")
            try:
                self.assertTrue(log_path.parent.is_dir())
                self.assertTrue(log_path.name.startswith("daily_"))
                logger.info("run marker")
                for handler in logger.handlers:
                    handler.flush()
                self.assertIn("run marker", log_path.read_text(encoding="utf-8"))
            finally:
                for handler in logger.handlers:
                    logger.removeHandler(handler)
                    handler.close()


if __name__ == "__main__":
    unittest.main()
