# БПТА

БПТА — учебный проект по дисциплине «Системы искусственного интеллекта».
Студент загружает конспект и вопросы, проверяет карточки, отвечает на них
и отслеживает прогресс. Расписание повторений рассчитывает FSRS 6.3.0.
Интерфейс и FastAPI работают с PostgreSQL. Реальный AI-сервис подключается отдельно.

## ЛР № 3 · Запуск с тестовым HTTP-адаптером

Из корня проекта с Docker Compose v2 и Python 3.11+ выполните

```sh
python scripts/check-lab3.py --serve
```

Дождитесь адреса `http://localhost:<порт>` в терминале. Откройте его,
загрузите [конспект](backend/tests/notes.txt) и [вопросы](backend/tests/questions.txt),
сформируйте и примите карточку. В тренировке ответ `dispute-test` даёт
уверенный тестовый вердикт с кнопкой «Оспорить оценку». Остальные ответы
вызывают самопроверку. Никакая языковая модель в этом режиме не вызывается.
Для остановки нажмите Enter в терминале. Тестовые данные удалятся.

### Автоматическая проверка ЛР № 3

Нужны также Node.js 22+ и Edge в Windows или Chromium Playwright в Linux.
В Linux после установки пакетов выполните `npx playwright-core install --with-deps chromium`.

```sh
npm ci --ignore-scripts
python scripts/check-lab3.py
```

Скрипт использует самостоятельный [тестовый Compose](backend/tests/compose.test.yml),
случайное имя проекта, свободный порт loopback, отдельные сети и том.
Он читает `.env.example`, игнорирует переменные COMPOSE_* и не подключает
рабочие тома. Базы bpta_test и bpta_browser разделяют pytest и браузер.
Маркер запуска проверяется до загрузки файлов. Проверка останавливает и снова
поднимает все четыре контейнера, завершает спор, затем удаляет только свой проект
и его тома. Не объединяйте тестовую конфигурацию с рабочей.

## ЛР № 3 · Подключение настоящего AI-сервиса

Для этого режима требуется внешний образ AI Engineer с [OpenAPI 0.3.0](api/openapi.yaml),
`/ready` на порту 8000, хранилищем `/jobs` и поддержкой переменных из
[compose.yml](compose.yml). Совместный запуск с моделью пока не подтверждён.

1. Создайте `.env` по образцу `.env.example` или дополните существующий файл.
   Задайте `AGENT_IMAGE` с реализацией OpenAPI, `SERVICE_TOKEN`, `POSTGRES_PASSWORD`,
   `TRACE_PASSWORD`, `NEXTAUTH_SECRET`, `SALT` разными случайными строками
   (например, по 32 байта в hex). Для Langfuse задайте ключи проекта
   `LANGFUSE_PUBLIC_KEY` и `LANGFUSE_SECRET_KEY` с префиксами pk-lf- и sk-lf-.
   Ключ `AI_API_KEY` нужен для облачного адаптера. Локальный адаптер его не получает.
2. При первой установке подготовьте веса в том же Compose-проекте.

   ```sh
   docker compose up -d ollama
   docker compose exec ollama ollama pull qwen3.5:4b
   docker compose exec ollama ollama show qwen3.5:4b
   ```

3. Запустите `docker compose up --build`. Проверьте `docker compose ps`.
   Откройте http://localhost:8080 и загрузите [конспект](backend/tests/notes.txt)
   и [вопросы](backend/tests/questions.txt). Выберите генерацию, примите карточки,
   пройдите очередь и проверьте прогресс. Для облака нужно отдельное согласие в UI.
   Остановка через `docker compose down` сохраняет тома.

### База данных и демо

Миграции выполняются автоматически. Повторный запуск вручную через
`docker compose run --rm app python -m backend.models.db`.
Перед переносом ЛР № 2 проверьте копию на отдельном проекте. Выгрузка и
восстановление в **пустую** БД до старта app (укажите имя своего контейнера
источника через соответствующий Compose-проект)

```sh
docker compose exec db pg_dump -U bpta -Fc -f /tmp/bpta.dump bpta
docker compose cp db:/tmp/bpta.dump ../bpta.dump
docker compose -p bpta-restore up -d --wait db
docker compose -p bpta-restore cp ../bpta.dump db:/tmp/bpta.dump
docker compose -p bpta-restore exec db pg_restore -U bpta -d bpta --exit-on-error /tmp/bpta.dump
docker compose -p bpta-restore run --rm app python -m backend.models.db
```

Для HTTPS-демо используйте отдельный сервер, DNS, порты 80/443, отдельные
секреты и тома. В серверном `.env` задайте `APP_MODE=demo`, `DEMO_DOMAIN`
без схемы, `COMPOSE_FILE=compose.yml:compose.demo.yml` (Linux, Compose ≥2.24.4).
Подготовьте модель и запустите те же команды через утверждённый процесс деплоя.
Внешний доступ только через Caddy. Langfuse доступен внутри сети.
Ограничения, API и результаты приведены в [отчёте Delivery](docs/agent-workflow.md).

