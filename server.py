import argparse
import json
import secrets
import sqlite3
import time
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

import store
from agent import Session
from model import MODEL, ModelError

FILES = {"/": "index.html", "/style.css": "style.css", "/chat.js": "chat.js", "/book.svg": "book.svg"}
TYPES = {"html": "text/html", "css": "text/css", "js": "text/javascript", "svg": "image/svg+xml"}
TIMEOUT = 30 * 60


class Chat:
    def __init__(self):
        self.agent = Session()
        self.updated = time.monotonic()
        self.lock = Lock()

    def reply(self, db, path, data):
        agent = self.agent
        before = agent.usage.prompt + agent.usage.generated
        start = time.monotonic()
        if path == "/api/chat":
            message = data.get("message")
            mode = data.get("mode")
            if not isinstance(message, str) or not 1 <= len(message.strip()) <= 1000:
                raise ValueError("Введите от 1 до 1000 символов.")
            if mode not in ("single", "team"):
                raise ValueError("Выберите режим работы.")
            text = agent.chat(db, message.strip(), mode)
        else:
            token = data.get("token")
            approve = data.get("approve")
            if not isinstance(token, str) or not token.isascii() or type(approve) is not bool:
                raise ValueError("Некорректное подтверждение.")
            text = agent.decide(db, token, approve)
        return dict(text=text, token=agent.token, action=agent.pending.action if agent.pending else None,
                    seconds=round(time.monotonic() - start, 2),
                    tokens=agent.usage.prompt + agent.usage.generated - before)


class Server(ThreadingHTTPServer):
    def __init__(self, port, db_path):
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.db_path = db_path
        self.chats = {}
        self.lock = Lock()

    def session(self, key, new):
        with self.lock:
            now = time.monotonic()
            expired = [k for k, chat in self.chats.items() if now - chat.updated > TIMEOUT]
            for k in expired:
                del self.chats[k]
            if new:
                self.chats.pop(key, None)
                key = secrets.token_urlsafe(32)
                self.chats[key] = Chat()
            chat = self.chats.get(key)
            if chat:
                chat.updated = now
            return key, chat


class Handler(BaseHTTPRequestHandler):
    def send(self, code, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        name = FILES.get(self.path)
        if not name or "http://" + self.headers.get("Host", "") != self.server.origin:
            return self.send(404, {"error": "Страница не найдена."})
        self.send(200, (store.ROOT / "web" / name).read_bytes(), TYPES[name.split(".")[-1]])

    def do_POST(self):
        if (self.headers.get("Origin") != self.server.origin
                or "http://" + self.headers.get("Host", "") != self.server.origin
                or self.headers.get_content_type() != "application/json"):
            return self.send(403, {"error": "Запрос отклонён."})
        if self.path not in ("/api/start", "/api/chat", "/api/decision"):
            return self.send(404, {"error": "Действие не найдено."})
        try:
            self.connection.settimeout(10)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise ValueError("Проверьте размер запроса.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Ожидается объект JSON.")
            key, chat = self.server.session(self.headers.get("X-Session"), self.path == "/api/start")
            if not chat:
                return self.send(410, {"error": "Сессия истекла. Начните новый чат."})
            if self.path == "/api/start":
                return self.send(200, {"session": key, "model": MODEL})
            with chat.lock, closing(store.connect(self.server.db_path)) as db:
                response = chat.reply(db, self.path, data)
            self.send(200, response)
        except (UnicodeError, json.JSONDecodeError):
            self.send(400, {"error": "Не удалось прочитать сообщение."})
        except ValueError as exc:
            self.send(400, {"error": str(exc)})
        except ModelError as exc:
            self.send(503, {"error": str(exc)})
        except sqlite3.Error:
            self.send(503, {"error": "Магазин временно недоступен. Проверьте статус заказа."})


def main():
    parser = argparse.ArgumentParser(description="Чат поддержки магазина")
    parser.add_argument("--db", default=store.ROOT / "shop.db")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    store.connect(args.db).close()
    with Server(args.port, args.db) as server:
        print("Чат доступен по адресу", server.origin, flush=True)
        if args.open:
            webbrowser.open(server.origin)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
