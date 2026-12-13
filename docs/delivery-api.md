# API веб-приложения ЛР № 3

[FastAPI](../backend/main.py) обслуживает запросы одного origin. Caddy проксирует
только /api/*. Для записи обязателен заголовок Origin текущего сайта. В demo
сначала нужен GET для установки Secure HttpOnly SameSite=Strict cookie на 24 часа.
Сервер выбирает контекст сам. Для каждого нового действия POST /api/action нужен
Idempotency-Key UUID. Повтор того же JSON с тем же ключом возвращает сохранённое
подтверждение. При конфликте полезной нагрузки возвращается 409.

## Запросы UI

* GET /api/state → 200 JSON. Без набора возвращает mode, demo, options, sample,
  fixture (маркер изолированного тестового запуска, в обычном режиме null).
  При наличии набора добавляет document UUID, notes и questions (имена файлов),
  list (строки вопросов), frozen, job, deck_status, pending, session, progress.
  job может быть null. Поля status, target и details содержат состояние последней
  операции, UUID заменяемой карточки и счётчики total_chunks, completed_chunks,
  chunk_errors, saved, rejected. До завершения часть полей отсутствует.
  deck_status описывает последнюю генерацию всей колоды. UI обновляет состояние
  каждые две секунды во время обработки.
* POST /api/materials принимает multipart/form-data с notes и questions.
  В demo отправляется пустая форма для встроенного набора. При замене нужен
  replace с UUID текущего документа, при активной сессии ещё и abandon=true.
  Успех возвращает 200 и объект с новым document. Загрузка не запускает AI.
* POST /api/action принимает JSON с action и document из состояния (null до загрузки).
  Ответ 200 `{"ok":true}` подтверждает запись команды. Состояние читается заново,
  включая возможный отказ AI. Пример `{"document":"11111111-1111-4111-8111-111111111111","action":"generate"}`.
* GET /health проверяет app и БД внутри Compose. Готовность моделей проверяют отдельно.

| action | Дополнительные поля | Эффект |
|---|---|---|
| local, cloud | confirm=true для cloud | Выбор адаптера вне операции |
| generate | — | Проход по всем фрагментам, включая повтор после ошибки |
| regenerate | card UUID | Заменить одну pending при успешном результате |
| accept, delete | card UUID | Запустить расписание либо логически удалить |
| edit | card, question, answer, confirm=true | Сохранить ручную правку для повторной приёмки |
| start | confirm=true для partial | Зафиксировать все доступные карточки |
| pause, resume | card | Приостановить или продолжить очередь |
| answer | card, answer | Создать попытку и запросить оценку |
| retry, dispute | card, attempt UUID | Повторить неудачный вызов либо оспорить вердикт |
| next | card, attempt, grade при обязательной самооценке или необязательный feedback при споре | Сохранить итог и передвинуть курсор |

session равна null либо содержит id карточки, question, pos (с нуля), total,
paused и attempt. Только после ответа выдаются reference_answer и source_quote.
В attempt есть id, answer, disputed, mandatory и evaluation (null при сбое).
grade принимает correct, partially_correct или incorrect. В progress выдаются
cards с last и closed, due, percent, history, cycles, seconds, north_star и forecast.
Отсутствующее измерение имеет значение null. Даты следующего показа скрыты.

### Спор и повторение

1. После уверенной оценки действие `dispute` помечает попытку, сохраняет
   исходную оценку и единственное событие `grade_disputed`. В состоянии видны
   эталон, `disputed=true` и `mandatory=false`. До `next` расписание прежнее.
2. По UC-05 §2б студент может оставить мнение `feedback=knew|unknown`
   («Знал» или «Не знал»). По UC-04 §6а итог всегда `disputed` с источником
   `system`. Передавать `grade` при споре нельзя (409). Ответ без мнения допустим.
3. Действие `next` атомарно записывает review, применяет FSRS Again один раз
   и переходит к следующей карточке. Повтор той же команды с прежним ключом
   не создаёт вторую запись. История содержит attempt, model_result,
   disputed, dispute_feedback, result, assessed_by и номер цикла.
4. Снимок очереди не расширяется. Когда наступит срок, оспоренные карточки
   идут первыми при следующем старте. Повторная попытка получает новый UUID.
   Статус последнего ответа — «Требует внимания». Спор не закрывает карточку,
   не отменяет прошлые верные ответы и не переписывает уже достигнутый North Star.
5. При сбое, confidence ниже 0.70 или requires_self_check действует отдельный
   путь `mandatory=true`. В нём нужен grade, спор недоступен. После сбоя можно
   повторить вызов через `retry` с той же попыткой.

Ранее завершённые попытки сохраняют первоначальный итог. Миграция 003
не меняет их оценки и расписание задним числом. Внутренний AI API 0.3.0
не получает новых полей или статусов.

Ошибки приложения возвращают JSON с detail. 403 означает чужой origin либо
запрещённые данные demo, 409 — конфликт состояния или ключа, 413 — размер,
422 — невалидные поля или файлы, 429 — лимит. При обрыве связи сначала прочитайте
состояние. Автоматический повтор POST к модели отключён.

## Связь с внутренним API

Сохранён [контракт 0.3.0](../api/openapi.yaml). Изменения к [mapping ЛР № 2](architecture/api-mapping.md)
ограничены слоем приложения.

| Объект | Хранение |
|---|---|
| SourceChunk | chunk_id → source_chunk.sequence_no внутри document_id, source_page → page_number, source_locator без изменений, text → content. Границы в document.source_text заданы start_offset и end_offset |
| JobAccepted, GenerationJob | job_id → generation_job.remote_id, document_id и status напрямую, id локальный. created_at локальное время создания. total_chunks, completed_chunks, chunk_errors, usage, model и fallback_used → details. cards разбираются отдельно. target указывает перегенерацию |
| Card | chunk_id разрешается в source_chunk_id с проверкой страницы и локатора. question, card_type, formula, variables напрямую. answer → reference_answer, source_fragment → source_quote, approval_status pending → draft. id создаёт app |
| AnswerEvaluation | status, explanation, matched_points, missing_points, factual_errors, confidence, requires_self_check и usage → attempt.evaluation. Финальная review получает тот же UUID, model_result, model_confidence, requires_self_check, disputed и result. assessed_by model/student соответствует источнику ai/self |
| FSRS | review_schedule.state и next_due_at, review.rating. study_session.queue и pos фиксируют снимок и курсор. Первый закрытый цикл хранится в document.north_star |

В прогнозе при единственном Good каждый ещё не закрытый вопрос учитывается
только при первом показе. Поэтому достаточно посчитать остаток текущей сессии
и различные будущие моменты первых показов остальных незакрытых карточек.
Все уже доступные объединяются в одну группу. Реальные расписания не меняются.
