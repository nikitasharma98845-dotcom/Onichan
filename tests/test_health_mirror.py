"""Regression for health-route registration without starting bot side effects."""

import ast
import unittest
from pathlib import Path
from unittest.mock import patch


class HealthMirrorTests(unittest.TestCase):
    def test_unique_routes_and_early_listener_handoff(self):
        source = Path(__file__).resolve().parents[1] / "bot_src" / "bot.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        health = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_health_5000"
        )
        calls = []
        captured = {}

        def serve(app, *, host, port):
            calls.append(("serve", port))
            captured["app"] = app
            self.assertEqual(host, "0.0.0.0")

        namespace = {
            "_stop_early_health_srv": lambda port: calls.append(("release", port)),
        }
        # Load only the trusted health function, not the bot's import-time
        # database, Telegram, background-thread, or external-service setup.
        module = ast.Module(body=[health], type_ignores=[])
        exec(compile(module, str(source), "exec"), namespace)
        with patch("waitress.serve", side_effect=serve):
            namespace["_health_5000"]()

        self.assertEqual(calls, [("release", 5000), ("serve", 5000)])
        app = captured["app"]
        app.testing = True
        self.assertIn("health_ping", app.view_functions)
        self.assertIn("health_root", app.view_functions)
        with app.test_client() as client:
            for route in ("/", "/ping"):
                response = client.get(route)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b"OK")


if __name__ == "__main__":
    unittest.main()