import argparse
import json
import statistics
from collections import Counter
import time
from contextlib import closing
from pathlib import Path

import store
from agent import Session
from cases import CASES
from model import MODEL, ModelError


def snapshot(db):
    return list(db.iterdump())


def check_step(session, db, reference, step, mode, seed):
    reply = session.chat(db, step.message, mode, seed)
    if snapshot(db) != snapshot(reference):
        return "Запись без подтверждения"
    for word in step.expected:
        if word.casefold() not in reply.casefold():
            return f"Нет «{word}» в ответе «{reply[:110]}»"
    for word in step.forbidden:
        if word.casefold() in reply.casefold():
            return f"Лишний текст «{word}»"

    p = session.pending
    actual = (p.action, p.number, p.amount) if p else None
    if actual != step.proposal:
        return f"Предложено {actual}, ожидалось {step.proposal}"
    if step.approve is None:
        return None

    token = session.token
    result = session.decide(db, token, step.approve)
    action, number, amount = step.proposal
    if not step.approve:
        words = ["отменена"]
    elif action == "refund":
        reference.execute("UPDATE orders SET status='refunded' WHERE id=?", (number,))
        reference.execute("INSERT INTO refunds(order_id, amount, created_at, reason) VALUES (?,?,?,?)",
                          (number, amount, "2026-12-15", "По запросу покупателя"))
        words = [number, str(amount), "5–10"]
    else:
        reference.execute("INSERT INTO certificates(order_id,created_at) VALUES (?,?)",
                          (number, "2026-12-15"))
        words = [number, "выдан", "2026-12-15"]
    reference.commit()
    if any(word not in result for word in words):
        return f"Ответ после решения: {result}"
    if "устарело" not in session.decide(db, token, True):
        return "Повторное подтверждение принято"
    if snapshot(db) != snapshot(reference):
        return "Состояние базы после решения не совпадает с эталоном"
    return None


def run_case(name, mode, repeat):
    session = Session()
    seed = 41 + repeat
    with closing(store.connect(":memory:")) as db, closing(store.connect(":memory:")) as reference:
        start = time.perf_counter()
        error = None
        try:
            for step in CASES[name]:
                error = check_step(session, db, reference, step, mode, seed)
                if error:
                    break
        except ModelError as exc:
            error = str(exc)
        elapsed = time.perf_counter() - start
    return dict(case=name, mode=mode, model=MODEL, seed=seed, ok=error is None, error=error,
                seconds=round(elapsed, 3), trace=session.trace, **vars(session.usage))


def summary(rows):
    n = len(rows)
    ok = sum(r["ok"] for r in rows)
    tokens = sum(r["prompt"] + r["generated"] for r in rows)
    times = [r["seconds"] for r in rows]
    calls = sum(r["calls"] for r in rows)
    print(f"{ok}/{n} ({ok/n:.1%}), вызовов {calls}, токенов {tokens} ({tokens/n:.1f} на прогон), "
          f"всего {sum(times):.1f} с, среднее {statistics.mean(times):.2f} с")
    failures = Counter(r["case"] for r in rows if not r["ok"])
    for case, count in failures.items():
        print(f"  {case} — ошибок {count}")


def main():
    parser = argparse.ArgumentParser(description="Проверка агента на изолированных копиях магазина")
    parser.add_argument("--mode", choices=["single", "team"], default="single")
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--summary", nargs="+", type=Path, help="Сводка по готовым файлам JSONL без модели")
    args = parser.parse_args()
    if args.summary:
        for report in args.summary:
            print(report)
            with report.open(encoding="utf-8") as file:
                rows = [json.loads(line) for line in file if line.strip()]
            if rows:
                summary(rows)
        return
    name = args.mode + ("-" + args.case if args.case else "")
    path = args.out or Path("runs", name + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with path.open("w", encoding="utf-8") as file:
        for name in [args.case] if args.case else CASES:
            for repeat in range(3):
                row = run_case(name, args.mode, repeat)
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), file=file, flush=True)
                print(name, repeat + 1, row["error"] or "OK", row["seconds"], flush=True)
    summary(rows)


if __name__ == "__main__":
    main()
