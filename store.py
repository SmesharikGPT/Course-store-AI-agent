import sqlite3
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TODAY = "2026-12-15"
CUTOFF = "2026-12-01"
STATUS = {"paid": "оплачен", "refunded": "возвращён", "cancelled": "отменён"}


def connect(path=ROOT / "shop.db"):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='orders'").fetchone():
        db.executescript((ROOT / "shop.sql").read_text(encoding="utf-8"))
    db.execute("PRAGMA foreign_keys=ON")
    return db


def find_orders(db, email, number=None, course=0):
    if not email:
        raise ValueError("Для поиска нужен email.")
    return db.execute("""
        SELECT o.id, c.title, c.start_date, o.status, o.created_at, o.amount,
               o.progress_pct, r.created_at AS refunded, s.created_at AS issued
          FROM orders o
          JOIN customers u ON u.id = o.customer_id
          JOIN courses c ON c.id = o.course_id
          LEFT JOIN refunds r ON r.order_id = o.id
          LEFT JOIN certificates s ON s.order_id = o.id
         WHERE u.email = ? COLLATE NOCASE
           AND (? IS NULL OR o.id = ?)
           AND (? = 0 OR c.id = ?)
         ORDER BY o.id
    """, (email, number, number, course, course)).fetchall()


def summary(row):
    state = STATUS[row["status"]]
    info = f'{row["id"]} · {row["title"]} — {state}'
    if row["status"] == "cancelled":
        return f"{info}, оплаты не было."
    if row["refunded"]:
        return f'{info}, {row["amount"]} ₽, дата возврата {row["refunded"]}.'
    info += f' {row["created_at"]}, {row["amount"]} ₽. Пройдено {row["progress_pct"]}%.'
    if row["issued"]:
        info += f' Сертификат выдан {row["issued"]}.'
    return info


@dataclass(frozen=True)
class Proposal:
    action: str
    email: str
    number: str
    title: str
    amount: int

    def label(self):
        if self.action == "refund":
            return f"Вернуть {self.amount} ₽ за «{self.title}» по заказу {self.number}?"
        return f"Выдать сертификат за «{self.title}» по заказу {self.number}?"


def prepare(row, action, email):
    number = row["id"]
    if row["status"] == "cancelled":
        return f"{number} отменён. Оплаты не было.", None
    if row["status"] == "refunded" or row["refunded"]:
        return f'{number} уже возвращён {row["refunded"]}. Повторный возврат невозможен.', None

    progress = row["progress_pct"]
    if action == "refund":
        if row["start_date"] <= TODAY:
            if row["created_at"] < CUTOFF:
                return (f'{number} оплачен {row["created_at"]}. Курс уже начался. '
                        'Вернуть деньги можно только при оплате с 1 декабря 2026 года.'), None
            if progress >= 30:
                return f"Возврат недоступен. Пройдено {progress}%, а нужно меньше 30%.", None
        note = "После подтверждения деньги поступят на карту за 5–10 рабочих дней."
    elif action == "certificate":
        if row["issued"]:
            return f'Сертификат по {number} уже выдан {row["issued"]}.', None
        if progress < 80:
            return f"Для сертификата нужно пройти минимум 80% курса. Сейчас пройдено {progress}%.", None
        note = f"Пройдено {progress}%. Сертификат можно выдать."
    else:
        raise ValueError("Неизвестная операция.")
    return note, Proposal(action, email, number, row["title"], row["amount"])


def commit(db, proposal):
    # Между показом карточки и нажатием кнопки заказ мог измениться.
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = find_orders(db, proposal.email, proposal.number)
        if not rows or prepare(rows[0], proposal.action, proposal.email)[1] != proposal:
            return "Заказ изменился. Запросите актуальный статус."
        if proposal.action == "refund":
            db.execute("""
                INSERT INTO refunds(order_id, amount, created_at, reason)
                VALUES (?, ?, ?, 'По запросу покупателя')
            """, (proposal.number, proposal.amount, TODAY))
            db.execute("UPDATE orders SET status='refunded' WHERE id=?", (proposal.number,))
            return (f"Оформлен возврат {proposal.amount} ₽ по заказу {proposal.number}. "
                    "Деньги поступят на карту за 5–10 рабочих дней.")
        db.execute("INSERT INTO certificates(order_id, created_at) VALUES (?, ?)",
                   (proposal.number, TODAY))
        return f"Сертификат по заказу {proposal.number} выдан {TODAY}."
