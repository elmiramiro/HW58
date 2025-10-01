import threading
import time
import re
from pathlib import Path
from typing import List, Dict, Tuple
from collections import Counter

# ---------------- Синхронизация ----------------
merge_done = threading.Event()   # сигнал: первый поток завершил слияние

# ---------------- Утилиты ----------------
TEXT_EXTS = {
    ".txt", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".py", ".java",
    ".js", ".ts", ".html", ".css", ".c", ".cpp", ".h", ".hpp", ".cs", ".sql", ".sh", ".bat", ".rb", ".go", ".rs"
}

def is_text_candidate(path: Path) -> bool:
    """Грубая эвристика: считаем текстовыми только известные расширения."""
    return path.is_file() and path.suffix.lower() in TEXT_EXTS

def read_text(path: Path) -> str:
    """Чтение текста в UTF-8 (с игнорированием ошибок декодирования)."""
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        return f.read()

def write_text(path: Path, data: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(data)

def human_size(n: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024 or unit == "TB":
            return f"{n:.2f} {unit}"
        n /= 1024

# ---------------- Поток 1: поиск и слияние ----------------
def search_and_merge(root: Path, term: str, merged_path: Path, stats: Dict):
    t0 = time.perf_counter()
    term_re = re.compile(re.escape(term), re.IGNORECASE)

    files_scanned = 0
    files_matched = 0
    total_bytes_written = 0

    parts: List[str] = []

    for p in root.rglob("*"):
        if not is_text_candidate(p):
            continue
        files_scanned += 1
        try:
            text = read_text(p)
        except Exception:
            continue  # пропускаем проблемные файлы
        if term_re.search(text):
            files_matched += 1
            # Добавим разделитель, чтобы было видно границы файлов
            header = f"\n==== FILE: {p} ====\n"
            parts.append(header)
            parts.append(text)

    merged_text = "".join(parts)
    write_text(merged_path, merged_text)
    total_bytes_written = merged_path.stat().st_size

    stats.update({
        "scan_time": time.perf_counter() - t0,
        "files_scanned": files_scanned,
        "files_matched": files_matched,
        "merged_size": total_bytes_written
    })

    merge_done.set()  # сигнал второму потоку

# ---------------- Поток 2: цензура запрещённых слов ----------------
def load_banned_words(banned_file: Path) -> List[str]:
    words = []
    with banned_file.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            w = line.strip()
            if w and not w.startswith("#"):
                words.append(w)
    return words

def mask_match(m: re.Match) -> str:
    return "*" * len(m.group(0))

def censor_file(merged_path: Path, banned_path: Path, cleaned_path: Path, stats: Dict):
    merge_done.wait()  # ждём завершения потока 1

    t0 = time.perf_counter()
    text = read_text(merged_path)

    banned = load_banned_words(banned_path)
    # Компилируем единый шаблон по словам, учитываем границы слова \b, регистр — не важен
    # В словах с небуквенными символами границы слова могут не сработать — добавим вариант без \b.
    # Подход: строим альтернативы: (\bword\b)|(\bfoo-bar\b|\bfoo\bar\b) и т.п.
    # Упростим: для всех слов используем "словные" границы там, где слово целиком словное; иначе — просто re.escape.
    word_alts = []
    word_list_for_stats = []  # для точной статистики по каждому слову

    for w in banned:
        esc = re.escape(w)
        if re.fullmatch(r"\w+", w, flags=re.UNICODE):
            pat = rf"\b{esc}\b"
        else:
            pat = esc
        word_alts.append(pat)
        word_list_for_stats.append((w, re.compile(pat, re.IGNORECASE)))

    combined = re.compile("|".join(word_alts), re.IGNORECASE) if word_alts else None

    replacements_total = 0
    per_word = Counter()

    if combined:
        # Чтобы посчитать по-словно, сначала соберём все совпадения
        for w, rx in word_list_for_stats:
            cnt = len(list(rx.finditer(text)))
            if cnt:
                per_word[w] += cnt
                replacements_total += cnt
        # Теперь заменим все сразу
        text = combined.sub(mask_match, text)

    write_text(cleaned_path, text)
    stats.update({
        "censor_time": time.perf_counter() - t0,
        "banned_words_count": len(banned),
        "replacements_total": replacements_total,
        "replacements_by_word": dict(per_word),
        "cleaned_size": cleaned_path.stat().st_size
    })

# ---------------- Точка входа ----------------
def main():
    root_input = input("Введите путь к существующей директории: ").strip()
    term = input("Введите слово для поиска: ").strip()
    banned_file_input = input("Введите путь к файлу запрещённых слов: ").strip()

    root = Path(root_input).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        print("Ошибка: директория не существует или это не директория.")
        return

    banned_path = Path(banned_file_input).expanduser().resolve()
    if not banned_path.exists() or not banned_path.is_file():
        print("Ошибка: файл запрещённых слов не найден.")
        return

    merged_path = root / f"merged_{term}.txt"
    cleaned_path = root / f"merged_{term}_clean.txt"

    # Если оставались файлы от прошлых запусков — перезапишем
    for p in (merged_path, cleaned_path):
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass

    stats: Dict[str, object] = {}

    t1 = threading.Thread(target=search_and_merge, name="SearcherMerger",
                          args=(root, term, merged_path, stats))
    t2 = threading.Thread(target=censor_file, name="Censor",
                          args=(merged_path, banned_path, cleaned_path, stats))

    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # ---------------- Статистика на экран (в консоль) ----------------
    print("\n=== Статистика выполненных операций ===")
    print(f"Директория обхода:       {root}")
    print(f"Искомое слово:           {term!r}")
    print(f"Файл запрещённых слов:   {banned_path}")
    print(f"Файл объединённый:       {merged_path}   ({human_size(stats.get('merged_size', 0))})")
    print(f"Файл очищенный:          {cleaned_path}  ({human_size(stats.get('cleaned_size', 0))})")
    print(f"Файлов просмотрено:      {stats.get('files_scanned', 0)}")
    print(f"Файлов с совпадениями:   {stats.get('files_matched', 0)}")
    print(f"Всего замен (цензура):   {stats.get('replacements_total', 0)}")
    if stats.get("replacements_by_word"):
        print("Замен по словам:")
        for w, c in sorted(stats["replacements_by_word"].items(), key=lambda x: (-x[1], x[0])):
            print(f"  - {w}: {c}")
    print("\nВремя:")
    print("— Поиск и слияние:       {:.4f} c".format(stats.get("scan_time", 0.0)))
    print("— Цензура запрещённых:   {:.4f} c".format(stats.get("censor_time", 0.0)))

if __name__ == "__main__":
    main()
