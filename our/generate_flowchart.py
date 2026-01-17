#!/usr/bin/env python3
"""
Генератор Mermaid Flowchart из algorithms.yaml

Использование:
    python generate_flowchart.py [OPTIONS]

Опции:
    --project PROJECT   Имя проекта (avito → avito_library/)
    --wave N, -w N      Фильтр по волне: только шаги с task="N.*"
    --pack NAME, -p     Фильтр по PACK: только шаги с pack="pack-name"
    --all, -a           Показать все алгоритмы включая hidden: true
    --validate, -v      Только проверка связности (без генерации)
    --force, -f         Принудительная генерация даже при ошибках
    --code-detail, -cd  Режим детализации: рендерить из code_details/
                        Без аргумента — все YAML из code_details/
                        С файлом — только указанный (task-3.2.yaml, wave-3.yaml)

Примеры:
    python generate_flowchart.py                        # Полная диаграмма
    python generate_flowchart.py --wave 3               # Только волна 3
    python generate_flowchart.py --pack pack-avito-fetch  # Только PACK
    python generate_flowchart.py --validate             # Проверка связности
    python generate_flowchart.py --code-detail          # Все детальные из code_details/
    python generate_flowchart.py --code-detail task-3.2.yaml  # Конкретный файл
"""

import yaml
import argparse
import sys
from pathlib import Path
from typing import Any, Dict, Set, List, Tuple, Optional
from collections import defaultdict


# ═══════════════════════════════════════════════════════════════
# АРГУМЕНТЫ
# ═══════════════════════════════════════════════════════════════

def parse_args():
    parser = argparse.ArgumentParser(description='Генерация Mermaid flowchart из YAML')
    parser.add_argument('--project', type=str, default=None,
                        help='Имя проекта (avito, ...)')
    parser.add_argument('--all', '-a', action='store_true',
                        help='Показать все алгоритмы включая infrastructure (hidden: true)')
    parser.add_argument('--wave', '-w', type=int, default=None,
                        help='Фильтр по волне: показать только шаги с task="N.*"')
    parser.add_argument('--pack', '-p', type=str, default=None,
                        help='Фильтр по PACK: показать только шаги с pack="pack-name"')
    parser.add_argument('--validate', '-v', action='store_true',
                        help='Только проверка связности (без генерации)')
    parser.add_argument('--force', '-f', action='store_true',
                        help='Принудительная генерация даже при изоляции (по умолчанию блокируется!)')
    parser.add_argument('--json', action='store_true',
                        help='Вывод результата в JSON')
    parser.add_argument('--code-detail', '-cd', nargs='?', const='ALL', default=None,
                        metavar='FILE',
                        help='Режим детализации: без аргумента — все из code_details/, с файлом — только указанный')
    return parser.parse_args()


# ═══════════════════════════════════════════════════════════════
# КОНФИГУРАЦИЯ
# ═══════════════════════════════════════════════════════════════

BASE_DIR = Path(__file__).parent

# Пути определяются при запуске как скрипт, не при импорте как модуль
YAML_PATH = None
OUTPUT_PATH = None

# args инициализируется только при запуске как скрипт (в main)
args = None


def _configure_paths(project: str = None):
    """Конфигурирует пути к файлам на основе проекта."""
    global YAML_PATH, OUTPUT_PATH
    if project == "avito":
        YAML_PATH = BASE_DIR / "avito_library" / "algorithms.yaml"
        OUTPUT_PATH = BASE_DIR / "avito_library" / "FLOWCHART.md"
    else:
        # Дефолтный проект
        YAML_PATH = BASE_DIR / "algorithms.yaml"
        OUTPUT_PATH = BASE_DIR / "FLOWCHART.md"

# Формы узлов по типу
NODE_SHAPES = {
    "start": ('[["{text}"]]', "startNode"),
    "process": ('["{text}"]', "processNode"),
    "decision": ('{{"{text}"}}', "decisionNode"),
    "error": ('["{text}"]', "errorNode"),
    "exit": ('(["{text}"])', "exitNode"),
    "warning": ('["{text}"]', "warningNode"),
    "overview": ('(["{text}"])', "overviewNode"),  # Для algorithm overview
}

# Дефолтные стили: тёмные цвета + оранжевая обводка + выравнивание слева
DEFAULT_STYLES = {
    "start": "fill:#2d3748,color:#e2e8f0,stroke:#e07020,stroke-width:2px,text-align:left",
    "process": "fill:#1a202c,color:#e2e8f0,stroke:#e07020,stroke-width:1px,text-align:left",
    "decision": "fill:#2d3748,color:#e2e8f0,stroke:#e07020,stroke-width:2px,text-align:left",
    "error": "fill:#4a2020,color:#feb2b2,stroke:#e07020,stroke-width:2px,text-align:left",
    "exit": "fill:#1a202c,color:#a0aec0,stroke:#e07020,stroke-width:1px,text-align:left",
    "warning": "fill:#3d3d20,color:#ecc94b,stroke:#e07020,stroke-width:2px,text-align:left",
    "boundary": "fill:#1a365d,color:#90cdf4,stroke:#4299e1,stroke-width:2px,stroke-dasharray:5 5",
    "overview": "fill:#1e3a5f,color:#90cdf4,stroke:#4299e1,stroke-width:2px,stroke-dasharray:5 5,text-align:left",
}

# Маппинг номеров волн на эмодзи
# Эмодзи декоративные — просто визуально различают волны в диаграмме
# Каждый проект определяет свои волны как capability (проверяемые способности)
WAVE_EMOJIS = {
    1: "🔵",
    2: "🟢",
    3: "🟠",
    4: "🟡",
    5: "🔴",
    6: "🟣",
    7: "⚪",
    8: "🟤",
    9: "⚫",
}
WAVE_EMOJI_FALLBACK = "🔘"  # Для волн > 9


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ
# ═══════════════════════════════════════════════════════════════

