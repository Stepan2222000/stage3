# eBay Gallery Parsing Algorithm

> **Статус:** Проверено и подтверждено
> **Дата:** 2026-01-16
> **Метод:** Трансформация URL миниатюр
> **Проверено на:** 3 листингах (17 изображений)

---

## Результаты проверки

| Листинг | item_id | Фото | Видео | HTTP Status | Размеры файлов |
|---------|---------|------|-------|-------------|----------------|
| 1 | 227060224902 | 6 | 1 | ✅ 200 | 32-52 KB |
| 2 | 236369773390 | 6 | 0 | ✅ 200 | 115-137 KB |
| 3 | 236437642111 | 5 | 1 | ✅ 200 | 30-48 KB |

**Итого:** 17 фото + 2 видео (видео пропущены фильтром)

**Вывод:** Трансформация URL `s-l140` → `s-l1600` работает на **100%** проверенных листингов. Все 17 изображений загружены с HTTP 200.

---

## Структура DOM галереи eBay

### Контейнер миниатюр

```
.ux-image-grid-container.filmstrip.filmstrip-x
  └── button.ux-image-grid-item.image-treatment.rounded-edges
        └── img
              src: "https://i.ebayimg.com/images/g/{HASH}/s-l140.webp"
              alt: "Picture X of Y" | "Video X of Y"
```

### Главное изображение (carousel)

```
.ux-image-carousel-item
  └── img
        src: "https://i.ebayimg.com/images/g/{HASH}/s-l1600.webp"
        srcset: "...s-l140.webp 140w, ...s-l500.webp 500w, ...s-l960.webp 960w, ...s-l1600.webp 1600w"
        alt: "Title - Picture X of Y"
```

---

## URL паттерн изображений eBay

```
https://i.ebayimg.com/images/g/{HASH}/s-l{SIZE}.{FORMAT}
```

| Компонент | Описание | Пример |
|-----------|----------|--------|
| `HASH` | Уникальный ID изображения | `rsUAAeSwl2dpCxa8` |
| `SIZE` | Размер в пикселях | `140`, `500`, `960`, `1600` |
| `FORMAT` | Формат файла | `webp`, `jpg` |

### Доступные размеры

| Размер | Ширина | Использование |
|--------|--------|---------------|
| `s-l140` | 140px | Миниатюры в filmstrip |
| `s-l500` | 500px | Средний размер |
| `s-l960` | 960px | Большой размер |
| `s-l1600` | 1600px | **Максимальный (наш выбор)** |

---

## Алгоритм парсинга

### Метод: Трансформация URL миниатюр

**Почему этот метод лучший:**

| Критерий | Трансформация URL | Клики по миниатюрам | Парсинг srcset |
|----------|-------------------|---------------------|----------------|
| Скорость | Мгновенно | N кликов + ожидание | Мгновенно |
| Надёжность | Высокая | Средняя (UI может меняться) | Высокая |
| Простота | 1 запрос DOM | Сложная логика кликов | Парсинг строки |
| Все фото сразу | Да | Нет, по одному | Только текущее |
| Без взаимодействия | Да | Нет | Да |

### Псевдокод

```
1. Дождаться загрузки страницы
2. Найти контейнер: .ux-image-grid-container
3. Получить все img элементы внутри
4. Для каждого img:
   a. Проверить alt — содержит "Picture" (не "Video")
   b. Если да — извлечь src
   c. Трансформировать: s-l140 → s-l1600
   d. Добавить в список URL
5. Загрузить изображения по URL через HTTP
6. Сохранить в БД с SHA256 дедупликацией
```

### Реализация на Python (Playwright)

```python
from playwright.async_api import Page
from typing import List
import re


# Константы
THUMBNAIL_SELECTOR = '.ux-image-grid-container img'
SIZE_PATTERN = re.compile(r's-l\d+')
TARGET_SIZE = 's-l1600'


async def extract_ebay_image_urls(page: Page) -> List[str]:
    """
    Извлечь URL полноразмерных изображений из галереи eBay.

    Алгоритм:
    1. Найти все img в контейнере .ux-image-grid-container
    2. Фильтровать по alt: оставить только "Picture X of Y"
    3. Трансформировать URL: s-l140 → s-l1600

    Returns:
        List[str]: Список URL полноразмерных изображений
    """
    urls = []

    # Получаем все миниатюры
    images = await page.query_selector_all(THUMBNAIL_SELECTOR)

    for img in images:
        alt = await img.get_attribute('alt') or ''
        src = await img.get_attribute('src') or ''

        # Фильтруем: только фото, не видео
        if 'Picture' not in alt:
            continue

        if not src:
            continue

        # Трансформируем URL: s-l140 → s-l1600
        full_url = SIZE_PATTERN.sub(TARGET_SIZE, src)
        urls.append(full_url)

    return urls


def get_photo_count_from_alt(alt: str) -> int | None:
    """
    Извлечь общее количество фото из alt текста.

    Пример: "Picture 1 of 6" → 6
    """
    match = re.search(r'Picture \d+ of (\d+)', alt)
    return int(match.group(1)) if match else None
```