[![CI](https://github.com/vstu-sii/bpta-34y8/actions/workflows/ci.yml/badge.svg)](https://github.com/vstu-sii/bpta-34y8/actions/workflows/ci.yml)



Учебный командный проект по дисциплине «Системы искусственного интеллекта».

## Структура проекта

- `backend/main.py`, `backend/materials.py`, `backend/study.py` — FastAPI, загрузка, попытки, расписание и прогресс
- `backend/agent.py` — клиент AI, проверка и сохранение результатов
- `backend/models/`, `migrations/` — подключение к PostgreSQL и миграции ЛР № 3
- `backend/tests/`, `scripts/check-lab3.py` — тестовые данные, адаптер, pytest и Playwright
- `frontend/app/`, `frontend/Caddyfile` — четыре экрана и прокси ЛР № 3
- `src/app/main.py`, `Dockerfile` — HTTP-заглушка для ЛР № 2
- `docs/` — документация
- `docs/brief.md` — описание проблемы и проекта
- `docs/prd.md` — продуктовые требования
- `docs/research.md`, `docs/insights.md`, `docs/hypotheses.md` — исследование, выводы и гипотезы
- `docs/glossary.md` — словарь терминов проекта
- `docs/model-candidates.md` — кандидаты моделей и их сравнение
- `docs/experiments/` — описания и код экспериментов
- `docs/quality/` — критерии успеха, черновик DoD и план эталонного набора данных
- `docs/pictures/` — изображения для документации
- `docs/architecture/`, `docs/adr/` — C4-диаграммы и архитектурные решения лабораторной 2
- `aact.config.ts` — правила проверки архитектуры
- `database/` — SQL-схема, ERD и заготовка миграций
- `frontend/prototype/` — интерактивный прототип и скриншоты
- `scripts/capture-prototype.cjs` — проверка и съёмка прототипа в Edge
- `api/openapi.yaml` — канонический AI-контракт; `docs/api/openapi.yaml` — совместимая копия
- `package.json`, `package-lock.json` — зафиксированные aact и Playwright
- `scripts/check-delivery.py`, `scripts/check-compose.py` — проверки комплекта и изолированного стека
- `.github/` — шаблоны и настройки GitHub
- `.github/PULL_REQUEST_TEMPLATE.md` — шаблон описания Pull Request
- `.github/workflows/ci.yml` — проверки CI
- `compose.yml` — контур ЛР № 3, сборка через `backend/Dockerfile`
- `compose.dev.yml` — конфигурация Docker Compose для dev-окружения
- `.env.example` — пример переменных окружения
- `.gitignore` — список файлов и каталогов, которые не должны попадать в Git
- `CONTRIBUTING.md` — правила работы с репозиторием
- `AGENTS.md` — инструкции для агента и привязка проекта к курсу Disputa
- `disputa.ps1` — запуск Disputa с закреплённым курсом проекта
- `README.md` — описание проекта и инструкция по запуску

## ЛР № 2 · Архивный прототип

Нужны Docker и Docker Compose. Следующие команды относятся только к ЛР № 2.

### Переменные окружения

В репозитории находится файл `.env.example`, содержащий шаблон необходимых
переменных окружения.

Dev-окружение запускается после клонирования без `.env`. Для изменения настроек
можно создать локальный файл `.env`.

Для PowerShell:

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

`POSTGRES_PASSWORD` можно переопределить в `.env`. Если переменная отсутствует
или пуста, Compose использует учебный пароль `local-dev-change-me`.
Он предназначен только для локальной БД, порт которой не публикуется на хост.
Для лабораторной 2 добавлены `WEB_PORT=8080` и `APP_PORT=8000`;
при отсутствии этих переменных используются указанные значения по умолчанию.
### Запуск dev-окружения

Запуск выполняется командой

```powershell
docker compose -f compose.dev.yml up -d --wait
```

Для ЛР № 2 используйте только `-f compose.dev.yml`.

Для проверки без изменения существующего `.env`:
`docker compose --env-file .env.example -f compose.dev.yml up -d --build --wait`.
Пароль из примера — только для локальной учебной БД; наружу её порт не публикуется.

Прототип доступен на http://localhost:8080, API-заглушка — на
http://localhost:8000/health. AI-сервис и PostgreSQL доступны только внутри
сетей Compose. API и AI пока не реализуют бизнес-операции и не подключаются
к БД или модели. Начальная схема применяется только к пустому volume.

Проверка архитектуры: `npm ci --ignore-scripts`, `npm run check:architecture`
(Node.js 22+). Прототип: `npm run check:prototype` (Edge в Windows).
Проверка изолированного Compose и 10 SQL-условий: `python scripts/check-compose.py`.
Она создаёт отдельные контейнеры/БД на свободных портах и удаляет только их.
Статическая сверка: `python -m pip install -r scripts/requirements.txt`,
`python scripts/check-delivery.py`.
Описание проекта архитектуры и открытых согласований —
[docs/architecture/README.md](docs/architecture/README.md).
Полный отчёт Delivery: [docs/architecture/delivery-report.md](docs/architecture/delivery-report.md).

проверка состояния сервисов:

```powershell
docker compose -f compose.dev.yml ps
```

остановка окружения:

```powershell
docker compose -f compose.dev.yml down
```



## Команда

| Участник | Роль |
|:----------:|:------:|
| Анастасия | Модель |
| Анна | Качество |
| Роман | Продукт |
| Иван | Выкатка |

## Разработка

Правила работы с репозиторием, именования веток, оформления коммитов и Pull Request описаны в [CONTRIBUTING.md](CONTRIBUTING.md).

## Документация

- [Контракт приложения и хранение](docs/delivery-api.md)
- [Отчёт Delivery ЛР № 3](docs/agent-workflow.md)
- [Архитектура ЛР № 2](docs/architecture/README.md)
