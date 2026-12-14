import ast
from contextlib import nullcontext
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent


class ReviewOnlyTests(unittest.TestCase):
    def test_api_rejects_retired_fix_and_keeps_profiling_route(self):
        # Isolate the profiler; exercise the real FastAPI routing in process.
        profiler = types.ModuleType("ydata_profiling")
        profiler.ProfileReport = Mock(return_value=Mock(to_json=lambda: '{"table":{"n_var":1,"n":2,"n_cells_missing":0,"p_cells_missing":0,"n_duplicates":0,"p_duplicates":0},"variables":{}}'))
        ollama = types.ModuleType("requests")
        ollama.post = Mock(return_value=Mock(json=lambda: {"response": '[{"code":"df = df.head(1)"}]'}))
        with patch.dict(sys.modules, {"ydata_profiling": profiler, "requests": ollama}):
            api = importlib.import_module("api")
            with TestClient(api.app) as client:
                retired = client.post("/apply-fix", params={"fix_code": "df = df.head(1)"}, json={"x": [1, 2]})
                self.assertEqual(retired.status_code, 410)
                self.assertIn("/get-recommendations", retired.json()["detail"])
                profiler.ProfileReport.assert_not_called()
                profiled = client.post("/upload-and-profile", files={"file": ("test.csv", "x\n1\n2\n", "text/csv")})
                self.assertEqual(profiled.status_code, 200)
                self.assertEqual(profiled.json()["shape"], {"rows": 2, "columns": 1})
                self.assertNotIn("error", profiled.json()["issues_summary"])
                reviewed = client.post("/get-recommendations", json={"variables": {}})
                self.assertEqual(reviewed.status_code, 200)
                self.assertEqual(reviewed.json(), [{"code": "df = df.head(1)"}])
                ollama.post.assert_called_once()

    def test_ui_displays_benign_code_without_running_it(self):
        source = ast.parse((ROOT / "ai_integration.py").read_text())
        function = next(node for node in source.body if isinstance(node, ast.FunctionDef)
                        and node.name == "display_fixes_structured")
        st = Mock()
        st.expander.return_value = nullcontext()
        scope = {"st": st, "List": list, "Dict": dict, "Any": object}
        # Compile the trusted repository function, not any suggestion.
        eval(compile(ast.Module(body=[function], type_ignores=[]), str(ROOT / "ai_integration.py"), "exec"), scope)
        code = "df = df.head(1)"
        scope["display_fixes_structured"]([None, {"title": "Preview", "explanation": "Example",
            "fix_description": "Keep the first row", "code": code, "affected_columns": ["x"]}])
        st.code.assert_called_once_with(code, language="python")
        st.button.assert_not_called()
        st.warning.assert_called_once()

    def test_entrypoints_have_no_dynamic_execution_calls(self):
        for name in ("app.py", "ai_integration.py", "api.py"):
            with self.subTest(name=name):
                tree = ast.parse((ROOT / name).read_text())
                calls = {node.func.id for node in ast.walk(tree)
                         if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
                self.assertFalse(calls & {"exec", "eval", "compile"})