### Реализация на JavaScript (для тестирования)

```javascript
function extractEbayImageUrls() {
    const container = document.querySelector('.ux-image-grid-container');
    if (!container) return [];

    const urls = [];
    const images = container.querySelectorAll('img');

    images.forEach(img => {
        const alt = img.alt || '';
        const src = img.src || '';

        // Фильтр: только фото, не видео
        if (alt.includes('Picture') && src) {
            // Трансформация: s-l140 → s-l1600
            const fullUrl = src.replace(/s-l\d+/, 's-l1600');
            urls.push(fullUrl);
        }
    });

    return urls;
}
```

---

## Граничные случаи

| Случай | Обработка |
|--------|-----------|
| **Видео в галерее** | Фильтр по `alt`: `"Picture"` ✅, `"Video"` ❌ |
| **Нет изображений** | Вернуть пустой список, не ошибка |
| **404 страница** | Проверять ДО парсинга галереи (отдельный шаг) |
| **Cloudflare challenge** | Обработка в CloudflareHandler (уже есть) |
| **WebP не поддерживается** | Fallback: `.webp` → `.jpg` (на уровне загрузки) |
| **Листинг удалён** | Контейнер отсутствует — пустой список |

---

## ТОЧНЫЕ СЕЛЕКТОРЫ (проверено 2026-01-16)

### Основной селектор для парсинга

```css
.ux-image-grid-container img
```

**Это единственный селектор, который нужен для извлечения всех изображений!**

---

### Полные классы элементов (извлечено из DOM)

| Элемент | Полный класс | Рабочий селектор |
|---------|--------------|------------------|
| **Контейнер миниатюр** | `ux-image-grid-container filmstrip filmstrip-x` | `.ux-image-grid-container` |
| **Кнопка миниатюры** | `ux-image-grid-item image-treatment rounded-edges` | `button.ux-image-grid-item` |
| **Изображение миниатюры** | *(без класса)* | `.ux-image-grid-container img` |
| **Carousel контейнер** | `ux-image-carousel-item image-treatment active image` | `.ux-image-carousel-item` |
| **Главное изображение** | *(без класса)* | `.ux-image-carousel-item img` |

---

### Копируй и используй (Python)

```python
# =====================================================
# ТОЧНЫЕ СЕЛЕКТОРЫ eBay — ПРОВЕРЕНО 2026-01-16
# =====================================================

# Основной селектор для извлечения URL миниатюр
THUMBNAIL_IMAGES_SELECTOR = ".ux-image-grid-container img"

# Контейнер миниатюр (для проверки наличия галереи)
THUMBNAIL_CONTAINER_SELECTOR = ".ux-image-grid-container"

# Кнопка миниатюры (если нужно кликать)
THUMBNAIL_BUTTON_SELECTOR = "button.ux-image-grid-item"

# Главное изображение в carousel
MAIN_IMAGE_SELECTOR = ".ux-image-carousel-item img"

# Альтернативный селектор контейнера
FILMSTRIP_SELECTOR = ".filmstrip"
```

---

### Копируй и используй (JavaScript)

```javascript
// =====================================================
// ТОЧНЫЕ СЕЛЕКТОРЫ eBay — ПРОВЕРЕНО 2026-01-16
// =====================================================

const SELECTORS = {
    // Основной селектор для извлечения URL миниатюр
    THUMBNAIL_IMAGES: '.ux-image-grid-container img',

    // Контейнер миниатюр (для проверки наличия галереи)
    THUMBNAIL_CONTAINER: '.ux-image-grid-container',

    // Кнопка миниатюры (если нужно кликать)
    THUMBNAIL_BUTTON: 'button.ux-image-grid-item',

    // Главное изображение в carousel
    MAIN_IMAGE: '.ux-image-carousel-item img',

    // Альтернативный селектор контейнера
    FILMSTRIP: '.filmstrip'
};
```

---

### Атрибуты изображений

| Атрибут | Значение | Пример |
|---------|----------|--------|
| `src` | URL миниатюры (s-l140) | `https://i.ebayimg.com/images/g/rsUAAeSwl2dpCxa8/s-l140.webp` |
| `alt` | Тип и номер | `"Picture 1 of 6"` или `"Video 1 of 1"` |
| `class` | Пустой | *(изображения не имеют класса)* |

---

### Фильтрация по alt

```python
# Фото: alt содержит "Picture"
# Видео: alt содержит "Video" — ПРОПУСКАЕМ

alt = await img.get_attribute('alt') or ''

if 'Picture' in alt:    # ✅ Это фото — обрабатываем
    ...
elif 'Video' in alt:    # ❌ Это видео — пропускаем
    continue
```

