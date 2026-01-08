#!/usr/bin/env python3
"""
Генератор TASK_INDEX.md из algorithms.yaml

Создаёт удобный индекс всех задач, отсортированных по номерам.
Группирует по волнам, показывает description и impl для каждого шага.

Запуск:
    python generate_task_index.py              # все задачи
    python generate_task_index.py 2.2 2.3      # только указанные задачи
    python generate_task_index.py W2           # вся волна 2
    python generate_task_index.py pack-name    # все задачи из PACK
"""

import sys
import yaml
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from typing import Any


def load_yaml(path: Path) -> dict:
    """Загружает YAML файл."""
    with open(path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def parse_task_number(task: str) -> tuple[int, int]:
    """Парсит номер задачи в tuple для сортировки."""
    parts = task.split('.')
    return (int(parts[0]), int(parts[1]))


def get_wave_number(task: str) -> int:
    """Возвращает номер волны из номера задачи."""
    return int(task.split('.')[0])


def get_status_icon(impl_status: str | None, verified: bool | None) -> str:
    """Возвращает иконку и текст статуса (как в flowchart)."""
    if impl_status == 'full' and verified:
        return '✅ [ГОТОВО]'
    elif impl_status == 'full':
        return '🟡 [РЕАЛИЗОВАНО]'
    elif impl_status == 'partial':
        return '🔶 [ЧАСТИЧНО]'
    else:  # mock, none, или не указано
        return '⬜ [ЗАГЛУШКА]'


def collect_tasks(data: dict) -> dict[str, list[dict]]:
    """
    Собирает все шаги, группируя по номеру задачи.

    Returns:
        {task_number: [step_info, ...]}
    """
    tasks = defaultdict(list)

    algorithms = data.get('algorithms', {})

    for alg_name, alg_data in algorithms.items():
        if not isinstance(alg_data, dict):
            continue

        steps = alg_data.get('steps', {})
        if not isinstance(steps, dict):
            continue

        for step_name, step_data in steps.items():
            if not isinstance(step_data, dict):
                continue

            task = step_data.get('task')
            if not task:
                continue

            step_info = {
                'algorithm': alg_name,
                'step': step_name,
                'title': step_data.get('title', ''),
                'description': step_data.get('description', ''),
                'impl': step_data.get('impl'),
                'impl_status': step_data.get('impl_status'),
                'verified': step_data.get('verified'),
                'file': step_data.get('file'),
                'type': step_data.get('type'),
                'notes': step_data.get('notes'),
                'pack': step_data.get('pack', ''),
            }

            tasks[task].append(step_info)

    return dict(tasks)


def collect_algorithm_overviews(data: dict) -> dict[str, str]:
    """Собирает overview из алгоритмов.

    Returns:
        {algorithm_name: overview_text}
    """
    overviews = {}
    algorithms = data.get('algorithms', {})

    for alg_name, alg_data in algorithms.items():
        if not isinstance(alg_data, dict):
            continue
        overview = alg_data.get('overview', '')
        if overview:
            overviews[alg_name] = overview.strip()

    return overviews


def collect_all_packs(data: dict) -> set[str]:
    """Собирает все уникальные значения pack из YAML."""
    packs = set()
    algorithms = data.get('algorithms', {})

    for alg_data in algorithms.values():
        if not isinstance(alg_data, dict):
            continue
        steps = alg_data.get('steps', {})
        if not isinstance(steps, dict):
            continue
        for step_data in steps.values():
            if isinstance(step_data, dict):
                pack = step_data.get('pack', '')
                if pack:
                    packs.add(pack)

    return packs


def get_waves_info(data: dict) -> dict[int, dict]:
    """Извлекает информацию о волнах из meta."""
    waves = {}
    meta_waves = data.get('meta', {}).get('waves', {})

    for wave_key, wave_data in meta_waves.items():
        # Поддержка ключей: "W1", "W2" или просто "1", "2"
        if isinstance(wave_key, str) and wave_key.upper().startswith('W'):
            wave_num = int(wave_key[1:])
        else:
            wave_num = int(wave_key)

        waves[wave_num] = {
            'emoji': wave_data.get('emoji', ''),
            'name': wave_data.get('name', f'Волна {wave_num}'),
            'description': wave_data.get('description', ''),
        }

    return waves


def generate_task_title(steps: list[dict]) -> str:
    """Генерирует название задачи из шагов."""
    # Берём title первого шага
    if steps and steps[0].get('title'):
        return steps[0]['title']
    return 'Без названия'


def format_description(description: str) -> str:
    """Форматирует description для markdown."""
    if not description:
        return ''
    # Убираем лишние отступы, но сохраняем структуру
    lines = description.strip().split('\n')
    return '\n'.join(line for line in lines)


def generate_markdown(tasks: dict[str, list[dict]], waves: dict[int, dict], overviews: dict[str, str] = None) -> str:
    """Генерирует markdown контент."""
    if overviews is None:
        overviews = {}
    shown_overviews: set[str] = set()  # Алгоритмы, для которых уже показан overview
    lines = []

    # Заголовок
    lines.append('# Task Index')
    lines.append('')
    lines.append('> Сгенерировано автоматически из algorithms.yaml')
    lines.append(f'> Обновлено: {datetime.now().strftime("%Y-%m-%d %H:%M")}')
    lines.append('')

    # Оглавление
    lines.append('## Оглавление')
    lines.append('')

    # Сортируем задачи
    sorted_tasks = sorted(tasks.keys(), key=parse_task_number)

    # Группируем по волнам для оглавления
    current_wave = None
    for task in sorted_tasks:
        wave_num = get_wave_number(task)
        if wave_num != current_wave:
            current_wave = wave_num
            wave_info = waves.get(wave_num, {})
            emoji = wave_info.get('emoji', '')
            name = wave_info.get('name', f'Волна {wave_num}')
            lines.append(f'- **Волна {wave_num}: {name}** {emoji}')

        steps = tasks[task]
        title = generate_task_title(steps)
        # Создаём якорь для ссылки
        anchor = f'task-{task.replace(".", "")}'
        lines.append(f'  - [Task {task} — {title}](#{anchor})')

    lines.append('')
    lines.append('---')
    lines.append('')

    # Основной контент
    current_wave = None

    for task in sorted_tasks:
        wave_num = get_wave_number(task)

        # Новая волна — добавляем заголовок
        if wave_num != current_wave:
            current_wave = wave_num
            wave_info = waves.get(wave_num, {})
            emoji = wave_info.get('emoji', '')
            name = wave_info.get('name', f'Волна {wave_num}')
            desc = wave_info.get('description', '')

            lines.append(f'## Волна {wave_num}: {name} {emoji}')
            if desc:
                lines.append(f'*{desc}*')
            lines.append('')

        steps = tasks[task]
        title = generate_task_title(steps)

        # Заголовок задачи с якорем
        anchor = f'task-{task.replace(".", "")}'
        lines.append(f'### Task {task} — {title} {{#{anchor}}}')
        lines.append('')

        # Собираем общий статус и файлы
        statuses = set()
        files = set()
        for step in steps:
            status = get_status_icon(step.get('impl_status'), step.get('verified'))
            statuses.add(status)
            if step.get('file'):
                files.add(step['file'])

        if statuses:
            lines.append(f'**Статус:** {" | ".join(sorted(statuses))}')
        if files:
            lines.append(f'**Файлы:** `{"`, `".join(sorted(files))}`')
        lines.append('')

        # Каждый шаг
        for step in steps:
            alg = step['algorithm']
            step_name = step['step']
            step_title = step.get('title', step_name)
            step_type = step.get('type', '')

            # Показываем overview алгоритма перед первым его шагом
            if alg not in shown_overviews and alg in overviews:
                shown_overviews.add(alg)
                lines.append(f'> 📋 **{alg}**: {overviews[alg]}')
                lines.append('')

            # Иконка типа
            type_icons = {
                'start': '🚀',
                'process': '⚙️',
                'decision': '❓',
                'error': '❌',
                'exit': '🚪',
                'warning': '⚠️',
            }
            type_icon = type_icons.get(step_type, '')

            lines.append(f'#### {type_icon} {alg}/{step_name}')
            lines.append(f'**{step_title}**')
            lines.append('')

            # Description
            desc = step.get('description', '')
            if desc:
                lines.append(format_description(desc))
                lines.append('')

            # Impl в details
            impl = step.get('impl')
            if impl:
                lines.append('<details>')
                lines.append('<summary>Реализация (impl)</summary>')
                lines.append('')
                lines.append('```')
                lines.append(impl.strip())
                lines.append('```')
                lines.append('')
                lines.append('</details>')
                lines.append('')

            # Notes
            notes = step.get('notes')
            if notes:
                lines.append('**Заметки:**')
                for note in notes:
                    text = note.get('text', '')
                    date = note.get('date', '')
                    if date:
                        lines.append(f'- [{date}] {text}')
                    else:
                        lines.append(f'- {text}')
                lines.append('')

        lines.append('---')
        lines.append('')

    return '\n'.join(lines)


def parse_filter_args(args: list[str], known_packs: set[str]) -> tuple[set[str], set[str]]:
    """
    Парсит аргументы фильтрации.

    Примеры:
        ['2.2', '2.3'] -> ({'2.2', '2.3'}, set())
        ['W2'] -> ({'W2'}, set())  # все задачи волны 2
        ['pack-web-search'] -> (set(), {'pack-web-search'})  # все задачи PACK
        [] -> (set(), set())  # все задачи

    Returns:
        (task_filters, pack_filters)
    """
    if not args:
        return set(), set()

    task_filters = set()
    pack_filters = set()

    for arg in args:
        # Волна целиком: W2, w2
        if arg.upper().startswith('W') and arg[1:].isdigit():
            task_filters.add(f'W{arg[1:]}')
        # PACK: проверяем по известным pack
        elif arg in known_packs:
            pack_filters.add(arg)
        # PACK без префикса: добавляем pack- и проверяем
        elif f'pack-{arg}' in known_packs:
            pack_filters.add(f'pack-{arg}')
        # Если начинается с pack- — это pack (даже если не найден)
        elif arg.startswith('pack-'):
            pack_filters.add(arg)
        else:
            # Конкретная задача: 2.2, 2.3
            task_filters.add(arg)

    return task_filters, pack_filters


def filter_tasks(
    tasks: dict[str, list[dict]],
    task_filters: set[str],
    pack_filters: set[str]
) -> dict[str, list[dict]]:
    """Фильтрует задачи по набору фильтров (task/wave и pack)."""
    if not task_filters and not pack_filters:
        return tasks

    filtered = {}
    for task, steps in tasks.items():
        include = False

        # Фильтр по task/wave
        if task_filters:
            # Прямое совпадение task
            if task in task_filters:
                include = True
            # Совпадение по волне
            wave_num = get_wave_number(task)
            if f'W{wave_num}' in task_filters:
                include = True

        # Фильтр по pack
        if pack_filters:
            for step in steps:
                if step.get('pack', '') in pack_filters:
                    include = True
                    break

        # Если нет task_filters — фильтруем только по pack
        if not task_filters and pack_filters:
            include = False
            for step in steps:
                if step.get('pack', '') in pack_filters:
                    include = True
                    break

        if include:
            filtered[task] = steps

    return filtered


def main():
    """Точка входа."""
    script_dir = Path(__file__).parent
    yaml_path = script_dir / 'algorithms.yaml'
    output_path = script_dir / 'TASK_INDEX.md'

    if not yaml_path.exists():
        print(f'Ошибка: файл {yaml_path} не найден')
        return 1

    print(f'Загружаю {yaml_path}...')
    data = load_yaml(yaml_path)

    print('Собираю задачи...')
    all_tasks = collect_tasks(data)
    waves = get_waves_info(data)
    known_packs = collect_all_packs(data)
    overviews = collect_algorithm_overviews(data)

    # Парсим аргументы фильтрации (после загрузки yaml для автодетекта pack)
    filter_args = sys.argv[1:]
    task_filters, pack_filters = parse_filter_args(filter_args, known_packs)

    # Фильтруем если указаны аргументы
    if task_filters or pack_filters:
        tasks = filter_tasks(all_tasks, task_filters, pack_filters)

        # Формируем сообщение о фильтре
        filter_parts = []
        if task_filters:
            filter_parts.append(f'tasks: {", ".join(sorted(task_filters))}')
        if pack_filters:
            filter_parts.append(f'📦 pack: {", ".join(sorted(pack_filters))}')
        print(f'Фильтр: {", ".join(filter_parts)}')
        print(f'Найдено задач: {len(tasks)} (из {len(all_tasks)})')
    else:
        tasks = all_tasks
        print(f'Найдено задач: {len(tasks)}')

    if not tasks:
        print('Нет задач для генерации!')
        # Показываем доступные pack для подсказки
        if known_packs:
            print(f'Доступные PACK: {", ".join(sorted(known_packs))}')
        return 1

    # Статистика по волнам
    wave_counts = defaultdict(int)
    for task in tasks:
        wave_counts[get_wave_number(task)] += 1

    for wave_num in sorted(wave_counts):
        wave_info = waves.get(wave_num, {})
        name = wave_info.get('name', f'Волна {wave_num}')
        emoji = wave_info.get('emoji', '')
        print(f'  {emoji} Волна {wave_num} ({name}): {wave_counts[wave_num]} задач')

    # Статистика по PACK (если есть)
    if known_packs:
        pack_counts = defaultdict(int)
        for task_steps in tasks.values():
            for step in task_steps:
                pack = step.get('pack', '')
                if pack:
                    pack_counts[pack] += 1
        if pack_counts:
            print(f'\n  Шаги по PACK:')
            for pack_name in sorted(pack_counts.keys()):
                print(f'    📦 {pack_name}: {pack_counts[pack_name]} шагов')

    print(f'\nГенерирую {output_path}...')
    markdown = generate_markdown(tasks, waves, overviews)

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(markdown)

    print(f'Готово! Файл сохранён: {output_path}')
    return 0


if __name__ == '__main__':
    exit(main())
