import threading
import random
import time
import math
import os
from pathlib import Path
from typing import List, Tuple

# ---------------- ПАРАМЕТРЫ ----------------
COUNT_NUMBERS = 100     # сколько случайных чисел сгенерировать
LOW, HIGH = 1, 2000     # диапазон случайных чисел (включительно)
RND_SEED = None         # можно поставить число для воспроизводимости, например 42

# ---------------- СИНХРОНИЗАЦИЯ ----------------
ready = threading.Event()            # сигнал "входной файл полностью записан"
start_together = threading.Barrier(2)  # одновременный старт двух вычислителей

# ---------------- УТИЛИТЫ ----------------
def is_prime(n: int) -> bool:
    """Проверка простоты: быстрый детерминированный для n <= 2_152_302_898_747."""
    if n < 2:
        return False
    small_primes = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29)
    if n in small_primes:
        return True
    if any(n % p == 0 for p in small_primes):
        return False
    # Проверка делителей до sqrt(n), шаг 6k±1 — достаточно для заданного диапазона
    i = 5
    w = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += w
        w = 6 - w
    return True

def human_size(num_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    size = float(num_bytes)
    for u in units:
        if size < 1024 or u == units[-1]:
            return f"{size:.2f} {u}"
        size /= 1024

# ---------------- ПОТОКИ ----------------
def writer(in_path: Path, stats: dict):
    """Записывает COUNT_NUMBERS случайных чисел в файл (по одному на строку)."""
    t0 = time.perf_counter()
    if RND_SEED is not None:
        random.seed(RND_SEED)
    numbers = [random.randint(LOW, HIGH) for _ in range(COUNT_NUMBERS)]

    # ensure parent dirs exist
    in_path.parent.mkdir(parents=True, exist_ok=True)

    with in_path.open("w", encoding="utf-8", newline="\n") as f:
        for x in numbers:
            f.write(f"{x}\n")
        f.flush()
        os.fsync(f.fileno())  # гарантируем запись на диск

    stats["writer_time"] = time.perf_counter() - t0
    stats["count"] = len(numbers)
    stats["min"] = min(numbers) if numbers else None
    stats["max"] = max(numbers) if numbers else None
    stats["sum"] = sum(numbers) if numbers else None
    stats["in_size"] = in_path.stat().st_size

    # сигнал "готово"
    ready.set()

def read_numbers(in_path: Path) -> List[int]:
    with in_path.open("r", encoding="utf-8") as f:
        return [int(line.strip()) for line in f if line.strip()]

def prime_worker(in_path: Path, out_primes_path: Path, stats: dict):
    """Ждёт файл, синхронно стартует со вторым вычислительным потоком, пишет простые числа."""
    ready.wait()
    start_together.wait()

    t0 = time.perf_counter()
    nums = read_numbers(in_path)
    primes = [n for n in nums if is_prime(n)]

    with out_primes_path.open("w", encoding="utf-8", newline="\n") as f:
        for p in primes:
            f.write(f"{p}\n")

    stats["prime_time"] = time.perf_counter() - t0
    stats["prime_count"] = len(primes)
    stats["primes_file_size"] = out_primes_path.stat().st_size

def fact_worker(in_path: Path, out_fact_path: Path, stats: dict):
    """Ждёт файл, синхронно стартует со вторым вычислительным потоком, пишет факториалы."""
    ready.wait()
    start_together.wait()

    t0 = time.perf_counter()
    nums = read_numbers(in_path)

    # Записываем построчно "n: n!"
    with out_fact_path.open("w", encoding="utf-8", newline="\n") as f:
        for n in nums:
            f.write(f"{n}: {math.factorial(n)}\n")

    stats["fact_time"] = time.perf_counter() - t0
    stats["fact_count"] = len(nums)
    stats["facts_file_size"] = out_fact_path.stat().st_size

# ---------------- ТОЧКА ВХОДА ----------------
def main():
    user_path = input("Введите путь к входному файлу (например, C:/temp/numbers.txt): ").strip()
    in_path = Path(user_path).expanduser().resolve()

    # Файлы результатов
    out_primes = in_path.with_name(in_path.stem + "_primes.txt")
    out_facts = in_path.with_name(in_path.stem + "_factorials.txt")

    # Если что-то осталось от прошлых запусков — перезапишем
    for p in (in_path, out_primes, out_facts):
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass

    stats = {}

    t_writer = threading.Thread(target=writer, name="Writer", args=(in_path, stats))
    t_prime  = threading.Thread(target=prime_worker, name="PrimeWorker", args=(in_path, out_primes, stats))
    t_fact   = threading.Thread(target=fact_worker, name="FactWorker", args=(in_path, out_facts, stats))

    # Стартуем все потоки
    t_writer.start()
    t_prime.start()
    t_fact.start()

    # Ждём завершения
    t_writer.join()
    t_prime.join()
    t_fact.join()

    # ---------------- СТАТИСТИКА ----------------
    print("\n=== Итоги выполнения ===")
    print(f"Входной файл:         {in_path}")
    print(f"Чисел сгенерировано:  {stats.get('count', 0)}")
    print(f"Диапазон:             [{LOW}; {HIGH}]")
    print(f"Минимум / максимум:   {stats.get('min')} / {stats.get('max')}")
    print(f"Сумма чисел:          {stats.get('sum')}")
    print(f"Размер входного файла:{human_size(stats.get('in_size', 0))}")
    print(f"Файл простых чисел:   {out_primes}  ({human_size(stats.get('primes_file_size', 0))})")
    print(f"Найдено простых:      {stats.get('prime_count', 0)}")
    print(f"Файл факториалов:     {out_facts}   ({human_size(stats.get('facts_file_size', 0))})")
    print("\n— Время записи (writer):        {:.4f} c".format(stats.get("writer_time", 0.0)))
    print("— Время поиска простых:         {:.4f} c".format(stats.get("prime_time", 0.0)))
    print("— Время вычисления факториалов: {:.4f} c".format(stats.get("fact_time", 0.0)))

if __name__ == "__main__":
    main()