**Формат alt:**
- Фото: `"Picture 1 of 6"`, `"Picture 2 of 6"`, ...
- Видео: `"Video 1 of 1"`

---

### Трансформация URL

```python
import re

# Паттерн размера в URL
SIZE_PATTERN = re.compile(r's-l\d+')

# Трансформация: s-l140 → s-l1600
original = "https://i.ebayimg.com/images/g/rsUAAeSwl2dpCxa8/s-l140.webp"
full_size = SIZE_PATTERN.sub('s-l1600', original)
# Результат: "https://i.ebayimg.com/images/g/rsUAAeSwl2dpCxa8/s-l1600.webp"
```

---

### Проверка селекторов (результаты тестов)

**Тест на 3 листингах:**

| Селектор | Листинг 1 | Листинг 2 | Листинг 3 | Результат |
|----------|-----------|-----------|-----------|-----------|
| `.ux-image-grid-container` | ✅ OK | ✅ OK | ✅ OK | **100%** |
| `.ux-image-grid-container img` | ✅ OK | ✅ OK | ✅ OK | **100%** |
| `.ux-image-carousel-item img` | ✅ OK | ✅ OK | ✅ OK | **100%** |
| `button.ux-image-grid-item` | ✅ OK | ✅ OK | ✅ OK | **100%** |
| `.filmstrip` | ✅ OK | ✅ OK | ✅ OK | **100%** |

---

### Fallback селекторы (если основные не работают)

| Приоритет | Селектор | Когда использовать |
|-----------|----------|-------------------|
| 1 | `.ux-image-grid-container img` | **Основной — всегда** |
| 2 | `.filmstrip img` | Если класс ux-image изменился |
| 3 | `button.ux-image-grid-item img` | Если контейнер изменился |
| 4 | `[class*="image-grid"] img` | Частичное совпадение класса |

---

## Интеграция в воркер

### Место в pipeline

```
ebay-worker-navigate (0.11)
    │   - Навигация + обход Cloudflare
    │
    ▼
ebay-worker-check-page (0.12)
    │   - Проверка 404
    │
    ▼
ebay-worker-parse-gallery (0.13)  ← ЗДЕСЬ
    │   - extract_ebay_image_urls()
    │   - Возвращает List[str] URL
    │
    ▼
ebay-worker-download-images (0.14)
    │   - aiohttp GET по каждому URL
    │   - Параллельная загрузка
```

### Пример использования в воркере

```python
async def _process_listing(self, task: dict, page: Page) -> str:
    """Обработка одного листинга eBay."""

    item_id = task["item_id"]
    url = f"https://www.ebay.com/itm/{item_id}"

    # 1. Навигация
    await self.cf_handler.handle_navigation(page, url)

    # 2. Проверка 404
    if await self.cf_handler.is_error_page(page):
        return "not_found"

    # 3. Парсинг галереи (НОВЫЙ КОД)
    image_urls = await extract_ebay_image_urls(page)

    if not image_urls:
        return "no_images"

    # 4. Загрузка изображений
    images = await self.download_images(image_urls)

    # 5. Сохранение в БД
    await self.save_images(item_id, images)

    return "completed"
```

---

## Проверка работоспособности

### Тестовые листинги

```python
TEST_LISTINGS = [
    "227060224902",  # 6 фото
    "236369773390",  # 6 фото
    "236437642111",  # 5 фото + 1 видео
]
```

### Команда для ручной проверки (DevTools Console)

```javascript
// Вставить в консоль на странице eBay листинга
(() => {
    const container = document.querySelector('.ux-image-grid-container');
    if (!container) { console.log('Container not found'); return; }

    const imgs = container.querySelectorAll('img');
    const results = [];

    imgs.forEach(img => {
        const alt = img.alt || '';
        const src = img.src || '';
        if (alt.includes('Picture')) {
            results.push({
                alt: alt,
                original: src,
                transformed: src.replace(/s-l\d+/, 's-l1600')
            });
        }
    });

    console.table(results);
    console.log(`Total photos: ${results.length}`);
})();
```

---

## Заметки

### Почему не использовать srcset главного изображения?

1. **srcset** доступен только для **текущего** отображаемого изображения
2. Чтобы получить srcset всех изображений, нужно **кликать** по каждой миниатюре
3. Трансформация URL даёт все изображения **за один проход DOM**

### Почему s-l1600, а не s-l960?

- `s-l1600` — максимальное качество, лучше для AI-анализа
- Разница в размере файла незначительна (30-140 KB)
- Agent 2 будет сравнивать детали — качество важно

### WebP vs JPG

- eBay возвращает WebP по умолчанию (современный формат)
- Если нужен JPG, можно заменить расширение: `.webp` → `.jpg`
- Оба формата доступны на CDN eBay
