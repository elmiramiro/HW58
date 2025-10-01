#!/usr/bin/env python3
import os
import sys
import time
import math
import shutil
import errno
import getpass
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

def format_bytes(n: int) -> str:
    if n is None:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    x = float(n)
    while x >= 1024 and i < len(units) - 1:
        x /= 1024
        i += 1
    return f"{x:.2f} {units[i]}"

def ensure_dir(p: Path):
    try:
        p.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        raise

def copy_one(src: Path, dst: Path) -> tuple[bool, int, str | None]:
    """
    Копирует один файл с сохранением метаданных.
    Возвращает (copied, bytes_copied, error_message)
    """
    try:
        # Если файл уже существует и совпадает по размеру/времени — считаем пропуском
        if dst.exists():
            try:
                s_stat = src.stat()
                d_stat = dst.stat()
                same_size = s_stat.st_size == d_stat.st_size
                # округлим время модификации до секунды, чтобы снизить ложные перезаписи на разных ФС
                same_mtime = int(s_stat.st_mtime) == int(d_stat.st_mtime)
                if same_size and same_mtime:
                    return (False, 0, None)  # пропущен
            except Exception:
                pass

        # гарантируем существование родительской папки
        dst.parent.mkdir(parents=True, exist_ok=True)

        # копируем с метаданными
        shutil.copy2(src, dst)
        return (True, src.stat().st_size, None)
    except Exception as e:
        return (False, 0, str(e))

def main():
    print("=== Многопоточное копирование директории с сохранением структуры ===")
    src_input = input("Введите путь к существующей директории-источнику: ").strip().strip('"')
    dst_input = input("Введите путь к НОВОЙ директории-назначению: ").strip().strip('"')

    src = Path(src_input).expanduser().resolve()
    dst = Path(dst_input).expanduser().resolve()

    # Валидация
    if not src.exists() or not src.is_dir():
        print(f"Ошибка: источник '{src}' не существует либо это не директория.")
        sys.exit(1)

    # Запрещаем копирование внутрь самой себя
    try:
        src_rel = os.path.commonpath([str(src)])
        dst_rel = os.path.commonpath([str(dst)])
        if str(dst).startswith(str(src) + os.sep):
            print("Ошибка: директория-назначение находится внутри директории-источника.")
            sys.exit(1)
    except Exception:
        pass

    # Создаём корневую директорию назначения (если уже есть — используем)
    try:
        dst.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        print(f"Не удалось создать директорию назначения '{dst}': {e}")
        sys.exit(1)

    # Сканируем дерево
    print("Сканирование дерева файлов...")
    files: list[tuple[Path, Path]] = []
    dirs_to_create: set[Path] = set()

    for root, dirs, filenames in os.walk(src):
        root_p = Path(root)
        # относительный путь от src
        rel = root_p.relative_to(src)
        # целевая папка
        target_dir = dst / rel
        dirs_to_create.add(target_dir)
        for d in dirs:
            dirs_to_create.add(target_dir / d)
        for f in filenames:
            s = root_p / f
            d = target_dir / f
            # Пропускаем сокрытые системные дескрипторы? — оставим как есть, копируем всё
            files.append((s, d))

    # Создаём все папки (в т.ч. пустые)
    created_dirs = 0
    for d in sorted(dirs_to_create):
        try:
            d.mkdir(parents=True, exist_ok=True)
            created_dirs += 1
        except Exception as e:
            print(f"[WARN] Не удалось создать каталог: {d} — {e}")

    # Статистика
    lock = Lock()
    stats = {
        "files_total": len(files),
        "files_copied": 0,
        "files_skipped": 0,
        "errors": 0,
        "bytes_copied": 0,
        "dirs_created": created_dirs,
        "start_time": time.time(),
        "end_time": None,
        "errors_list": [],  # (src, dst, err)
    }

    # Пул потоков
    workers = max(4, os.cpu_count() or 4)
    print(f"Найдено файлов: {stats['files_total']}. Каталогов к созданию/проверке: {created_dirs}.")
    print(f"Запускаю копирование в {workers} потоков...\n")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(copy_one, s, d) for s, d in files]
        processed = 0
        last_report = time.time()

        for f, (s, d) in zip(futures, files):
            copied, bytes_copied, err = f.result()
            with lock:
                processed += 1
                if err is not None:
                    stats["errors"] += 1
                    stats["errors_list"].append((str(s), str(d), err))
                else:
                    if copied:
                        stats["files_copied"] += 1
                        stats["bytes_copied"] += bytes_copied
                    else:
                        stats["files_skipped"] += 1

                # Небольшой прогресс-репорт раз в ~0.5 сек
                now = time.time()
                if now - last_report >= 0.5 or processed == stats["files_total"]:
                    done = stats["files_copied"] + stats["files_skipped"] + stats["errors"]
                    pct = (done / stats["files_total"] * 100) if stats["files_total"] else 100.0
                    print(f"\rОбработано: {done}/{stats['files_total']} ({pct:.1f}%). "
                          f"Скопировано: {stats['files_copied']}, Пропущено: {stats['files_skipped']}, "
                          f"Ошибок: {stats['errors']}", end="", flush=True)
                    last_report = now

    stats["end_time"] = time.time()
    elapsed = stats["end_time"] - stats["start_time"]

    # Итоговый отчёт
    print("\n\n=== Итоги копирования ===")
    print(f"Источник:          {src}")
    print(f"Назначение:        {dst}")
    print(f"Каталогов создано: {stats['dirs_created']}")
    print(f"Файлов всего:      {stats['files_total']}")
    print(f"— скопировано:     {stats['files_copied']}")
    print(f"— пропущено:       {stats['files_skipped']} (совпадали размер и mtime)")
    print(f"Ошибок:            {stats['errors']}")
    print(f"Объём скопировано: {format_bytes(stats['bytes_copied'])}")
    print(f"Время:             {elapsed:.2f} сек")

    if stats["errors_list"]:
        print("\nСписок ошибок:")
        for s, d, e in stats["errors_list"][:20]:
            print(f"  {s} -> {d}: {e}")
        if len(stats["errors_list"]) > 20:
            print(f"  ... и ещё {len(stats['errors_list']) - 20} ошибок")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОперация прервана пользователем.")
        sys.exit(130)
