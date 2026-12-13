# БПТА

## ЛР № 3 · Delivery

Рабочие экраны находятся в `frontend/app`, FastAPI и FSRS в `backend`.
Приложение использует PostgreSQL и внутренний API 0.3.0.
Для полного запуска нужен образ AI Engineer, которого пока нет в этом репозитории.
Для локальной проверки без модели используйте отдельный тестовый контур ниже.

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

### Проверка интерфейса без реального AI

Отдельный проект для синтетических данных. Команда браузерного теста заменяет
набор в **тестовой** БД. Нужны Docker Compose, Node.js и Edge. Из корня в PowerShell

```powershell
npm ci --ignore-scripts
$env:WEB_PORT=18543
docker compose --env-file .env.example -f compose.yml -f backend/tests/compose.test.yml up --build -d --wait web fixture
node backend/tests/browser.cjs
docker compose --env-file .env.example -f compose.yml -f backend/tests/compose.test.yml down
Remove-Item Env:WEB_PORT
```

Не запускайте весь стек с тестовым override. Сервис fixture подменяет только
локальный HTTP-адаптер для проверки интеграции и не измеряет качество модели.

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

## О проекте

Репозиторий предназначен для командной разработки проекта в рамках курса
«Системы искусственного интеллекта». 

Проект  заключается во внедрении искуственного ителлекта в процесс подготовки по конспекту.

В качестве входных данных имеются сам коспект и список вопросов по зачёту. 

Агент должен сформироовать карточки, представляющие собой краткую версию информации представленной в конспекте по каждому из вопросов. 

Кроме того, карточки должны повторяться с определённой частотой на основе арифметики по кривой забывания. 

Степень запоминания материала регулируется  на основе ответов, выдаваемых студентом. 

Формат ответа от студента - текст. 


## Структура проекта

Структура репозитория будет формироваться по мере развития проекта.

Текущая структура репозитория:

- `src/agent/` — логика ИИ-агента
- `src/model/` — взаимодействие с моделью
- `src/app/` — основная логика приложения
- `src/app/main.py` — точка входа приложения
- `tests/` — тесты проекта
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
- `config/` — конфигурационные файлы
- `.github/` — шаблоны и настройки GitHub
- `.github/PULL_REQUEST_TEMPLATE.md` — шаблон описания Pull Request
- `.github/workflows/ci.yml` — проверки CI
- `Dockerfile` — сборка контейнера приложения
- `compose.yml` — контур ЛР № 3, сборка через `backend/Dockerfile`
- `compose.dev.yml` — конфигурация Docker Compose для dev-окружения
- `.env.example` — пример переменных окружения
- `.gitignore` — список файлов и каталогов, которые не должны попадать в Git
- `CONTRIBUTING.md` — правила работы с репозиторием
- `AGENTS.md` — инструкции для агента и привязка проекта к курсу Disputa
- `disputa.ps1` — запуск Disputa с закреплённым курсом проекта
- `README.md` — описание проекта и инструкция по запуску

Каталоги `src/agent/`, `src/model/`, `tests/` и `config/` пока пустые; Git не сохраняет пустые каталоги.

### Требования к отдельному окружению ЛР № 2

Для запуска dev-окружения необходимо установить:

- Docker
- Docker Compose

### Переменные окружения

В репозитории находится файл `.env.example`, содержащий шаблон необходимых
переменных окружения.

Dev-окружение запускается после клонирования без `.env`. Для изменения настроек
можно создать локальный файл `.env`.

Для PowerShell:

```powershell
Copy-Item .env.example .env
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

## Правила работы с репозиторием

## Разработка

Правила работы с репозиторием, именования веток, оформления коммитов и Pull Request описаны в [CONTRIBUTING.md](CONTRIBUTING.md).

## Документация

Дополнительная документация проекта будет размещаться в каталоге `docs/`.

## Статус проекта

Проект находится на начальном этапе разработки.
