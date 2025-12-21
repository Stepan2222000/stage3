#!/usr/bin/env python3
"""
Генератор Mermaid Flowchart из algorithms.yaml

Использование:
    python flowchart-system/generate_flowchart.py [--project PROJECT_NAME]

    --project avito     → avito_library/algorithms.yaml → avito_library/FLOWCHART.md
    (default)           → algorithms.yaml → FLOWCHART.md

Примеры:
    python flowchart-system/generate_flowchart.py
    python flowchart-system/generate_flowchart.py --project avito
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
    parser.add_argument('--validate', '-v', action='store_true',
                        help='Только проверка связности (без генерации)')
    parser.add_argument('--force', '-f', action='store_true',
                        help='Принудительная генерация даже при изоляции (по умолчанию блокируется!)')
    parser.add_argument('--json', action='store_true',
                        help='Вывод результата в JSON')
    return parser.parse_args()


# ═══════════════════════════════════════════════════════════════
# КОНФИГУРАЦИЯ
# ═══════════════════════════════════════════════════════════════

args = parse_args()
BASE_DIR = Path(__file__).parent

if args.project == "avito":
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
}

# Дефолтные стили: тёмные цвета + оранжевая обводка + выравнивание слева
DEFAULT_STYLES = {
    "start": "fill:#2d3748,color:#e2e8f0,stroke:#e07020,stroke-width:2px,text-align:left",
    "process": "fill:#1a202c,color:#e2e8f0,stroke:#e07020,stroke-width:1px,text-align:left",
    "decision": "fill:#2d3748,color:#e2e8f0,stroke:#e07020,stroke-width:2px,text-align:left",
    "error": "fill:#4a2020,color:#feb2b2,stroke:#e07020,stroke-width:2px,text-align:left",
    "exit": "fill:#1a202c,color:#a0aec0,stroke:#e07020,stroke-width:1px,text-align:left",
    "warning": "fill:#3d3d20,color:#ecc94b,stroke:#e07020,stroke-width:2px,text-align:left",
}


# ═══════════════════════════════════════════════════════════════
# ГЕНЕРАЦИЯ
# ═══════════════════════════════════════════════════════════════

def load_yaml() -> dict:
    """Загрузить algorithms.yaml"""
    with open(YAML_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def make_node_id(algorithm: str, step: str) -> str:
    """Создать уникальный ID узла"""
    return f"{algorithm.upper().replace('-', '_')}_{step.upper().replace('-', '_')}"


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

    Title выделяется жирным на отдельной строке.
    Если есть docs — добавляется индикатор 📚.
    Если есть file — добавляется маркер @alg для поиска в коде.
    Если есть impl_status — добавляется иконка статуса реализации.
    """
    parts = []

    # Заголовок (всегда на отдельной строке)
    title = step_data.get("title", "")
    if title:
        # Иконка статуса реализации (в начале)
        impl_icon = get_impl_status_icon(step_data)
        if impl_icon:
            title = f"{impl_icon} {title}"
        # Иконка документации
        if step_data.get("docs"):
            title = f"📚 {title}"
        parts.append(f"**{title}**")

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

    # Title и description разделяем <br>
    return "<br>".join(parts)


def resolve_step_reference(ref: str, current_algorithm: str, all_algorithms: dict) -> str | None:
    """Разрешить ссылку на шаг (может быть кросс-алгоритм)"""
    if "/" in ref:
        # Кросс-ссылка: algorithm/step
        alg_name, step_name = ref.split("/", 1)
        if alg_name in all_algorithms:
            alg_data = all_algorithms[alg_name]
            if "steps" in alg_data and step_name in alg_data["steps"]:
                return make_node_id(alg_name, step_name)
    else:
        # Локальная ссылка в текущем алгоритме
        alg_data = all_algorithms[current_algorithm]
        if "steps" in alg_data and ref in alg_data["steps"]:
            return make_node_id(current_algorithm, ref)

        # Поиск в других алгоритмах
        for alg_name, alg_data in all_algorithms.items():
            if "steps" in alg_data and ref in alg_data["steps"]:
                return make_node_id(alg_name, ref)

    return None


