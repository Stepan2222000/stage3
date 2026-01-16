#!/usr/bin/env python3
"""Скрипт для реорганизации волн: 2->1, 3->2, 4->3, остальные (5,6,7) без изменений."""

import re
import sys
from pathlib import Path

def update_wave_numbers(content: str) -> str:
    # Паттерн для поиска task: 'X.Y'
    pattern = r"task:\s*'(\d+)\.(\d+)'"
    
    def replace_wave(match):
        wave_num = int(match.group(1))
        task_num = match.group(2)
        
        if wave_num == 2:
            new_wave = 1
        elif wave_num == 3:
            new_wave = 2
        elif wave_num == 4:
            new_wave = 3
        else:
            new_wave = wave_num # 5, 6, 7 остаются как есть
            
        return f"task: '{new_wave}.{task_num}'"
    
    return re.sub(pattern, replace_wave, content)

def main():
    yaml_path = Path('.claude/our/algorithms.yaml')
    with open(yaml_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    updated_content = update_wave_numbers(content)
    
    with open(yaml_path, 'w', encoding='utf-8') as f:
        f.write(updated_content)
    
    print("✅ algorithms.yaml: волны 2,3,4 сдвинуты на 1 назад (в 1,2,3). 5,6,7 сохранены.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
