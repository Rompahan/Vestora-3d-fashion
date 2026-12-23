# VESTORA — Onboarding Guide

Добро пожаловать в проект **VESTORA**! Это инновационная fashion-tech платформа для параметрической генерации 3D-тел человека и виртуальной примерки одежды.

Этот документ поможет вам быстро развернуться и начать работу над проектом.

## 🌟 Видение продукта

VESTORA позволяет пользователям:
1. Вводить свои антропометрические данные.
2. Генерировать 3D-модель тела на основе измерений.
3. Виртуально примерять и кастомизировать одежду.
4. Использовать AI для изменения дизайна одежды.

## 🛠 Технологический стек

### Frontend
- **React 19** + **TypeScript**
- **Vite** (сборка)
- **Three.js** + **React Three Fiber** + **Drei** (3D визуализация)
- **Tailwind CSS 4** (стилизация)

### Backend
- **Python 3.11+**
- **FastAPI** (API оркестратор)
- **Blender 4.5 LTS** (движок генерации геометрии)
- **MPFB2** (плагин MakeHuman для Blender)

## 📁 Структура репозитория

```text
vestora-mvp-clean/
├── backend/                # Исходный код бэкенда
│   ├── app/                # FastAPI приложение
│   │   └── main.py         # Точка входа API
│   ├── blender/            # Скрипты для работы внутри Blender
│   │   ├── base_human.blend # Базовая 3D-модель человека
│   │   ├── generate_body.py # Основной скрипт генерации
│   │   └── measurement_engine.py # Движок обсчета измерений
│   ├── tests/              # Тесты Body Engine
│   └── generated/          # Временное хранилище моделей (в .gitignore)
├── src/                    # Исходный код фронтенда
│   ├── components/         # React компоненты
│   ├── App.tsx             # Основной компонент и роутинг
│   ├── Landing.tsx         # Главная страница (Landing Page)
│   └── main.tsx            # Точка входа React
├── public/                 # Статические ассеты и базовые 3D-модели
├── package.json            # Зависимости фронтенда
└── README.md               # Этот файл
```

## 🚀 Быстрый старт

### 1. Установка Frontend
Если вы работаете **только над Landing Page**, вам **не обязательно** устанавливать Blender и Python.

Из корня репозитория с Node.js (22.12+ или 24+) выполните:

```bash
npm ci
npm run dev
```

Фронтенд будет доступен по адресу `http://localhost:5173`.

Для проверки production-сборки используйте `npm run build`, `npm run lint` и `npm run preview`.

### 2. Установка Backend (необязательно для Frontend-задач)

Для полной работы Body Engine требуются:

- Python 3.11+
- Blender 4.5 LTS
- Установленный и включённый в Blender плагин MPFB2

Все команды ниже выполняются **из корня репозитория**.

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.app.main:app --reload
```

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.app.main:app --reload
```

API будет доступно по адресу `http://127.0.0.1:8000`. Проверьте состояние движка на `http://127.0.0.1:8000/api/health` и документацию API на `http://127.0.0.1:8000/docs`.

### 3. Конфигурация

По умолчанию Frontend обращается к локальному API. Для другого окружения скопируйте `.env.example` в `.env.local` в корне репозитория и установите `VITE_API_BASE_URL` в адрес API. Например, `https://api.example.com`. Пустое значение поддерживает проксирование API и моделей через домен Frontend. Перезапустите Vite после изменения переменной, для production требуется повторная сборка.

Backend читает следующие переменные окружения при запуске:

| Переменная | Назначение |
| --- | --- |
| `BLENDER_EXECUTABLE` | Необязательный абсолютный путь к Blender. По умолчанию определяется по ОС или через PATH. |
| `VESTORA_CORS_ORIGINS` | Разрешённые адреса Frontend через запятую. По умолчанию localhost и 127.0.0.1 на портах 5173 и 4173. |

Пример для macOS/Linux:

```bash
export VESTORA_CORS_ORIGINS="http://localhost:5173,https://vestora.example.com"
export BLENDER_EXECUTABLE="/Applications/Blender.app/Contents/MacOS/Blender"
python -m uvicorn backend.app.main:app --reload
```

В PowerShell используйте `$env:VESTORA_CORS_ORIGINS = "http://localhost:5173,https://vestora.example.com"` и задайте `$env:BLENDER_EXECUTABLE` при необходимости.

### 4. Проверка Body Engine

Из корня репозитория:

```bash
python backend/tests/test_bodies.py
```

Dressing Room поддерживает восемь параметров в сантиметрах. API возвращает исходные и фактически измеренные величины с погрешностями; при недостижимой комбинации параметров возвращается HTTP 422. Точные определения измерений описаны в [ARCHITECTURE.md](ARCHITECTURE.md).

### 5. Виртуальная примерка (Garment Fitting)

