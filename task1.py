import threading
import random
from typing import List, Dict, Optional

# --- Параметры генерации ---
N = 20                 # размер списка
LOW, HIGH = 1, 100     # диапазон случайных чисел

# --- Общие разделяемые объекты ---
numbers: List[int] = []
ready = threading.Event()          # сигнал: список заполнен
start_together = threading.Barrier(2)  # синхронный старт двух вычислителей
results: Dict[str, Optional[float]] = {"sum": None, "avg": None}


def producer():
    """Первый поток: заполняет список случайными числами и подаёт сигнал готовности."""
    global numbers
    local = [random.randint(LOW, HIGH) for _ in range(N)]
    numbers.extend(local)          # публикация результата
    ready.set()                    # список готов – разблокируем вычислители


def sum_worker():
    """Второй поток: ждёт готовности списка, затем считает сумму."""
    ready.wait()                  # ожидание заполнения списка
    start_together.wait()         # старт одновременно со средним
    results["sum"] = sum(numbers)


def avg_worker():
    """Третий поток: ждёт готовности списка, затем считает среднее арифметическое."""
    ready.wait()
    start_together.wait()
    # Защитимся от деления на ноль на всякий случай
    results["avg"] = (sum(numbers) / len(numbers)) if numbers else 0.0


def main():
    t_prod = threading.Thread(target=producer, name="Producer")
    t_sum  = threading.Thread(target=sum_worker, name="SumWorker")
    t_avg  = threading.Thread(target=avg_worker, name="AvgWorker")

    # Запускаем все три потока
    t_prod.start()
    t_sum.start()
    t_avg.start()

    # Дожидаемся завершения вычислений
    t_prod.join()
    t_sum.join()
    t_avg.join()

    # Вывод результата
    print("Список чисел:", numbers)
    print("Сумма:", results["sum"])
    print("Среднее арифметическое:", results["avg"])

if __name__ == "__main__":
    main()