def load_yaml() -> dict:
    """Загрузить algorithms.yaml"""
    with open(YAML_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def is_flat_structure(data: dict) -> bool:
    """Определить формат YAML: плоский (steps:) или иерархический (algorithms:).

    Плоский формат (НОВЫЙ):
        steps:
          orchestrator-start: {...}
          kb-check-start: {...}

    Иерархический формат (СТАРЫЙ):
        algorithms:
          orchestrator:
            steps:
              start: {...}
    """
    # Если есть steps на верхнем уровне — это новый формат
    if 'steps' in data and isinstance(data.get('steps'), dict):
        # Проверяем что это не пустой steps внутри algorithms
        if 'algorithms' in data:
            # Оба есть — приоритет новому формату
            return True
        return True
    return False


def normalize_to_flat(data: dict) -> dict:
    """Нормализовать данные к плоской структуре.

    Если данные уже в плоском формате — возвращаем как есть.
    Если в иерархическом — конвертируем на лету.

    Returns:
        Dict с полем 'steps' в плоском формате
    """
    if is_flat_structure(data):
        return data

    # Конвертируем из иерархического формата
    algorithms = data.get('algorithms', {})
    flat_steps = {}

    for alg_name, alg_data in algorithms.items():
        if not isinstance(alg_data, dict) or 'steps' not in alg_data:
            continue

        for step_name, step_data in alg_data['steps'].items():
            # Новое имя: algorithm-step
            new_name = f"{alg_name}-{step_name}"
            new_step = dict(step_data)

            # Конвертируем flow ссылки
            if 'flow' in new_step:
                new_flow = []
                for flow_item in new_step['flow']:
                    if isinstance(flow_item, str):
                        new_flow.append(_convert_flow_ref(flow_item, alg_name))
                    elif isinstance(flow_item, dict):
                        new_item = {}
                        for key, value in flow_item.items():
                            new_key = _convert_flow_ref(key, alg_name)
                            new_item[new_key] = value
                        new_flow.append(new_item)
                    else:
                        new_flow.append(flow_item)
                new_step['flow'] = new_flow

            # Сохраняем оригинальное имя алгоритма для маркеров @alg:
            new_step['_original_alg'] = alg_name
            new_step['_original_step'] = step_name

            flat_steps[new_name] = new_step

    # Собираем результат
    result = {}
    if 'meta' in data:
        result['meta'] = data['meta']
    if 'principles' in data:
        result['principles'] = data['principles']
    result['steps'] = flat_steps
    if 'docs' in data:
        result['docs'] = data['docs']

    return result


def _convert_flow_ref(ref: str, current_algorithm: str) -> str:
    """Конвертировать ссылку flow из старого формата в новый.

    orchestrator/start → orchestrator-start
    init-session → {current_algorithm}-init-session
    """
    if "/" in ref:
        # Кросс-ссылка: algorithm/step → algorithm-step
        alg_name, step_name = ref.split("/", 1)
        return f"{alg_name}-{step_name}"
    else:
        # Локальная ссылка → current_algorithm-step
        return f"{current_algorithm}-{ref}"


def make_node_id(algorithm_or_step_id: str, step: str = None) -> str:
    """Создать уникальный ID узла.

    Поддерживает два формата вызова:
    - make_node_id("orchestrator-start") — плоская структура
    - make_node_id("orchestrator", "start") — иерархическая структура (для backend)

    Args:
        algorithm_or_step_id: Полное имя шага ИЛИ имя алгоритма (если step указан)
        step: Имя шага внутри алгоритма (опционально)

    Returns:
        ID узла в верхнем регистре с _ вместо - (например "ORCHESTRATOR_START")
    """
    if step is not None:
        # Иерархический формат: make_node_id("orchestrator", "start")
        full_id = f"{algorithm_or_step_id}-{step}"
    else:
        # Плоский формат: make_node_id("orchestrator-start")
        full_id = algorithm_or_step_id

    return full_id.upper().replace('-', '_')


def escape_mermaid_text(text: str) -> str:
    """Экранировать ВСЕ проблемные символы для Mermaid"""
    # Порядок важен! Сначала многосимвольные, потом односимвольные

    # Защищаем <br> - заменяем на placeholder
    text = text.replace("<br>", "%%BR%%")

    # Удалить кавычки (конфликтуют с синтаксисом)
    text = text.replace("'", "")
    text = text.replace('"', "")

    # Символы стрелок (ВАЖНО: сначала длинные, потом короткие)
    text = text.replace("-->", " - ")
    text = text.replace("->", " - ")
    text = text.replace("<--", " - ")
    text = text.replace("<-", " - ")
    text = text.replace("=>", " - ")

    # Unicode стрелки и символы
    text = text.replace("→", " - ")
    text = text.replace("←", " - ")
    text = text.replace("×", "x")
    text = text.replace("≥", ">=")
    text = text.replace("≤", "<=")
    text = text.replace("≠", "!=")

    # Угловые скобки - заменяем на понятные символы
    text = text.replace(">=", " ≥ ")   # больше или равно
    text = text.replace("<=", " ≤ ")   # меньше или равно
    text = text.replace("<", " меньше ")   # меньше
    text = text.replace(">", " больше ")   # больше

    # Фигурные скобки (резервированы для decision ромбов)
    text = text.replace("{", "(")
    text = text.replace("}", ")")

    # Убираем code blocks которые могут быть в описаниях
    text = text.replace("```python", "")
    text = text.replace("```sql", "")
    text = text.replace("```", "")

    # Восстанавливаем <br>
    text = text.replace("%%BR%%", "<br>")

    return text


def parse_task(task: str) -> Tuple[Optional[int], Optional[int]]:
    """Парсинг поля task: "X.Y" → (wave_num, task_num).

    Args:
        task: Строка вида "2.3", "10.15", etc.

    Returns:
        (wave_num, task_num) или (None, None) если формат неверный
    """
    if not task or not isinstance(task, str):
        return None, None

    parts = task.split(".")
    if len(parts) != 2:
        return None, None

    try:
        wave_num = int(parts[0])
        task_num = int(parts[1])
        return wave_num, task_num
    except ValueError:
        return None, None


def get_wave_marker(task: str, pack: str = "") -> str:
    """Получить маркер волны из поля task с опциональным PACK.

    Формат: "🟢 2.3 |" для task="2.3"
    Формат: "🟢 2.3 📦web-search |" для task="2.3", pack="pack-web-search"

    Args:
        task: Значение поля task (например "2.3")
        pack: Значение поля pack (например "pack-web-search")

    Returns:
        Маркер вида "🟢 2.3 |" или "🟢 2.3 📦pack-name |"
    """
    wave_num, task_num = parse_task(task)

    if wave_num is None:
        return ""

    emoji = WAVE_EMOJIS.get(wave_num, WAVE_EMOJI_FALLBACK)

    # Добавляем PACK если указан
    if pack:
        # Убираем префикс "pack-" для компактности
        pack_short = pack[5:] if pack.startswith("pack-") else pack
        return f"{emoji} {task} 📦{pack_short} |"

    return f"{emoji} {task} |"


def smart_wrap(text: str, max_width: int = 60, min_tail: int = 20) -> str:
    """Умный перенос текста по ширине с защитой от коротких строк.

    Args:
        text: Текст для переноса
        max_width: Максимальная ширина строки (default 60)
        min_tail: Минимальная длина последней строки (default 20)

    Алгоритм:
    1. Накапливает слова пока строка < max_width
    2. После формирования всех строк проверяет "хвост"
    3. Если последняя строка < min_tail — забирает слова с предыдущей
    """
    words = text.split()
    if not words:
        return ""

    lines = []
    current_line = []
    current_length = 0

    for word in words:
        word_len = len(word)
        space = 1 if current_line else 0
        new_length = current_length + word_len + space

        if new_length > max_width and current_line:
            lines.append(current_line)
            current_line = [word]
            current_length = word_len
        else:
            current_line.append(word)
            current_length = new_length

    if current_line:
        lines.append(current_line)

    # Защита от коротких "хвостов"
    # Если последняя строка слишком короткая — забираем слова с предыдущей
    while len(lines) > 1:
        last_line = lines[-1]
        last_len = sum(len(w) for w in last_line) + len(last_line) - 1

        if last_len >= min_tail:
            break  # Хвост достаточно длинный

        # Забираем последнее слово с предыдущей строки
        prev_line = lines[-2]
        if len(prev_line) <= 1:
            break  # Нельзя забрать — останется пустая строка

        word_to_move = prev_line.pop()
        last_line.insert(0, word_to_move)

        # Если предыдущая строка опустела — удаляем
        if not prev_line:
            lines.pop(-2)

    return "<br>".join(" ".join(line) for line in lines)


def parse_description(desc: str) -> list:
    """Парсинг description в структурированные блоки.

    Распознаёт:
    - Абзацы (текст до пустой строки)
    - Списки с маркером "- " или "* "
    - Нумерованные списки "1. ", "2. "

    Returns:
        Список блоков: [
            {"type": "paragraph", "text": "..."},
            {"type": "list", "items": ["item1", "item2"]},
            {"type": "paragraph", "text": "..."},
        ]
    """
    lines = desc.strip().split("\n")
    blocks = []
    current_paragraph = []
    current_list = []

    def flush_paragraph():
        nonlocal current_paragraph
        if current_paragraph:
            text = " ".join(current_paragraph)
            blocks.append({"type": "paragraph", "text": text})
            current_paragraph = []

    def flush_list():
        nonlocal current_list
        if current_list:
            blocks.append({"type": "list", "items": current_list})
            current_list = []

    for line in lines:
        stripped = line.strip()

        # Пустая строка — разделитель
        if not stripped:
            flush_list()
            flush_paragraph()
            continue

        # Маркер списка: "- " или "* "
        if stripped.startswith("- ") or stripped.startswith("* "):
            flush_paragraph()
            item_text = stripped[2:].strip()
            current_list.append(item_text)
            continue

        # Нумерованный список: "1. ", "2. ", etc
        if len(stripped) > 2 and stripped[0].isdigit() and stripped[1] == '.' and stripped[2] == ' ':
            flush_paragraph()
            item_text = stripped[3:].strip()
            current_list.append(item_text)
            continue

        # Более длинные номера: "10. ", "99. "
        if len(stripped) > 3 and stripped[:2].isdigit() and stripped[2] == '.' and stripped[3] == ' ':
            flush_paragraph()
            item_text = stripped[4:].strip()
            current_list.append(item_text)
            continue

        # Обычная строка — часть абзаца
        flush_list()
        current_paragraph.append(stripped)

    # Финальный flush
    flush_list()
    flush_paragraph()

    return blocks


def get_impl_status_icon(step_data: dict) -> str:
    """Определить текстовый статус реализации.

    [ГОТОВО] = impl_status: full + verified: true
    [РЕАЛИЗОВАНО] = impl_status: full + verified: false (нужна проверка)
    [ЧАСТИЧНО] = impl_status: partial
    [ЗАГЛУШКА] = impl_status: mock | none
    "" = нет file: (не нужен статус)
    """
    # Если нет file: — это теоретический шаг, статус не нужен
    if "file" not in step_data:
        return ""

    impl_status = step_data.get("impl_status", "none")
    verified = step_data.get("verified", False)

    if impl_status == "full" and verified:
        return "[ГОТОВО]"
    elif impl_status == "full" and not verified:
        return "[РЕАЛИЗОВАНО]"
    elif impl_status == "partial":
        return "[ЧАСТИЧНО]"
    elif impl_status in ("mock", "none") or impl_status is None:
        return "[ЗАГЛУШКА]"

    return ""


def format_node_text(step_data: dict, alg_name: str = "", step_name: str = "", max_width: int = 60, min_tail: int = 20) -> str:
    """Форматировать текст узла из данных шага.

    Умный парсинг description:
    - Распознаёт абзацы (разделённые пустой строкой)
    - Распознаёт списки (- или 1. 2. 3.)
    - Сохраняет структуру при рендеринге
    - Защита от коротких "хвостов" (1-2 слова на строке)

    Формат заголовка: 🟢 2.1 | [ГОТОВО] 📚 **title**
    - Маркер волны (если есть task)
    - Статус реализации (если есть file + impl_status)
    - Индикатор документации (если есть docs)
    - Заголовок жирным
    """
    parts = []

    # Заголовок (всегда на отдельной строке)
    title = step_data.get("title", "")
    if title:
        header_parts = []

        # 1. Маркер волны + PACK (если есть task)
        task = step_data.get("task", "")
        pack = step_data.get("pack", "")
        wave_marker = get_wave_marker(task, pack)
        if wave_marker:
            header_parts.append(wave_marker)

        # 2. Статус реализации (если есть file)
        impl_icon = get_impl_status_icon(step_data)
        if impl_icon:
            header_parts.append(impl_icon)

        # 3. Иконка документации
        if step_data.get("docs"):
            header_parts.append("📚")

        # 4. Заголовок жирным
        header_parts.append(f"**{title}**")

        parts.append(" ".join(header_parts))

    # Маркер для поиска в коде (показываем @alg: вместо имени файла)
    if "file" in step_data and alg_name and step_name:
        # Формат: @alg: algorithm/step — можно искать grep'ом в коде
        parts.append(f"📁 @alg: {alg_name}/{step_name}")

    # Описание с умным парсингом структуры
    if "description" in step_data:
        desc = step_data["description"].strip()
        blocks = parse_description(desc)

        desc_parts = []
        for block in blocks:
            if block["type"] == "paragraph":
                # Абзац — переносим по ширине
                wrapped = smart_wrap(block["text"], max_width=max_width, min_tail=min_tail)
                desc_parts.append(wrapped)

            elif block["type"] == "list":
                # Список — каждый элемент с маркером •
                list_lines = []
                for item in block["items"]:
                    # Переносим длинные элементы списка
                    if len(item) > max_width - 2:  # -2 для "• "
                        wrapped_item = smart_wrap(item, max_width=max_width - 2, min_tail=min_tail)
                        # Первая строка с маркером, остальные с отступом
                        item_lines = wrapped_item.split("<br>")
                        item_lines[0] = f"• {item_lines[0]}"
                        for i in range(1, len(item_lines)):
                            item_lines[i] = f"  {item_lines[i]}"
                        list_lines.append("<br>".join(item_lines))
                    else:
                        list_lines.append(f"• {item}")
                desc_parts.append("<br>".join(list_lines))

        # Блоки разделяем одинарным переносом
        if desc_parts:
            parts.append("<br>".join(desc_parts))

    # Impl (техническая реализация) — отделяем линией
    if "impl" in step_data:
        impl = step_data["impl"].strip()
        # Показываем ВСЕ строки impl
        impl_lines = impl.split("\n")
        impl_text = "<br>".join(line.strip() for line in impl_lines if line.strip())
        if impl_text:
            parts.append("─────────────────────")  # Разделитель
            parts.append(f"**impl:**<br>{impl_text}")

    # Title и description разделяем <br>
    return "<br>".join(parts)


def resolve_step_reference_flat(ref: str, all_steps: dict) -> str | None:
    """Разрешить ссылку на шаг в плоской структуре.

    В плоской структуре ref уже является полным именем шага.
    """
    if ref in all_steps:
        return make_node_id(ref)
    return None


def generate_mermaid(data: dict, show_all: bool = False, wave_filter: Optional[int] = None, pack_filter: Optional[str] = None) -> str:
    """Генерировать Mermaid код - ОДИН БЛОК со всеми шагами.

    Args:
        data: Данные из algorithms.yaml (плоский формат steps:)
        show_all: Если True, показывать все шаги включая hidden: true
        wave_filter: Если указано, показывать только шаги с task="N.*"
        pack_filter: Если указано, показывать только шаги с pack="pack-name"
    """
    # Нормализуем к плоской структуре
    normalized = normalize_to_flat(data)
    all_steps = normalized.get("steps", {})

    # wrappingWidth: ширина текста до переноса (default 200)
    # padding: внутренний отступ узла (default 15)
    init_config = "%%{init: {'flowchart': {'wrappingWidth': 530, 'padding': 25}} }%%"

    # Заголовок зависит от фильтра
    if pack_filter is not None:
        header = f"# FLOWCHART — PACK {pack_filter} 📦"
    elif wave_filter is not None:
        emoji = WAVE_EMOJIS.get(wave_filter, WAVE_EMOJI_FALLBACK)
        header = f"# FLOWCHART — Волна {wave_filter} {emoji}"
    else:
        header = "# FLOWCHART"

    lines = [header, "", "```mermaid", init_config, "flowchart TD"]

    # Фильтрация: по умолчанию скрываем hidden: true
    if show_all:
        steps = all_steps
    else:
        steps = {
            name: step_data
            for name, step_data in all_steps.items()
            if not step_data.get("hidden", False)
        }

    # Всегда используем дефолтные стили из скрипта
    styles = DEFAULT_STYLES

    # Собираем все узлы и связи
    edges: list[tuple[str, str, str]] = []
    node_types: dict[str, list[str]] = {t: [] for t in NODE_SHAPES}

    # Для фильтрации по волне или PACK: собираем ID шагов
    wave_step_ids: Set[str] = set()
    pack_step_ids: Set[str] = set()

    # Для граничных связей при фильтрации
    boundary_entries: Set[str] = set()  # Узлы с входящими извне
    boundary_exits: Set[str] = set()    # Узлы с исходящими наружу
    boundary_entry_sources: Dict[str, Set[str]] = defaultdict(set)  # target -> set of source waves/packs
    boundary_exit_targets: Dict[str, Set[str]] = defaultdict(set)   # source -> set of target waves/packs

    # Первый проход: собираем все ID шагов текущей волны
    if wave_filter is not None:
        for step_name, step_data in steps.items():
            task = step_data.get("task", "")
            wave_num, _ = parse_task(task)
            if wave_num == wave_filter:
                node_id = make_node_id(step_name)
                wave_step_ids.add(node_id)
        # Предупреждение если волна не найдена
        if not wave_step_ids:
            lines.append(f"")
            lines.append(f"    %% ⚠️ Волна {wave_filter} не найдена! Проверьте номер.")
            lines.append(f"")

    # Первый проход: собираем все ID шагов текущего PACK
    if pack_filter is not None:
        for step_name, step_data in steps.items():
            pack = step_data.get("pack", "")
            if pack == pack_filter:
                node_id = make_node_id(step_name)
                pack_step_ids.add(node_id)
        # Предупреждение если PACK не найден
        if not pack_step_ids:
            lines.append(f"")
            lines.append(f"    %% ⚠️ PACK '{pack_filter}' не найден! Проверьте название.")
            lines.append(f"")

    # Второй проход: собираем ВСЕ связи и определяем граничные
    # Формат: (from_id, to_id, label, source_wave, target_wave, source_pack, target_pack)
    all_edges_for_boundary: list[tuple[str, str, str, Optional[int], Optional[int], Optional[str], Optional[str]]] = []
    for step_name, step_data in steps.items():
        node_id = make_node_id(step_name)
        source_task = step_data.get("task", "")
        source_wave, _ = parse_task(source_task)
        source_pack = step_data.get("pack", "")

        if "flow" in step_data:
            for flow_item in step_data["flow"]:
                if isinstance(flow_item, str):
                    target_ref = flow_item
                    label = ""
                elif isinstance(flow_item, dict):
                    target_ref = list(flow_item.keys())[0]
                    condition_data = flow_item[target_ref]
                    if isinstance(condition_data, dict):
                        label = condition_data.get("label", "")
                    elif isinstance(condition_data, str):
                        label = condition_data
                    else:
                        label = ""
                else:
                    continue

                target_id = resolve_step_reference_flat(target_ref, steps)
                if not target_id:
                    continue

                # Определяем волну и pack цели
                target_step_data = steps.get(target_ref, {})
                t_task = target_step_data.get("task", "")
                target_wave, _ = parse_task(t_task)
                target_pack = target_step_data.get("pack", "")

                all_edges_for_boundary.append((node_id, target_id, label, source_wave, target_wave, source_pack, target_pack))

    # Определяем граничные связи для волны
    if wave_filter is not None:
        for from_id, to_id, label, source_wave, target_wave, source_pack, target_pack in all_edges_for_boundary:
            from_in_wave = from_id in wave_step_ids
            to_in_wave = to_id in wave_step_ids

            # Входящая в волну извне
            if not from_in_wave and to_in_wave:
                boundary_entries.add(to_id)
                if source_wave is not None:
                    boundary_entry_sources[to_id].add(f"W{source_wave}")

            # Исходящая из волны наружу
            if from_in_wave and not to_in_wave:
                boundary_exits.add(from_id)
                if target_wave is not None:
                    boundary_exit_targets[from_id].add(f"W{target_wave}")

    # Определяем граничные связи для PACK
    if pack_filter is not None:
        for from_id, to_id, label, source_wave, target_wave, source_pack, target_pack in all_edges_for_boundary:
            from_in_pack = from_id in pack_step_ids
            to_in_pack = to_id in pack_step_ids

            # Входящая в PACK извне
            if not from_in_pack and to_in_pack:
                boundary_entries.add(to_id)
                if source_pack:
                    boundary_entry_sources[to_id].add(source_pack)
                elif source_wave is not None:
                    boundary_entry_sources[to_id].add(f"W{source_wave}")

            # Исходящая из PACK наружу
            if from_in_pack and not to_in_pack:
                boundary_exits.add(from_id)
                if target_pack:
                    boundary_exit_targets[from_id].add(target_pack)
                elif target_wave is not None:
                    boundary_exit_targets[from_id].add(f"W{target_wave}")

    # Фильтруем шаги по волне или PACK (если указан фильтр)
    steps_to_render = []
    for step_name, step_data in steps.items():
        # Фильтр по PACK имеет приоритет
        if pack_filter is not None:
            pack = step_data.get("pack", "")
            if pack != pack_filter:
                continue  # Пропускаем шаги не из этого PACK
        elif wave_filter is not None:
            task = step_data.get("task", "")
            wave_num, _ = parse_task(task)
            if wave_num != wave_filter:
                continue  # Пропускаем шаги не из этой волны
        steps_to_render.append((step_name, step_data))

    # Группируем шаги по модулю (первая часть имени до первого '-')
    # Для комментариев-разделителей
    current_module = None

    for step_name, step_data in steps_to_render:
        # Определяем модуль из имени шага (первая часть до '-')
        module_name = step_name.split('-')[0] if '-' in step_name else step_name

        # Добавляем разделитель при смене модуля
        if module_name != current_module:
            current_module = module_name
            lines.append(f"")
            lines.append(f"    %% === {module_name.upper()} ===")
            lines.append(f"")

        node_id = make_node_id(step_name)

        # При отсутствии фильтров собираем все ID для связей
        if wave_filter is None and pack_filter is None:
            wave_step_ids.add(node_id)
        # При наличии фильтров wave_step_ids/pack_step_ids уже заполнены в первом проходе

        node_type = step_data.get("type", "process")

        # Для маркеров @alg: используем оригинальные имена если есть, иначе парсим из step_name
        orig_alg = step_data.get('_original_alg', '')
        orig_step = step_data.get('_original_step', '')
        if not orig_alg and '-' in step_name:
            # Парсим из нового формата: module-step-name → module, step-name
            parts = step_name.split('-', 1)
            orig_alg = parts[0]
            orig_step = parts[1] if len(parts) > 1 else step_name
        node_text = format_node_text(step_data, orig_alg, orig_step)
        node_text = escape_mermaid_text(node_text)

        # Форма узла
        shape_template, class_name = NODE_SHAPES.get(node_type, NODE_SHAPES["process"])
        node_def = f"{node_id}{shape_template.format(text=node_text)}"

        lines.append(f"    {node_def}")

        # Запоминаем тип для стилей
        if node_type in node_types:
            node_types[node_type].append(node_id)

        # Обрабатываем flow (связи)
        if "flow" in step_data:
            for flow_item in step_data["flow"]:
                if isinstance(flow_item, str):
                    target_id = resolve_step_reference_flat(flow_item, steps)
                    if target_id:
                        edges.append((node_id, target_id, ""))
                elif isinstance(flow_item, dict):
                    for target, condition_data in flow_item.items():
                        target_id = resolve_step_reference_flat(target, steps)
                        if target_id:
                            label = ""
                            if isinstance(condition_data, dict):
                                label = condition_data.get("label", "")
                            elif isinstance(condition_data, str):
                                label = condition_data
                            edge = (node_id, target_id, label)
                            if edge not in edges:
                                edges.append(edge)

    # Добавляем граничные узлы при фильтрации по волне
    if wave_filter is not None and (boundary_entries or boundary_exits):
        lines.append(f"")
        lines.append(f"    %% === ГРАНИЧНЫЕ ТОЧКИ (связи с другими волнами) ===")
        lines.append(f"")

        # Входные точки
        for entry_node in sorted(boundary_entries):
            sources = boundary_entry_sources.get(entry_node, set())
            sources_str = ", ".join(sorted(sources)) if sources else "другие волны"
            stub_id = f"ENTRY_{entry_node}"
            lines.append(f'    {stub_id}(["⬅️ из {sources_str}"])')
            if "boundary" not in node_types:
                node_types["boundary"] = []
            node_types["boundary"].append(stub_id)
            edges.append((stub_id, entry_node, ""))

        # Выходные точки
        for exit_node in sorted(boundary_exits):
            targets = boundary_exit_targets.get(exit_node, set())
            targets_str = ", ".join(sorted(targets)) if targets else "другие волны"
            stub_id = f"EXIT_{exit_node}"
            lines.append(f'    {stub_id}(["➡️ в {targets_str}"])')
            if "boundary" not in node_types:
                node_types["boundary"] = []
            node_types["boundary"].append(stub_id)
            edges.append((exit_node, stub_id, ""))

        # Добавляем stub IDs в wave_step_ids чтобы связи отобразились
        for entry_node in boundary_entries:
            wave_step_ids.add(f"ENTRY_{entry_node}")
        for exit_node in boundary_exits:
            wave_step_ids.add(f"EXIT_{exit_node}")

    # Добавляем граничные узлы при фильтрации по PACK
    if pack_filter is not None and (boundary_entries or boundary_exits):
        lines.append(f"")
        lines.append(f"    %% === ГРАНИЧНЫЕ ТОЧКИ (связи с другими PACK) ===")
        lines.append(f"")

        # Входные точки
        for entry_node in sorted(boundary_entries):
            sources = boundary_entry_sources.get(entry_node, set())
            sources_str = ", ".join(sorted(sources)) if sources else "другие PACK"
            stub_id = f"ENTRY_{entry_node}"
            lines.append(f'    {stub_id}(["⬅️ из {sources_str}"])')
            if "boundary" not in node_types:
                node_types["boundary"] = []
            node_types["boundary"].append(stub_id)
            edges.append((stub_id, entry_node, ""))

        # Выходные точки
        for exit_node in sorted(boundary_exits):
            targets = boundary_exit_targets.get(exit_node, set())
            targets_str = ", ".join(sorted(targets)) if targets else "другие PACK"
            stub_id = f"EXIT_{exit_node}"
            lines.append(f'    {stub_id}(["➡️ в {targets_str}"])')
            if "boundary" not in node_types:
                node_types["boundary"] = []
            node_types["boundary"].append(stub_id)
            edges.append((exit_node, stub_id, ""))

        # Добавляем stub IDs в pack_step_ids чтобы связи отобразились
        for entry_node in boundary_entries:
            pack_step_ids.add(f"ENTRY_{entry_node}")
        for exit_node in boundary_exits:
            pack_step_ids.add(f"EXIT_{exit_node}")

    # Добавляем связи
    lines.append(f"")
    lines.append(f"    %% === СВЯЗИ ===")
    lines.append(f"")

    for from_id, to_id, label in edges:
        # При фильтрации по PACK показываем только связи внутри PACK
        if pack_filter is not None:
            if from_id not in pack_step_ids or to_id not in pack_step_ids:
                continue
        # При фильтрации по волне показываем только связи внутри волны
        elif wave_filter is not None:
            if from_id not in wave_step_ids or to_id not in wave_step_ids:
                continue

        if label:
            label = escape_mermaid_text(label)
            lines.append(f'    {from_id} -->|"{label}"| {to_id}')
        else:
            lines.append(f"    {from_id} --> {to_id}")

    # Добавляем стили
    lines.append(f"")
    lines.append(f"    %% === СТИЛИ ===")
    lines.append(f"")

    for style_name, style_value in styles.items():
        class_name = f"{style_name}Node"
        lines.append(f"    classDef {class_name} {style_value}")

    lines.append(f"")
    for type_name, node_ids in node_types.items():
        if node_ids:
            class_name = f"{type_name}Node"
            ids_str = ",".join(node_ids)
            lines.append(f"    class {ids_str} {class_name}")

    lines.append("```")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════
# CODE-DETAIL РЕЖИМ
# ═══════════════════════════════════════════════════════════════

def render_code_detail_file(yaml_path: Path, output_path: Path) -> Tuple[bool, bool]:
    """Рендерить один YAML файл из code_details/ в Mermaid.

    Использует ТУ ЖЕ логику валидации что и основной режим:
    1. Валидация связности (analyze_connectivity)
    2. Отчёт о связности (print_connectivity_report)
    3. Блокировка при изоляции — ОБЯЗАТЕЛЬНО исправить YAML!

    НЕ использует валидацию волн (task/pack отсутствуют в code-detail YAML).

    Args:
        yaml_path: Путь к YAML файлу
        output_path: Путь для сохранения .md файла

    Returns:
        Tuple[success, has_isolated]:
        - success: True если файл успешно сгенерирован
        - has_isolated: True если есть изолированные узлы
    """
    if not yaml_path.exists():
        print(f"  ✗ Файл не найден: {yaml_path}")
        return False, False

    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except Exception as e:
        print(f"  ✗ Ошибка чтения {yaml_path}: {e}")
        return False, False

    if not data:
        print(f"  ✗ Пустой файл: {yaml_path}")
        return False, False

    # ═══════════════════════════════════════════════════════════════
    # ВАЛИДАЦИЯ СВЯЗНОСТИ (как в основном режиме!)
    # ═══════════════════════════════════════════════════════════════
    include_hidden = args.all
    result = analyze_connectivity(data, include_hidden=include_hidden)
    print_connectivity_report(result)

    has_isolated = not result["is_valid"]

    # Блокировка при изоляции — ОБЯЗАТЕЛЬНО исправить YAML!
    if has_isolated:
        print()
        print(colored("╔════════════════════════════════════════════════════════════╗", Colors.RED))
        print(colored("║  БЛОКИРОВКА: Есть изолированные узлы!                      ║", Colors.RED))
        print(colored("║                                                            ║", Colors.RED))
        print(colored("║  Исправь YAML — добавь flow-связи к изолированным узлам    ║", Colors.RED))
        print(colored("╚════════════════════════════════════════════════════════════╝", Colors.RED))
        print()
        return False, True

    # ═══════════════════════════════════════════════════════════════
    # ГЕНЕРАЦИЯ MERMAID
    # ═══════════════════════════════════════════════════════════════

    # Получаем meta информацию для заголовка
    meta = data.get("meta", {})
    source_type = meta.get("type", "unknown")
    source = meta.get("source", yaml_path.stem)

    # Генерируем Mermaid используя существующую функцию
    # code_details YAML имеет тот же формат что и algorithms.yaml
    # По умолчанию скрываем hidden: true, --all для показа всех
    mermaid_code = generate_mermaid(data, show_all=args.all)

    # Заменяем стандартный заголовок на специфичный для code-detail
    if source_type == "task":
        header = f"# CODE FLOWCHART — Task {source} 🔍"
    elif source_type == "wave":
        header = f"# CODE FLOWCHART — Wave {source} 🔍"
    elif source_type == "file":
        header = f"# CODE FLOWCHART — {source} 🔍"
    elif source_type == "module":
        header = f"# CODE FLOWCHART — {source} 🔍"
    else:
        header = f"# CODE FLOWCHART — {yaml_path.stem} 🔍"

    # Заменяем заголовок
    lines = mermaid_code.split("\n")
    if lines and lines[0].startswith("# FLOWCHART"):
        lines[0] = header
    mermaid_code = "\n".join(lines)

    # ═══════════════════════════════════════════════════════════════
    # СОХРАНЕНИЕ
    # ═══════════════════════════════════════════════════════════════
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(mermaid_code)

    # Статистика (как в основном режиме)
    normalized = normalize_to_flat(data)
    all_steps = normalized.get("steps", {})
    visible_steps = {
        name: step for name, step in all_steps.items()
        if not step.get("hidden", False) or args.all
    }

    # Подсчёт модулей
    modules = set()
    for step_name in visible_steps.keys():
        module = step_name.split('-')[0] if '-' in step_name else step_name
        modules.add(module)

    print(f"  В диаграмме: {len(modules)} модулей, {len(visible_steps)} шагов")
    print()

    return True, False


def run_code_detail_mode(code_detail_arg: str) -> int:
    """Запуск режима code-detail.

    Использует ТУ ЖЕ логику что и основной режим:
    - Валидация связности
    - Блокировка при изоляции — ОБЯЗАТЕЛЬНО исправить YAML!

    Args:
        code_detail_arg: 'ALL' для всех файлов или имя конкретного файла

    Returns:
        Exit code (0 = успех, 1 = ошибка или изоляция)
    """
    CODE_DETAILS_DIR = BASE_DIR.parent / "docs" / "code_details"

    if not CODE_DETAILS_DIR.exists():
        print(f"Директория не найдена: {CODE_DETAILS_DIR}")
        print("Создайте её и добавьте YAML файлы через скилл /code-flowchart")
        return 1

    if code_detail_arg == "ALL":
        # Рендерим все YAML файлы
        yaml_files = sorted(CODE_DETAILS_DIR.glob("*.yaml"))

        if not yaml_files:
            print(f"Нет YAML файлов в {CODE_DETAILS_DIR}")
            print("Используйте скилл /code-flowchart для создания детальных диаграмм")
            return 0

        print(f"Режим code-detail: рендеринг {len(yaml_files)} файлов из {CODE_DETAILS_DIR.name}/")
        print()

        success_count = 0
        isolated_count = 0

        for yaml_file in yaml_files:
            output_file = yaml_file.with_suffix(".md")
            print(colored(f"═══ {yaml_file.name} ═══", Colors.CYAN))
            print()

            success, has_isolated = render_code_detail_file(
                yaml_file, output_file
            )

            if success:
                print(f"  → {output_file.name} ✓")
                success_count += 1
            elif has_isolated:
                print(f"  ✗ Изолированные узлы!")
                isolated_count += 1
            else:
                print(f"  ✗ Ошибка")
            print()

        # Итоговая статистика
        print(colored("═" * 60, Colors.CYAN))
        print(f"Готово: {success_count}/{len(yaml_files)} файлов")
        if isolated_count > 0:
            print(colored(f"Заблокировано: {isolated_count} файлов с изоляцией", Colors.YELLOW))
            print(colored("Исправьте YAML — добавьте flow-связи к изолированным узлам", Colors.YELLOW))
        print(colored("═" * 60, Colors.CYAN))

        # Exit code 1 если есть изоляции
        if isolated_count > 0:
            return 1
        return 0 if success_count == len(yaml_files) else 1

    else:
        # Рендерим конкретный файл
        # Поддерживаем: task-3.2.yaml, wave-3.yaml, или полный путь
        if code_detail_arg.endswith(".yaml"):
            filename = code_detail_arg
        else:
            filename = f"{code_detail_arg}.yaml"

        yaml_path = CODE_DETAILS_DIR / filename
        output_path = yaml_path.with_suffix(".md")

        print(f"Режим code-detail: {filename}")
        print()

        success, has_isolated = render_code_detail_file(
            yaml_path, output_path
        )

        if success:
            print(f"Готово: {output_path}")
            return 0
        elif has_isolated:
            return 1  # Изоляция без --force
        else:
            return 1  # Другая ошибка


# ═══════════════════════════════════════════════════════════════
# ВАЛИДАЦИЯ СВЯЗНОСТИ
# ═══════════════════════════════════════════════════════════════

class Colors:
    """ANSI цвета для терминала."""
    RED = '\033[91m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    CYAN = '\033[96m'
    BOLD = '\033[1m'
    RESET = '\033[0m'


def colored(text: str, color: str) -> str:
    """Обернуть текст в ANSI цвет."""
    return f"{color}{text}{Colors.RESET}"


def extract_flow_targets(flow_list: list) -> List[str]:
    """
    Извлечь целевые узлы из flow списка.

    Форматы:
        - "step-name"                    → "step-name"
        - "algorithm/step"               → "algorithm/step"
        - {"step-name": "label"}         → "step-name"
    """
    targets = []
    if not flow_list:
        return targets

    for item in flow_list:
        if isinstance(item, str):
            targets.append(item)
        elif isinstance(item, dict):
            for key in item.keys():
                targets.append(key)

    return targets


def build_connectivity_graph(data: dict) -> Tuple[Dict[str, Set[str]], Dict[str, str], Optional[str]]:
    """
    Построить граф связей из algorithms.yaml.

    Поддерживает оба формата:
    - Плоский (НОВЫЙ): steps: {step-name: {...}}
    - Иерархический (СТАРЫЙ): algorithms: {alg-name: {steps: {...}}}

    Returns:
        - graph: Dict[node_id] → Set[target_node_ids]
        - node_to_module: Dict[node_id] → module_name (первая часть имени)
        - entry_point: ID точки входа (первый start узел)
    """
    # Нормализуем к плоской структуре
    normalized = normalize_to_flat(data)
    steps = normalized.get('steps', {})

    graph: Dict[str, Set[str]] = defaultdict(set)
    node_to_module: Dict[str, str] = {}
    entry_point: Optional[str] = None

    for step_name, step_data in steps.items():
        if not isinstance(step_data, dict):
            continue

        # node_id = step_name (плоская структура)
        node_id = step_name
        # Модуль = первая часть имени
        module_name = step_name.split('-')[0] if '-' in step_name else step_name
        node_to_module[node_id] = module_name

        if node_id not in graph:
            graph[node_id] = set()

        # Точка входа — первый start узел
        if entry_point is None and step_data.get('type') == 'start':
            entry_point = node_id

        # Обработать flow
        flow = step_data.get('flow', [])
        targets = extract_flow_targets(flow)

        for target in targets:
            # В плоской структуре target уже полное имя
            graph[node_id].add(target)

            if target not in graph:
                graph[target] = set()

    return dict(graph), node_to_module, entry_point


def find_reachable_nodes(graph: Dict[str, Set[str]], start: str) -> Set[str]:
    """BFS для поиска всех достижимых узлов из start."""
    if not start:
        return set()

    visited = set()
    queue = [start]

    while queue:
        node = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)

        for neighbor in graph.get(node, set()):
            if neighbor not in visited:
                queue.append(neighbor)

    return visited


def analyze_connectivity(data: dict, include_hidden: bool = False) -> dict:
    """
    Полный анализ связности algorithms.yaml.

    Поддерживает оба формата:
    - Плоский (НОВЫЙ): steps: {step-name: {...}}
    - Иерархический (СТАРЫЙ): algorithms: {alg-name: {steps: {...}}}

    ВАЖНО: Проверяет ВСЕ УЗЛЫ!
    Если хоть один узел недостижим — это ошибка.

    Args:
        data: Данные из YAML
        include_hidden: Если False, игнорировать шаги с hidden: true

    Returns:
        {
            "entry_point": str,
            "total_nodes": int,
            "reachable_nodes": int,
            "isolated_nodes": List[str],  # ВСЕ недостижимые узлы
            "isolated_by_module": Dict[str, List[str]],
            "missing_targets": List[str],
            "is_valid": bool,
            "hidden_excluded": int
        }
    """
    # Нормализуем к плоской структуре
    normalized = normalize_to_flat(data)
    all_steps = normalized.get('steps', {})

    # Фильтрация: по умолчанию исключаем hidden
    if include_hidden:
        filtered_steps = all_steps
        hidden_count = 0
    else:
        hidden_count = sum(1 for step in all_steps.values() if step.get('hidden', False))
        filtered_steps = {
            name: step_data
            for name, step_data in all_steps.items()
            if not step_data.get('hidden', False)
        }

    # Создаём отфильтрованные данные
    filtered_data = {**normalized, 'steps': filtered_steps}

    graph, node_to_module, entry_point = build_connectivity_graph(filtered_data)

    if not graph:
        return {
            "entry_point": None,
            "total_nodes": 0,
            "reachable_nodes": 0,
            "isolated_nodes": [],
            "isolated_by_module": {},
            "missing_targets": [],
            "is_valid": False,
            "hidden_excluded": hidden_count,
            "error": "Нет шагов в YAML"
        }

    # Найти достижимые узлы
    reachable = find_reachable_nodes(graph, entry_point) if entry_point else set()

    # ВСЕ узлы в графе
    all_nodes = set(graph.keys())

    # Недостижимые узлы — ЭТО ОШИБКА!
    unreachable = all_nodes - reachable
    isolated_nodes = sorted(unreachable)

    # Группировка по модулям (для отчёта)
    isolated_by_module: Dict[str, List[str]] = defaultdict(list)
    for node in unreachable:
        if node in node_to_module:
            module = node_to_module[node]
            isolated_by_module[module].append(node)

    # Битые ссылки (flow на несуществующие узлы)
    missing_targets = []
    for node, targets in graph.items():
        for target in targets:
            if target not in all_nodes:
                missing_targets.append(f"{node} → {target}")

    return {
        "entry_point": entry_point,
        "total_nodes": len(all_nodes),
        "reachable_nodes": len(reachable),
        "isolated_nodes": isolated_nodes,
        "isolated_by_module": dict(isolated_by_module),
        "missing_targets": missing_targets,
        "is_valid": len(isolated_nodes) == 0 and entry_point is not None,
        "hidden_excluded": hidden_count
    }


def filter_steps(data: dict, include_hidden: bool = False) -> dict:
    """
    Фильтрация шагов по hidden флагу.

    Поддерживает оба формата YAML (нормализует к плоскому).

    Args:
        data: Данные из algorithms.yaml
        include_hidden: Если True, включать шаги с hidden: true

    Returns:
        Отфильтрованный dict шагов (плоская структура)
    """
    normalized = normalize_to_flat(data)
    all_steps = normalized.get('steps', {})

    if include_hidden:
        return all_steps

    return {
        name: step for name, step in all_steps.items()
        if not step.get('hidden', False)
    }


def collect_step_info_flat(steps: dict) -> Dict[str, dict]:
    """
    Собрать информацию о всех шагах для валидации.

    Работает с плоской структурой steps.

    Returns:
        Dict[step_name] → {wave, task_num, task, type, title}
    """
    step_info: Dict[str, dict] = {}

    for step_name, step_data in steps.items():
        task = step_data.get("task", "")
        wave_num, task_num = parse_task(task)
        step_info[step_name] = {
            "wave": wave_num,
            "task_num": task_num,
            "task": task,
            "type": step_data.get("type", "process"),
            "title": step_data.get("title", step_name)
        }

    return step_info


def resolve_target_id_flat(target_ref: str, step_info: dict) -> Optional[str]:
    """
    Резолвинг ссылки на шаг с учётом существования в step_info.

    Для плоской структуры target_ref уже полное имя.

    Args:
        target_ref: Полное имя шага
        step_info: Словарь с информацией о шагах

    Returns:
        step_name если найден, иначе None
    """
    if target_ref in step_info:
        return target_ref
    return None


def validate_wave_closure(data: dict, include_hidden: bool = False) -> dict:
    """
    Валидация закрытости волн.

    Правило: Exit-узел должен быть в той же волне, где логика, которая к нему приводит.

    Returns:
        {
            "violations": List[dict],  # [{source, target, source_wave, target_wave}]
            "is_valid": bool
        }
    """
    steps = filter_steps(data, include_hidden)
    step_info = collect_step_info_flat(steps)

    violations = []

    # Проверяем каждый flow
    for step_name, step_data in steps.items():
        source_info = step_info.get(step_name, {})
        source_wave = source_info.get("wave")

        if source_wave is None:
            continue  # Шаг без волны — пропускаем

        flow = step_data.get("flow", [])
        targets = extract_flow_targets(flow)

        for target_ref in targets:
            # Резолвим ссылку (с проверкой существования)
            target_id = resolve_target_id_flat(target_ref, step_info)
            if target_id is None:
                continue  # Битая ссылка или hidden — проверяется в connectivity

            target_info = step_info[target_id]
            target_type = target_info.get("type")
            target_wave = target_info.get("wave")

            # Проверяем только переходы К exit-узлам
            if target_type != "exit":
                continue

            if target_wave is None:
                continue  # Exit без волны — пропускаем

            # НАРУШЕНИЕ: exit в другой волне!
            if source_wave != target_wave:
                violations.append({
                    "source": step_name,
                    "source_task": source_info.get("task"),
                    "source_title": source_info.get("title"),
                    "target": target_id,
                    "target_task": target_info.get("task"),
                    "target_title": target_info.get("title"),
                    "source_wave": source_wave,
                    "target_wave": target_wave,
                })

    return {
        "violations": violations,
        "is_valid": len(violations) == 0
    }


def validate_task_order(data: dict, include_hidden: bool = False) -> dict:
    """
    Валидация порядка task в flow.

    Правило: Если B зависит от A (flow A → B), то task A должен быть ≤ task B.
    Обратные переходы (к меньшему task) — warning.

    Returns:
        {
            "backward_flows": List[dict],  # Внутриволновые обратные переходы
            "cross_wave_backward": List[dict],  # Межволновые возвраты
            "is_valid": bool
        }
    """
    steps = filter_steps(data, include_hidden)
    step_info = collect_step_info_flat(steps)

    backward_flows = []
    cross_wave_backward = []

    for step_name, step_data in steps.items():
        source_info = step_info.get(step_name, {})
        source_wave = source_info.get("wave")
        source_task_num = source_info.get("task_num")

        if source_wave is None:
            continue

        flow = step_data.get("flow", [])
        targets = extract_flow_targets(flow)

        for target_ref in targets:
            target_id = resolve_target_id_flat(target_ref, step_info)
            if target_id is None:
                continue

            target_info = step_info[target_id]
            target_wave = target_info.get("wave")
            target_task_num = target_info.get("task_num")

            if target_wave is None:
                continue

            # Межволновой возврат (W3 → W1)
            if target_wave < source_wave:
                cross_wave_backward.append({
                    "source": step_name,
                    "source_task": source_info.get("task"),
                    "target": target_id,
                    "target_task": target_info.get("task"),
                })

            # Внутриволновой обратный переход (2.5 → 2.1)
            elif target_wave == source_wave and target_task_num is not None and source_task_num is not None:
                if target_task_num < source_task_num:
                    backward_flows.append({
                        "source": step_name,
                        "source_task": source_info.get("task"),
                        "target": target_id,
                        "target_task": target_info.get("task"),
                    })

    return {
        "backward_flows": backward_flows,
        "cross_wave_backward": cross_wave_backward,
        "is_valid": len(backward_flows) == 0 and len(cross_wave_backward) == 0
    }


def validate_task_gaps(data: dict, include_hidden: bool = False) -> dict:
    """
    Проверка пропусков в нумерации task внутри волн.

    Правило: Номера внутри волны должны идти последовательно (1, 2, 3, ...).

    Returns:
        {
            "gaps": Dict[int, List[int]],  # {wave_num: [missing_task_nums]}
            "steps_without_task": List[str],  # Шаги без поля task
            "is_valid": bool
        }
    """
    steps = filter_steps(data, include_hidden)
    step_info = collect_step_info_flat(steps)

    # Собираем task по волнам
    wave_tasks: Dict[int, Set[int]] = defaultdict(set)
    steps_without_task = []

    for step_name, info in step_info.items():
        wave_num = info.get("wave")
        task_num = info.get("task_num")

        if wave_num is None:
            steps_without_task.append(step_name)
        elif task_num is not None:
            wave_tasks[wave_num].add(task_num)

    # Проверяем пропуски в каждой волне
    gaps: Dict[int, List[int]] = {}

    for wave_num, task_nums in wave_tasks.items():
        if not task_nums:
            continue

        max_task = max(task_nums)
        expected = set(range(1, max_task + 1))
        missing = sorted(expected - task_nums)

        if missing:
            gaps[wave_num] = missing

    return {
        "gaps": gaps,
        "steps_without_task": steps_without_task,
        "is_valid": len(gaps) == 0
    }


def print_wave_validation_report(closure_result: dict, order_result: dict, gaps_result: dict):
    """Вывести отчёт о валидации волн."""
    print()
    print(colored("═" * 60, Colors.CYAN))
    print(colored("  ВАЛИДАЦИЯ ВОЛН И ЗАДАЧ", Colors.BOLD))
    print(colored("═" * 60, Colors.CYAN))
    print()

    has_issues = False

    # 1. Закрытость волн
    violations = closure_result.get("violations", [])
    if violations:
        has_issues = True
        print(colored("  ⚠ НАРУШЕНИЕ ЗАКРЫТОСТИ ВОЛН:", Colors.YELLOW))
        print(colored("    Exit должен быть в той же волне, где проверка", Colors.YELLOW))
        print()
        for v in violations[:5]:
            src = f"{v['source_task']} ({v['source'].split('/')[-1]})"
            tgt = f"{v['target_task']} ({v['target'].split('/')[-1]})"
            print(f"    • W{v['source_wave']} → W{v['target_wave']}: {src} → {tgt}")
        if len(violations) > 5:
            print(f"    ... и ещё {len(violations) - 5}")
        print()
    else:
        print(colored("  ✓ Закрытость волн: OK", Colors.GREEN))

    # 2. Порядок task
    backward = order_result.get("backward_flows", [])
    cross_wave = order_result.get("cross_wave_backward", [])

    if backward:
        has_issues = True
        print(colored("  ⚠ ОБРАТНЫЕ ПЕРЕХОДЫ (внутри волны):", Colors.YELLOW))
        print(colored("    Flow от большего task к меньшему", Colors.YELLOW))
        print()
        for b in backward[:5]:
            print(f"    • {b['source_task']} → {b['target_task']}")
        if len(backward) > 5:
            print(f"    ... и ещё {len(backward) - 5}")
        print()

    if cross_wave:
        has_issues = True
        print(colored("  ⚠ МЕЖВОЛНОВЫЕ ВОЗВРАТЫ:", Colors.YELLOW))
        print(colored("    Flow к предыдущей волне (может быть намеренно)", Colors.YELLOW))
        print()
        for c in cross_wave[:5]:
            print(f"    • {c['source_task']} → {c['target_task']}")
        if len(cross_wave) > 5:
            print(f"    ... и ещё {len(cross_wave) - 5}")
        print()

    if not backward and not cross_wave:
        print(colored("  ✓ Порядок task: OK", Colors.GREEN))

    # 3. Пропуски в нумерации
    gaps = gaps_result.get("gaps", {})
    steps_without = gaps_result.get("steps_without_task", [])

    if gaps:
        has_issues = True
        print(colored("  ⚠ ПРОПУСКИ В НУМЕРАЦИИ:", Colors.YELLOW))
        for wave_num, missing in sorted(gaps.items()):
            missing_str = ", ".join(f"{wave_num}.{t}" for t in missing)
            print(f"    • Волна {wave_num}: пропущены {missing_str}")
        print()
    else:
        print(colored("  ✓ Нумерация: без пропусков", Colors.GREEN))

    if steps_without:
        print(colored(f"  ⚠ ШАГИ БЕЗ TASK: {len(steps_without)}", Colors.YELLOW))
        for s in steps_without[:5]:
            print(f"    • {s}")
        if len(steps_without) > 5:
            print(f"    ... и ещё {len(steps_without) - 5}")
        print()

    print()
    print(colored("═" * 60, Colors.CYAN))

    if not has_issues:
        print(colored("  ✓ ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ!", Colors.GREEN))
    else:
        print(colored("  ⚠ Есть предупреждения (см. выше)", Colors.YELLOW))

    print(colored("═" * 60, Colors.CYAN))
    print()


def print_connectivity_report(result: dict):
    """Вывести отчёт о связности в терминал."""
    print()
    print(colored("═" * 60, Colors.CYAN))
    print(colored("  ВАЛИДАЦИЯ СВЯЗНОСТИ (проверка ВСЕХ узлов)", Colors.BOLD))
    print(colored("═" * 60, Colors.CYAN))
    print()

    # Точка входа
    if result["entry_point"]:
        print(f"  Точка входа: {colored(result['entry_point'], Colors.GREEN)}")
    else:
        print(f"  Точка входа: {colored('НЕ НАЙДЕНА!', Colors.RED)}")
        print(f"  {colored('Добавь узел с type: start', Colors.YELLOW)}")
    print()

    # Статистика
    total_nodes = result.get("total_nodes", 0)
    reachable = result.get("reachable_nodes", 0)
    isolated_count = len(result.get("isolated_nodes", []))
    hidden = result.get("hidden_excluded", 0)

    print(f"  Всего узлов: {total_nodes}")
    print(f"  Достижимых: {colored(str(reachable), Colors.GREEN)}")

    if isolated_count > 0:
        print(f"  Изолированных: {colored(str(isolated_count), Colors.RED)}")
    else:
        print(f"  Изолированных: {colored('0', Colors.GREEN)}")

    if hidden > 0:
        print(f"  Скрытых шагов (hidden): {hidden} (не проверяются)")
    print()

    # Битые ссылки
    if result.get("missing_targets"):
        print(colored("  ⚠ БИТЫЕ ССЫЛКИ:", Colors.YELLOW))
        for mt in result["missing_targets"][:10]:
            print(f"    • {mt}")
        if len(result["missing_targets"]) > 10:
            print(f"    ... и ещё {len(result['missing_targets']) - 10}")
        print()

    # Изолированные узлы
    isolated_nodes = result.get("isolated_nodes", [])
    # Поддерживаем оба ключа для обратной совместимости
    isolated_by_module = result.get("isolated_by_module", result.get("isolated_by_algorithm", {}))

    if isolated_nodes:
        print(colored("  ✗ ИЗОЛИРОВАННЫЕ УЗЛЫ:", Colors.RED))
        print()

        # Группируем по модулям
        for module, nodes in sorted(isolated_by_module.items()):
            print(f"    {colored('•', Colors.RED)} {colored(module, Colors.BOLD)}")
            for node in nodes[:5]:
                print(f"      └─ {node}")
            if len(nodes) > 5:
                print(f"      └─ ... и ещё {len(nodes) - 5}")
        print()

        print(colored("─" * 60, Colors.RED))
        print(colored("  РЕШЕНИЕ:", Colors.BOLD))
        print()
        print("  Добавь flow К изолированным узлам:")
        print()

        # Показать конкретные примеры
        for node in isolated_nodes[:3]:
            print(f"     {colored(node, Colors.CYAN)}")
            print(f"       ↑ Добавь flow сюда из связанного узла")
        print()
        print(colored("─" * 60, Colors.RED))
    else:
        print(colored("  ✓ ВСЕ УЗЛЫ СВЯЗАНЫ!", Colors.GREEN))

    print()
    print(colored("═" * 60, Colors.CYAN))
    print()


def main():
    """Главная функция"""
    global args

    # Инициализируем args только при запуске как скрипт
    args = parse_args()

    # Конфигурируем пути на основе проекта
    _configure_paths(args.project)

    # ═══════════════════════════════════════════════════════════════
    # РЕЖИМ: CODE-DETAIL (отдельный путь, не использует algorithms.yaml)
    # ═══════════════════════════════════════════════════════════════
    if args.code_detail is not None:
        exit_code = run_code_detail_mode(args.code_detail)
        sys.exit(exit_code)

    # ═══════════════════════════════════════════════════════════════
    # СТАНДАРТНЫЙ РЕЖИМ (algorithms.yaml)
    # ═══════════════════════════════════════════════════════════════
    print(f"Загрузка: {YAML_PATH}")
    data = load_yaml()

    # Определяем режим: include_hidden только если --all
    include_hidden = args.all

    # ═══════════════════════════════════════════════════════════════
    # РЕЖИМ: ТОЛЬКО ВАЛИДАЦИЯ
    # ═══════════════════════════════════════════════════════════════
    if args.validate:
        # Валидация связности
        result = analyze_connectivity(data, include_hidden=include_hidden)

        # Валидация волн
        closure_result = validate_wave_closure(data, include_hidden=include_hidden)
        order_result = validate_task_order(data, include_hidden=include_hidden)
        gaps_result = validate_task_gaps(data, include_hidden=include_hidden)

        if args.json:
            import json
            combined_result = {
                "connectivity": result,
                "wave_closure": closure_result,
                "task_order": order_result,
                "task_gaps": gaps_result,
                "is_valid": (
                    result["is_valid"] and
                    closure_result["is_valid"]
                    # order и gaps — только warnings, не блокируют
                )
            }
            print(json.dumps(combined_result, indent=2, ensure_ascii=False))
        else:
            print_connectivity_report(result)
            print_wave_validation_report(closure_result, order_result, gaps_result)

        # Exit code: блокируем только при изоляции или нарушении закрытости
        all_valid = result["is_valid"] and closure_result["is_valid"]
        if all_valid:
            if not args.json:
                print(colored("EXIT 0: Все проверки пройдены", Colors.GREEN))
            sys.exit(0)
        else:
            if not args.json:
                errors = []
                if not result["is_valid"]:
                    errors.append(f"{len(result['isolated_nodes'])} изолированных узлов")
                if not closure_result["is_valid"]:
                    errors.append(f"{len(closure_result['violations'])} нарушений закрытости")
                print(colored(f"EXIT 1: {', '.join(errors)}", Colors.RED))
            sys.exit(1)

    # ═══════════════════════════════════════════════════════════════
    # РЕЖИМ: ГЕНЕРАЦИЯ (с проверкой связности)
    # ═══════════════════════════════════════════════════════════════

    # Сначала валидация связности (только видимые алгоритмы!)
    result = analyze_connectivity(data, include_hidden=include_hidden)
    print_connectivity_report(result)

    # Валидация волн
    closure_result = validate_wave_closure(data, include_hidden=include_hidden)
    order_result = validate_task_order(data, include_hidden=include_hidden)
    gaps_result = validate_task_gaps(data, include_hidden=include_hidden)
    print_wave_validation_report(closure_result, order_result, gaps_result)

    # Проверяем блокирующие ошибки
    has_blocking_errors = not result["is_valid"] or not closure_result["is_valid"]

    # ПО УМОЛЧАНИЮ БЛОКИРУЕМ при изоляции или нарушении закрытости!
    # --force разрешает игнорировать
    if has_blocking_errors:
        if args.force:
            print(colored("⚠ ПРИНУДИТЕЛЬНАЯ ГЕНЕРАЦИЯ (--force)", Colors.YELLOW))
            if not result["is_valid"]:
                print(colored("  Диаграмма будет содержать изолированные блоки!", Colors.YELLOW))
            if not closure_result["is_valid"]:
                print(colored("  Волны нарушают принцип закрытости!", Colors.YELLOW))
            print()
        else:
            print()
            print(colored("╔════════════════════════════════════════════════════════════╗", Colors.RED))
            print(colored("║  БЛОКИРОВКА: Критические ошибки!                           ║", Colors.RED))
            print(colored("║                                                            ║", Colors.RED))
            if not result["is_valid"]:
                print(colored("║  • Есть изолированные алгоритмы                            ║", Colors.RED))
            if not closure_result["is_valid"]:
                print(colored("║  • Нарушена закрытость волн (exit в другой волне)          ║", Colors.RED))
            print(colored("║                                                            ║", Colors.RED))
            print(colored("║  Исправь ошибки или используй --force                       ║", Colors.RED))
            print(colored("╚════════════════════════════════════════════════════════════╝", Colors.RED))
            print()
            sys.exit(1)

    # Определяем режим отображения
    show_all = args.all
    wave_filter = args.wave
    pack_filter = args.pack

    print("Генерация Mermaid...")
    if pack_filter is not None:
        print(f"  Режим: --pack {pack_filter} 📦 (только шаги PACK {pack_filter})")
    elif wave_filter is not None:
        emoji = WAVE_EMOJIS.get(wave_filter, WAVE_EMOJI_FALLBACK)
        print(f"  Режим: --wave {wave_filter} {emoji} (только шаги волны {wave_filter})")
    elif show_all:
        print("  Режим: --all (показываем все включая infrastructure)")
    else:
        print("  Режим: только logic (скрываем hidden: true)")

    mermaid_code = generate_mermaid(data, show_all=show_all, wave_filter=wave_filter, pack_filter=pack_filter)

    # Создаём директорию если нужно
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    print(f"Запись: {OUTPUT_PATH}")
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(mermaid_code)

    # Расширенная статистика (работает с плоской структурой)
    normalized = normalize_to_flat(data)
    all_steps = normalized.get("steps", {})

    # Подсчёт по модулям (первая часть имени шага)
    modules: Set[str] = set()
    hidden_count = 0

    for step_name, step_data in all_steps.items():
        module = step_name.split('-')[0] if '-' in step_name else step_name
        modules.add(module)
        if step_data.get("hidden", False):
            hidden_count += 1

    # Фильтрация видимых шагов
    if show_all:
        visible_steps = all_steps
    else:
        visible_steps = {
            name: step for name, step in all_steps.items()
            if not step.get("hidden", False)
        }

    # Проверяем результат фильтрации
    if pack_filter is not None:
        has_pack_steps = any(
            step_data.get("pack", "") == pack_filter
            for step_data in visible_steps.values()
        )
        if not has_pack_steps:
            print(colored(f"  ⚠️  PACK '{pack_filter}' не найден! Диаграмма пустая.", Colors.YELLOW))
    elif wave_filter is not None:
        has_wave_steps = any(
            parse_task(step_data.get("task", ""))[0] == wave_filter
            for step_data in visible_steps.values()
        )
        if not has_wave_steps:
            print(colored(f"  ⚠️  Волна {wave_filter} не найдена! Диаграмма пустая.", Colors.YELLOW))

    total_steps = len(visible_steps)

    # Подсчёт шагов по волнам
    wave_stats: Dict[int, int] = defaultdict(int)
    no_wave_count = 0
    for step_data in visible_steps.values():
        task = step_data.get("task", "")
        wave_num, _ = parse_task(task)
        if wave_num is not None:
            wave_stats[wave_num] += 1
        else:
            no_wave_count += 1

    # Подсчёт шагов по PACK
    pack_stats: Dict[str, int] = defaultdict(int)
    no_pack_count = 0
    for step_data in visible_steps.values():
        pack = step_data.get("pack", "")
        if pack:
            pack_stats[pack] += 1
        else:
            no_pack_count += 1

    # Подсчёт модулей в диаграмме
    visible_modules: Set[str] = set()
    for step_name in visible_steps.keys():
        module = step_name.split('-')[0] if '-' in step_name else step_name
        visible_modules.add(module)

    print(f"")
    print(f"Готово!")
    print(f"")
    print(f"  Всего шагов: {len(all_steps)}")
    print(f"  Модулей: {len(modules)}")
    if not show_all and hidden_count > 0:
        print(f"    - скрыто (hidden): {hidden_count}")
    print(f"")
    print(f"  В диаграмме: {len(visible_modules)} модулей, {total_steps} шагов")

    # Статистика по волнам
    if wave_stats:
        print(f"")
        print(f"  Шаги по волнам:")
        for wave_num in sorted(wave_stats.keys()):
            emoji = WAVE_EMOJIS.get(wave_num, WAVE_EMOJI_FALLBACK)
            count = wave_stats[wave_num]
            print(f"    {emoji} W{wave_num}: {count} шагов")
        if no_wave_count > 0:
            print(f"    ⚠️  Без волны: {no_wave_count} шагов")

    # Статистика по PACK
    if pack_stats:
        print(f"")
        print(f"  Шаги по PACK:")
        for pack_name in sorted(pack_stats.keys()):
            count = pack_stats[pack_name]
            print(f"    📦 {pack_name}: {count} шагов")
        if no_pack_count > 0:
            print(f"    ⚠️  Без PACK: {no_pack_count} шагов")

    print(f"")
    if not show_all and hidden_count > 0:
        print(f"  Для показа всех: python {Path(__file__).name} --all")
    if wave_stats:
        print(f"  Для фильтра по волне: python {Path(__file__).name} --wave N")
    if pack_stats:
        print(f"  Для фильтра по PACK: python {Path(__file__).name} --pack pack-name")
    print(f"")
    print(f"Проверь результат: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
