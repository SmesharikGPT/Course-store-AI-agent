import re
import secrets
from dataclasses import dataclass, field

import store
from model import Usage
from planner import plan

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ORDER = re.compile(r"\bA-\d+\b", re.I)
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
        emails = set(EMAIL.findall(text.lower()))
        numbers = set(ORDER.findall(text.upper()))
        if len(emails) > 1 or (self.email and emails and self.email not in emails):
            return "Для другого email начните новый чат. В одном чате можно использовать только один адрес."
        if len(numbers) > 1:
            return "Укажите один номер заказа."
        if emails:
            self.email = emails.pop()
        if numbers:
            self.number = numbers.pop()
        message = EMAIL.sub("[email]", text)
        if self.waiting:
            message = self.waiting + "\n" + message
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
                return "\n".join(f"{r[0]} — {r[1]} ₽" for r in db.execute(
                    "SELECT title, price FROM courses ORDER BY start_date"))
            return self.order_tool(db, tool, course, message)
        return CONTACT

    def order_tool(self, db, tool, course, message):
        if not self.email:
            self.waiting = message
            return "Укажите email, который использовали при покупке."
        rows = store.find_orders(db, self.email, self.number, course if not self.number else 0)
        if not rows:
            return "Для этого email заказ не найден. Проверьте адрес и номер."
        listing = "\n\n".join(store.summary(r) for r in rows)
        if tool == "orders":
            return listing
        if len(rows) > 1:
            self.waiting = message
            return listing + "\n\nУточните номер заказа."
        self.number = rows[0]["id"]
        answer, self.pending = store.prepare(rows[0], tool, self.email)
        if self.pending:
            self.token = secrets.token_urlsafe(24)
            answer += "\n" + self.pending.label()
        return answer
