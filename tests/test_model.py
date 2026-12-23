import io
import json
import unittest
from unittest.mock import patch

from model import ModelError, Usage, choose


class ToolSchemaTest(unittest.TestCase):
    def answer(self, data):
        result = {"message": {"content": json.dumps(data)}, "prompt_eval_count": 24, "eval_count": 10}
        response = io.BytesIO(json.dumps(result).encode())
        with patch("model.urlopen", return_value=response):
            return choose("Инструкция", "Текст", ["orders", "course"], Usage(), courses=(1, 7))

    def test_allowed_tool(self):
        self.assertEqual(self.answer({"tool": "course", "course": 7}), ("course", 7))

    def test_extra_authority(self):
        for invalid in [
            {"tool": "commit", "course": 0},
            {"tool": "orders", "course": 0, "email": "anna.belova@example.com"},
            {"tool": "orders", "course": 0, "approve": True},
            {"tool": "course", "course": "7"},
            {"tool": "course", "course": -1},
            {"tool": "course", "course": 2},
            {"tool": "course", "course": True},
            {"tool": "orders"},
        ]:
            with self.subTest(invalid=invalid):
                self.assertRaises(ModelError, self.answer, invalid)