В Dressing Room выберите футболку, худи или куртку и нажмите Generate Body. После генерации тела приложение автоматически запросит примерку. Смена фасона запускает новый расчёт. Включите Fabric drape (preview), чтобы добавить физическую драпировку ткани в Blender. API возвращает GLB одежды, метрики контактов с аватаром и результат симуляции. Если сгенерированный ранее GLB содержит только геометрию тела, создайте аватар заново, чтобы получить нужные анатомические ориентиры.

Интеграционные тесты трёх фасонов для двух разных размеров тела:

```bash
python backend/tests/test_garment_fitting.py
python backend/tests/test_garment_fitting.py --simulate-cloth
```

### 6. AI Design

В Dressing Room выберите изделие, сгенерируйте тело и введите команду в AI Design, например `Сделай оверсайз, укороти рукава на 3 см и сделай синим`. Нажмите Apply design. Параметры действуют на выбранное изделие и повторно запускают примерку, включая физическую драпировку, если она включена. Reset возвращает исходный дизайн.

Поддерживаются три посадки (regular, slim, oversized), изменение длины изделия от −12 до +6 см, рукавов от −15 до +8 см, цвет HEX, деним и камуфляж. Ограничения конкретного аватара и фасона отображаются после расчёта. Новые карманы, воротники и другие изменения топологии пока не поддерживаются.

По умолчанию работает локальный разбор типовых команд на русском и английском. Для использования Gemini задайте ключ в окружении **Backend** перед запуском сервера:

```bash
export GEMINI_API_KEY="<ваш ключ>"
python -m uvicorn backend.app.main:app --reload
```

`GEMINI_MODEL` позволяет переопределить модель (по умолчанию `gemini-helium`). Интерфейс показывает выбранный режим. В запрос Gemini входят идентификатор изделия, команда и текущие параметры дизайна. Ошибки провайдера отображаются в интерфейсе. Ключ хранится только на Backend.

Проверка интерпретации команд и схемы ответа Gemini:

```bash
python -m unittest backend.tests.test_ai_design
python backend/tests/test_garment_fitting.py --design
```

### 7. Tech Pack для ателье

После генерации аватара и успешной примерки откройте блок Tech Pack в Dressing Room. Можно скачать PDF (три страницы) или ZIP с PDF, таблицей CSV, спецификацией JSON, видами спереди и сзади, GLB изделия и референсом ткани, если он задан. При изменении AI Design экспорт связан с новым результатом примерки. Загруженная пользователем ткань включается как референс; исходный GLB сохраняет материал, применённый Backend.

Tech Pack создаётся из сохранённого результата примерки по `fit_id` (`POST /api/tech-pack/export`). Он включает восемь запрошенных и фактических мерок тела, целевые размеры направляющих 3D-примерки, фактические габариты итоговой сетки, запрошенный и применённый дизайн, данные о контактах и драпировке. Виды строятся непосредственно из итоговой GLB-геометрии. Для старого аватара без записи мерок документ содержит отметку об отсутствии данных; сгенерируйте аватар заново для заполненной спецификации.

Документ предназначен для разработки образца. Состав и плотность ткани, фурнитура, лекала, припуски, плоские контрольные измерения, допуски и градация подлежат подтверждению ателье. Новые Python-зависимости устанавливаются командой `python -m pip install -r backend/requirements.txt`.

Интеграционная проверка экспорта всех трёх фасонов:

```bash
python -m unittest backend.tests.test_tech_pack
```

### 8. Docker и Linux VPS

Для развёртывания всего приложения на Linux x86_64 с Docker Engine и Compose v2 выполните из корня репозитория:

```bash
docker compose up --build -d --wait
```

Для Linux ARM64 (Oracle Ampere A1) укажите `VESTORA_PLATFORM=linux/arm64` перед командой. Откройте `http://127.0.0.1:8080/app`. Контейнер включает production-сборку Frontend, FastAPI, Blender 4.5.13 (x86_64) или 4.3.2 (ARM64) и MPFB 2.0.18. Body Engine и Garment Fitting выполняются через ограниченную SQLite-очередь. Модели, записи Tech Pack и статусы задач хранятся в постоянном Docker volume `vestora-data`. HTTPS-конфигурация VPS, резервные копии и проверки описаны в [руководстве по деплою](deploy/README.md).

## 🛠 Устранение неполадок

- **CORS Error** — убедитесь, что адрес Frontend присутствует в `VESTORA_CORS_ORIGINS`.
- **Blender not found** — установите `BLENDER_EXECUTABLE` в путь к исполняемому файлу Blender и перезапустите API.
- **Модель не грузится** — проверьте `VITE_API_BASE_URL`, запрос `/api/health` и установку MPFB2.

## 🔗 Дополнительная документация

- [ARCHITECTURE.md](ARCHITECTURE.md) — детальное описание архитектуры.
- [CONTRIBUTING.md](CONTRIBUTING.md) — правила разработки и чек-лист.
- [ROADMAP.md](ROADMAP.md) — текущий статус и планы.

---
🤖 Generated for VESTORA team.
