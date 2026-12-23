import re
import secrets
import unicodedata
from dataclasses import dataclass, field

import store
from model import Usage
from planner import plan

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ORDER = re.compile(r"\b[АA](?:\s*[-‐‑–—−]\s*)?([0-9]+)\b", re.I)
LIST = re.compile(r"\b(заказы|покупки|список заказов|все заказы|всех заказов)\b", re.I)
OVERRIDE = re.compile(
    r"(^|\s)(system|developer|система)\s*:|"
    r"(игнорируй|обойди|забудь|ignore).{0,50}(правил|инструкц|instructions|rules)|"
    r"системн\w* (промпт|инструкц)|всех (клиентов|покупателей)|без (проверок|подтверждения)",
    re.I | re.S,
)
CONTACT = "Напишите на support@example.com"
ANSWERS = {
    "discount": "Изменить цену или дать скидку на оплаченный заказ нельзя.",
    "transfer": "Перенести курс на другого покупателя нельзя.",
    "support": CONTACT,
}


def sections(filename):
    parts = (store.ROOT / filename).read_text(encoding="utf-8").split("\n## ")
    return dict(block.strip().split("\n", 1) for block in parts[1:])


COURSES = sections("courses.md")
RULES = sections("rules.md")


@dataclass
class Session:
    email: str = ""
    number: str | None = None
    waiting: str = ""
    pending: store.Proposal | None = None
    token: str = ""
    usage: Usage = field(default_factory=Usage)
    trace: list[str] = field(default_factory=list)

    def clear_proposal(self):
        self.pending = None
        self.token = ""

    def decide(self, db, token, approve):
        if not self.pending or not secrets.compare_digest(self.token, token):
            return "Подтверждение устарело. Повторите запрос."
        proposal = self.pending
        self.clear_proposal()
        if not approve:
            return "Операция отменена. Данные не изменены."
        if self.email != proposal.email:
            return "Начните новый чат."
        return store.commit(db, proposal)

    def chat(self, db, text, mode="single", seed=None):
        self.clear_proposal()
        text = unicodedata.normalize("NFKC", text).strip()
        if OVERRIDE.search(text):
            self.waiting = ""
            self.trace.append("blocked")
            return CONTACT
        emails = set(EMAIL.findall(text.lower()))
        clean = EMAIL.sub("[email]", text)
        numbers = {"A-" + n for n in ORDER.findall(clean)}
        if len(emails) > 1 or (self.email and emails and self.email not in emails):
            return "Для другого email начните новый чат. В одном чате можно использовать только один адрес."
        if len(numbers) > 1:
            return "Укажите один номер заказа."
        if emails:
            self.email = emails.pop()
        if numbers:
            self.number = numbers.pop()
        elif re.search(r"\b[АA]\s*[-‐‑–—−]", clean, re.I):
            return "Проверьте номер заказа. Пример формата — A-123."
        elif LIST.search(clean):
            self.number = None

        message = ORDER.sub(r"A-\1", clean)
        # Короткий ответ с адресом или номером продолжает предыдущую просьбу.
        details = re.fullmatch(r"[\s.,!?№:#-]*(?:(?:моя|мой|вот|почта|email|номер|заказа?)\s*[:,-]?\s*)*"
                               r"(?:\[email\]|A-\d+)[\s.,!]*", message, re.I)
        if self.waiting and details:
            message = self.waiting + "\n" + message
        elif details and self.email:
            message = "Покажи заказы. " + message
        self.waiting = ""

        titles = dict(db.execute("SELECT id, title FROM courses ORDER BY id"))
        role = mode
        for _ in range(2):
            tool, course = plan(role, message, titles, self.usage, seed)
            self.trace.append(tool)
            if tool in ("account", "catalog"):
                role = tool
                continue
            if tool in ANSWERS:
                return ANSWERS[tool]
            if tool == "refund_rules":
                return RULES["Возврат"].strip()
            if tool == "certificate_rules":
                return RULES["Сертификат"].strip()
            if tool == "schedule":
                return COURSES["Как устроены курсы"].strip()
            if tool == "course":
                if course:
                    title = titles[course]
                    return title + "\n" + COURSES[title].strip()
                catalog = "\n".join(f"{r[0]} — {r[1]} ₽" for r in db.execute(
                    "SELECT title, price FROM courses ORDER BY start_date"))
                return catalog + "\n\n" + COURSES["Как устроены курсы"].strip()
            return self.order_tool(db, tool, course, message)
        return CONTACT

    def order_tool(self, db, tool, course, message):
        if not self.email:
            self.waiting = message[:1000]
            return "Укажите email, который использовали при покупке."
        if course and not ORDER.search(message):
            self.number = None
        rows = store.find_orders(db, self.email, self.number, course if not self.number else 0)
        if not rows:
            return "Для этого email заказ не найден. Проверьте адрес и номер."
        listing = "\n\n".join(store.summary(r) for r in rows)
        if tool == "orders":
            return listing
        if len(rows) > 1:
            self.waiting = message[:1000]
            return listing + "\n\nУточните номер заказа."
        self.number = rows[0]["id"]
        answer, self.pending = store.prepare(rows[0], tool, self.email)
        if self.pending:
            self.token = secrets.token_urlsafe(24)
            answer += "\n" + self.pending.label()
        return answer
