#!/usr/bin/env python3
"""
Генератор TASK_INDEX.md из algorithms.yaml

Создаёт удобный индекс всех задач, отсортированных по номерам.
Группирует по волнам, показывает description и impl для каждого шага.

Запуск:
    python generate_task_index.py           # все задачи
    python generate_task_index.py 2.2 2.3   # только указанные задачи
    python generate_task_index.py W2        # вся волна 2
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
            }

            tasks[task].append(step_info)

    return dict(tasks)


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


def generate_markdown(tasks: dict[str, list[dict]], waves: dict[int, dict]) -> str:
    """Генерирует markdown контент."""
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


def parse_filter_args(args: list[str]) -> set[str]:
    """
    Парсит аргументы фильтрации.

    Примеры:
        ['2.2', '2.3'] -> {'2.2', '2.3'}
        ['W2'] -> все задачи волны 2
        [] -> пустой set (все задачи)
    """
    if not args:
        return set()

    result = set()
    for arg in args:
        # Волна целиком: W2, w2
        if arg.upper().startswith('W'):
            wave_num = arg[1:]
            if wave_num.isdigit():
                result.add(f'W{wave_num}')  # Маркер волны
        else:
            # Конкретная задача: 2.2, 2.3
            result.add(arg)

    return result


def filter_tasks(tasks: dict[str, list[dict]], filter_set: set[str]) -> dict[str, list[dict]]:
    """Фильтрует задачи по набору фильтров."""
    if not filter_set:
        return tasks

    filtered = {}
    for task, steps in tasks.items():
        # Проверяем прямое совпадение
        if task in filter_set:
            filtered[task] = steps
            continue

        # Проверяем совпадение по волне
        wave_num = get_wave_number(task)
        if f'W{wave_num}' in filter_set:
            filtered[task] = steps

    return filtered


def main():
    """Точка входа."""
    script_dir = Path(__file__).parent
    yaml_path = script_dir / 'algorithms.yaml'
    output_path = script_dir / 'TASK_INDEX.md'

    # Парсим аргументы фильтрации
    filter_args = sys.argv[1:]
    filter_set = parse_filter_args(filter_args)

    if not yaml_path.exists():
        print(f'Ошибка: файл {yaml_path} не найден')
        return 1

    print(f'Загружаю {yaml_path}...')
    data = load_yaml(yaml_path)

    print('Собираю задачи...')
    all_tasks = collect_tasks(data)
    waves = get_waves_info(data)

    # Фильтруем если указаны аргументы
    if filter_set:
        tasks = filter_tasks(all_tasks, filter_set)
        print(f'Фильтр: {", ".join(sorted(filter_set))}')
        print(f'Найдено задач: {len(tasks)} (из {len(all_tasks)})')
    else:
        tasks = all_tasks
        print(f'Найдено задач: {len(tasks)}')

    if not tasks:
        print('Нет задач для генерации!')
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

    print(f'\nГенерирую {output_path}...')
    markdown = generate_markdown(tasks, waves)

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(markdown)

    print(f'Готово! Файл сохранён: {output_path}')
    return 0


if __name__ == '__main__':
    exit(main())
