---
name: task-context
description: "Генерирует план реализации для task из .claude/our/algorithms.yaml"
invocation: user
arguments:
  - name: task
    description: "Номер task (2.3), волна (W2) или PACK (pack-avito-fetch)"
    required: true
---

# Skill: task-context

**Твоя задача:** Запустить субагент task-context для создания плана реализации.

---

## Действие

Запусти субагент:

```
Task(
  subagent_type: "task-context",
  model: opus,
  prompt: "Создай план реализации для: {аргументы пользователя}"
)
```

---

## После завершения

Сообщи пользователю путь к файлу:

```
План сохранён: .claude/context/[имя-файла].md
```

---

## Примеры

```
/task-context 2.3                → План для task 2.3
/task-context 2.1 2.2 2.3        → План для tasks 2.1, 2.2, 2.3
/task-context W2                 → План для всей волны 2
/task-context pack-avito-fetch   → План для PACK
```