def generate_mermaid(data: dict, show_all: bool = False) -> str:
    """Генерировать Mermaid код - ОДИН БЛОК со всеми алгоритмами

    Args:
        data: Данные из algorithms.yaml
        show_all: Если True, показывать все алгоритмы включая hidden: true

    По умолчанию алгоритмы с hidden: true (обычно infrastructure) скрываются.
    Используй --all для показа всех.
    """
    # wrappingWidth: ширина текста до переноса (default 200)
    # padding: внутренний отступ узла (default 15)
    init_config = "%%{init: {'flowchart': {'wrappingWidth': 530, 'padding': 25}} }%%"
    lines = ["# FLOWCHART", "", "```mermaid", init_config, "flowchart TD"]

    all_algorithms = data.get("algorithms", {})

    # Фильтрация: по умолчанию скрываем hidden: true
    if show_all:
        algorithms = all_algorithms
    else:
        algorithms = {
            name: alg_data
            for name, alg_data in all_algorithms.items()
            if not alg_data.get("hidden", False)
        }

    # Всегда используем дефолтные стили из скрипта
    styles = DEFAULT_STYLES

    # Собираем все узлы и связи
    edges: list[tuple[str, str, str]] = []
    node_types: dict[str, list[str]] = {t: [] for t in NODE_SHAPES}

    # Проходим по ВСЕМ алгоритмам в ОДНОМ блоке
    for alg_name, alg_data in algorithms.items():
        if "steps" not in alg_data:
            continue

        # Комментарий-разделитель для алгоритма
        lines.append(f"")
        lines.append(f"    %% === {alg_data.get('title', alg_name).upper()} ===")
        lines.append(f"")

        for step_name, step_data in alg_data["steps"].items():
            node_id = make_node_id(alg_name, step_name)
            node_type = step_data.get("type", "process")
            node_text = format_node_text(step_data, alg_name, step_name)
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
                        target_id = resolve_step_reference(flow_item, alg_name, algorithms)
                        if target_id:
                            edges.append((node_id, target_id, ""))
                    elif isinstance(flow_item, dict):
                        for target, condition_data in flow_item.items():
                            target_id = resolve_step_reference(target, alg_name, algorithms)
                            if target_id:
                                label = ""
                                if isinstance(condition_data, dict):
                                    label = condition_data.get("label", "")
                                elif isinstance(condition_data, str):
                                    label = condition_data
                                edge = (node_id, target_id, label)
                                if edge not in edges:
                                    edges.append(edge)

    # Добавляем ВСЕ связи
    lines.append(f"")
    lines.append(f"    %% === СВЯЗИ ===")
    lines.append(f"")

    for from_id, to_id, label in edges:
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

    Returns:
        - graph: Dict[node_id] → Set[target_node_ids]
        - node_to_algorithm: Dict[node_id] → algorithm_name
        - entry_point: ID точки входа (первый start узел)
    """
    algorithms = data.get('algorithms', {})

    graph: Dict[str, Set[str]] = defaultdict(set)
    node_to_algorithm: Dict[str, str] = {}
    entry_point: Optional[str] = None

    for alg_name, alg_data in algorithms.items():
        if not isinstance(alg_data, dict):
            continue

        steps = alg_data.get('steps', {})
        if not isinstance(steps, dict):
            continue

        for step_name, step_data in steps.items():
            if not isinstance(step_data, dict):
                continue

            node_id = f"{alg_name}/{step_name}"
            node_to_algorithm[node_id] = alg_name

            if node_id not in graph:
                graph[node_id] = set()

            # Точка входа — первый start узел
            if entry_point is None and step_data.get('type') == 'start':
                entry_point = node_id

            # Обработать flow
            flow = step_data.get('flow', [])
            targets = extract_flow_targets(flow)

            for target in targets:
                if '/' not in target:
                    full_target = f"{alg_name}/{target}"
                else:
                    full_target = target

                graph[node_id].add(full_target)

                if full_target not in graph:
                    graph[full_target] = set()

    return dict(graph), node_to_algorithm, entry_point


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

    ВАЖНО: Проверяет ВСЕ УЗЛЫ, не только алгоритмы!
    Если хоть один узел недостижим — это ошибка.

    Args:
        data: Данные из YAML
        include_hidden: Если False, игнорировать алгоритмы с hidden: true

    Returns:
        {
            "entry_point": str,
            "total_nodes": int,
            "reachable_nodes": int,
            "isolated_nodes": List[str],  # ВСЕ недостижимые узлы
            "isolated_by_algorithm": Dict[str, List[str]],
            "missing_targets": List[str],
            "is_valid": bool,
            "hidden_excluded": int
        }
    """
    all_algorithms = data.get('algorithms', {})

    # Фильтрация: по умолчанию исключаем hidden
    if include_hidden:
        filtered_data = data
        hidden_count = 0
    else:
        hidden_count = sum(1 for alg in all_algorithms.values() if alg.get('hidden', False))
        filtered_algorithms = {
            name: alg_data
            for name, alg_data in all_algorithms.items()
            if not alg_data.get('hidden', False)
        }
        filtered_data = {**data, 'algorithms': filtered_algorithms}

    graph, node_to_algorithm, entry_point = build_connectivity_graph(filtered_data)

    if not graph:
        return {
            "entry_point": None,
            "total_nodes": 0,
            "reachable_nodes": 0,
            "isolated_nodes": [],
            "isolated_by_algorithm": {},
            "missing_targets": [],
            "is_valid": False,
            "hidden_excluded": hidden_count,
            "error": "Нет алгоритмов в YAML"
        }

    # Найти достижимые узлы
    reachable = find_reachable_nodes(graph, entry_point) if entry_point else set()

    # ВСЕ узлы в графе
    all_nodes = set(graph.keys())

    # Недостижимые узлы — ЭТО ОШИБКА!
    unreachable = all_nodes - reachable
    isolated_nodes = sorted(unreachable)

    # Группировка по алгоритмам (для отчёта)
    isolated_by_algorithm: Dict[str, List[str]] = defaultdict(list)
    for node in unreachable:
        if node in node_to_algorithm:
            alg = node_to_algorithm[node]
            isolated_by_algorithm[alg].append(node)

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
        "isolated_by_algorithm": dict(isolated_by_algorithm),
        "missing_targets": missing_targets,
        "is_valid": len(isolated_nodes) == 0 and entry_point is not None,
        "hidden_excluded": hidden_count
    }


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
        print(f"  Скрытых алгоритмов (hidden): {hidden} (не проверяются)")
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
    isolated_by_alg = result.get("isolated_by_algorithm", {})

    if isolated_nodes:
        print(colored("  ✗ ИЗОЛИРОВАННЫЕ УЗЛЫ:", Colors.RED))
        print()

        # Группируем по алгоритмам
        for alg, nodes in sorted(isolated_by_alg.items()):
            print(f"    {colored('•', Colors.RED)} {colored(alg, Colors.BOLD)}")
            for node in nodes[:5]:
                # Показываем только имя шага без алгоритма
                step_name = node.split('/')[-1] if '/' in node else node
                print(f"      └─ {step_name}")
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
    print(f"Загрузка: {YAML_PATH}")
    data = load_yaml()

    # Определяем режим: include_hidden только если --all
    include_hidden = args.all

    # ═══════════════════════════════════════════════════════════════
    # РЕЖИМ: ТОЛЬКО ВАЛИДАЦИЯ
    # ═══════════════════════════════════════════════════════════════
    if args.validate:
        result = analyze_connectivity(data, include_hidden=include_hidden)

        if args.json:
            import json
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print_connectivity_report(result)

        # Exit code
        if result["is_valid"]:
            if not args.json:
                print(colored("EXIT 0: Все узлы связаны", Colors.GREEN))
            sys.exit(0)
        else:
            if not args.json:
                print(colored(f"EXIT 1: {len(result['isolated_nodes'])} изолированных узлов", Colors.RED))
            sys.exit(1)

    # ═══════════════════════════════════════════════════════════════
    # РЕЖИМ: ГЕНЕРАЦИЯ (с проверкой связности)
    # ═══════════════════════════════════════════════════════════════

    # Сначала валидация (только видимые алгоритмы!)
    result = analyze_connectivity(data, include_hidden=include_hidden)
    print_connectivity_report(result)

    # ПО УМОЛЧАНИЮ БЛОКИРУЕМ при изоляции!
    # --force разрешает игнорировать
    if not result["is_valid"]:
        if args.force:
            print(colored("⚠ ПРИНУДИТЕЛЬНАЯ ГЕНЕРАЦИЯ (--force)", Colors.YELLOW))
            print(colored("  Диаграмма будет содержать изолированные блоки!", Colors.YELLOW))
            print()
        else:
            print()
            print(colored("╔════════════════════════════════════════════════════════════╗", Colors.RED))
            print(colored("║  БЛОКИРОВКА: Есть изолированные алгоритмы!                 ║", Colors.RED))
            print(colored("║                                                            ║", Colors.RED))
            print(colored("║  Добавь flow к изолированным алгоритмам.                   ║", Colors.RED))
            print(colored("║  Или используй --force для принудительной генерации.       ║", Colors.RED))
            print(colored("╚════════════════════════════════════════════════════════════╝", Colors.RED))
            print()
            sys.exit(1)

    # Определяем режим отображения
    show_all = args.all

    print("Генерация Mermaid...")
    if show_all:
        print("  Режим: --all (показываем все включая infrastructure)")
    else:
        print("  Режим: только logic (скрываем hidden: true)")

    mermaid_code = generate_mermaid(data, show_all=show_all)

    # Создаём директорию если нужно
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    print(f"Запись: {OUTPUT_PATH}")
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        f.write(mermaid_code)

    # Расширенная статистика
    all_algorithms = data.get("algorithms", {})

    # Подсчёт по категориям
    logic_count = 0
    infrastructure_count = 0
    hidden_count = 0

    for alg_data in all_algorithms.values():
        category = alg_data.get("category", "logic")
        is_hidden = alg_data.get("hidden", False)

        if category == "infrastructure":
            infrastructure_count += 1
        else:
            logic_count += 1

        if is_hidden:
            hidden_count += 1

    # Подсчёт шагов (только для показанных алгоритмов)
    if show_all:
        visible_algorithms = all_algorithms
    else:
        visible_algorithms = {
            name: alg for name, alg in all_algorithms.items()
            if not alg.get("hidden", False)
        }

    total_steps = sum(
        len(alg.get("steps", {}))
        for alg in visible_algorithms.values()
    )

    print(f"")
    print(f"Готово!")
    print(f"")
    print(f"  Всего алгоритмов: {len(all_algorithms)}")
    print(f"    - logic: {logic_count}")
    print(f"    - infrastructure: {infrastructure_count}")
    if not show_all and hidden_count > 0:
        print(f"    - скрыто (hidden): {hidden_count}")
    print(f"")
    print(f"  В диаграмме: {len(visible_algorithms)} алгоритмов, {total_steps} шагов")
    print(f"")
    if not show_all and hidden_count > 0:
        print(f"  Для показа всех: python {Path(__file__).name} --all")
        print(f"")
    print(f"Проверь результат: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
