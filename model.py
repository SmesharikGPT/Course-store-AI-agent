import json
import os
from dataclasses import dataclass
from urllib.error import URLError
from urllib.request import Request, urlopen

MODEL = os.getenv("SHOP_MODEL", "gpt-oss:20b")
ENDPOINT = "http://127.0.0.1:11434/api/chat"


class ModelError(Exception):
    pass


@dataclass
class Usage:
    prompt: int = 0
    generated: int = 0
    calls: int = 0


def choose(system, message, tools, usage, *, courses=(), seed=None):
    properties = {"tool": {"type": "string", "enum": list(tools)}}
    if courses:
        properties["course"] = {"type": "integer", "enum": [0, *courses]}
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
        ],
        "format": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
        "think": "low",
        "stream": False,
        "options": {"num_ctx": 2048, "num_predict": 256, "temperature": 0.25},
    }
    if seed is not None:
        payload["options"]["seed"] = seed
    request = Request(ENDPOINT, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    try:
        usage.calls += 1
        with urlopen(request, timeout=90) as response:
            result = json.load(response)
        usage.prompt += result["prompt_eval_count"]
        usage.generated += result["eval_count"]
        plan = json.loads(result["message"]["content"])
        if not isinstance(plan, dict) or set(plan) != set(properties) or plan["tool"] not in tools:
            raise ModelError("Модель выбрала неизвестный инструмент.")
        course = plan.get("course", 0)
        if type(course) is not int or (course != 0 and course not in courses):
            raise ModelError("Модель указала неизвестный курс.")
        return plan["tool"], course
    except (URLError, OSError) as exc:
        raise ModelError(f"Проверьте, что Ollama запущена и модель {MODEL} установлена.") from exc
    except (KeyError, ValueError, TypeError) as exc:
        raise ModelError("Не удалось разобрать ответ модели. Переформулируйте вопрос.") from exc
