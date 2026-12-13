const view = document.querySelector("#view"),
  notice = document.querySelector("[role=alert]");
const grades = {
  correct: "Верно",
  partially_correct: "Частично верно",
  incorrect: "Неверно",
};
const labels = {
  queued: "В очереди",
  running: "Генерация",
  completed: "Готово",
  partial: "Обработано частично",
  failed: "Сбой генерации. Проверьте доступность AI и повторите запрос.",
};
const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const btn = (a, t, off = false, primary = false) =>
  `<button data-action="${a}" class="${primary ? "primary" : ""}" ${off ? "disabled" : ""}>${t}</button>`;
const stat = (t, n) => `<section>${t}<b>${n ?? "—"}</b></section>`;
let state = {},
  selected,
  editing = false,
  filter = "",
  timer,
  loading = false;
async function api(url, body) {
  const headers = {},
    opts = { headers };
  if (body) {
    opts.method = "POST";
    if (body instanceof FormData) opts.body = body;
    else {
      headers["Content-Type"] = "application/json";
      headers["Idempotency-Key"] = crypto.randomUUID();
      opts.body = JSON.stringify(body);
    }
  }
  const response = await fetch("/api/" + url, opts);
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "Ошибка запроса. Проверьте данные и соединение.",
    );
  return data;
}
async function refresh(task) {
  if (loading) return;
  clearTimeout(timer);
  loading = true;
  view.inert = true;
  notice.textContent = task ? "Выполняем запрос…" : "";
  try {
    if (task) await task();
    state = await api("state");
    notice.textContent = "";
    render();
  } catch (e) {
    notice.textContent =
      e.message + " Обновите страницу для проверки состояния.";
  } finally {
    loading = false;
    view.inert = false;
  }
}
function jobInfo(j) {
  if (!j) return "";
  const x = j.details;
  return `<aside><strong>${labels[j.status]}</strong> · ${x.completed_chunks} из ${x.total_chunks} фрагментов
 <progress max="${x.total_chunks}" value="${x.completed_chunks}"></progress>
 ${(x.chunk_errors || []).map((e) => `<p>Фрагмент ${e.chunk_id} · ${esc(e.code)} — ${esc(e.message)}</p>`).join("")}
 ${x.rejected ? "Не прошли проверку источника — " + x.rejected : ""}</aside>`;
}
function home(s, p, busy) {
  const n = p?.cards.length || 0,
    m = s.pending?.length || 0;
  const ready =
    s.session ||
    (p?.due && !m && ["completed", "partial"].includes(s.deck_status));
  return `<h1>Набор материалов</h1><p>Один набор за раз · ${s.fixture ? "Тестовый HTTP-адаптер без модели" : s.demo ? "Демо на учебных данных" : "Локальное хранилище"}</p>
 <section><h2>${s.document ? "Загруженные материалы" : "Добавьте конспект и вопросы"}</h2>
 ${s.document ? `<p>Конспект · ${esc(s.notes)}<br>Вопросы · ${esc(s.questions)}</p><details><summary>Список вопросов (${s.list.length})</summary><ol>${s.list.map((q) => `<li>${esc(q)}</li>`).join("")}</ol></details>` : ""}
 <form>${s.demo ? "" : `<div class="grid"><label>Конспект до 10 МиБ<input required type="file" name="notes" accept=".txt,.md,.pdf"></label><label>Вопросы по одному на строку<input required type="file" name="questions" accept=".txt"></label></div>`}
 <button ${busy ? "disabled" : ""}>${s.document ? "Заменить набор" : s.demo ? "Загрузить демо-набор" : "Загрузить материалы"}</button></form></section>
 <div class="row">Модель · ${s.mode === "cloud" ? "Облачная" : "Локальная"} ${btn(s.mode === "cloud" ? "local" : "cloud", s.mode === "cloud" ? "Перейти на локальную" : "Выбрать облачную", busy || s.session)}</div>
 ${jobInfo(s.job)}
 <div class="grid">${stat("Карточек в наборе", n + m)}${stat("Статус приёмки", n + " из " + (n + m) + " приняты")}</div>
 <p></p><div class="grid">${btn("generate", ["failed", "partial"].includes(s.job?.status) ? "Повторить генерацию" : "Сформировать карточки", busy || !s.document || s.frozen, true)}
 <a class="link" href="#review">Перейти к приёмке</a>
 ${btn("start", s.session ? "Продолжить повторение" : "Начать повторение", !ready || busy)}
 <a class="link" href="#progress">Посмотреть прогресс</a></div>
 <small>${busy ? "Дождитесь окончания генерации." : m ? "Примите или удалите все карточки перед тренировкой." : s.frozen ? "Колода зафиксирована. Изменить её можно заменой набора." : !n ? "Для начала повторения нужна принятая карточка." : ""}</small>`;
}
function review(s, p, busy) {
  const c = s.pending.find((x) => x.id === selected) || s.pending[0];
  if (!c)
    return (
      "<h1>Приёмка карточек</h1>" + jobInfo(s.job) + "Нет карточек на проверке."
    );
  selected = c.id;
  return `<h1>Карточки на приёмке</h1>${s.pending.length} ожидают · ${p.cards.length} приняты
 ${busy || s.job?.target ? jobInfo(s.job) : ""}
 <div class="split"><section class="queue">${s.pending.map((x) => `<button class="${x.id === selected ? "selected" : ""}" data-id="${x.id}">${esc(x.question)}</button>`).join("")}</section>
 <section><small>Вопрос</small>${editing ? `<textarea id="q" ${s.demo ? "readonly" : ""}>${esc(s.sample || c.question)}</textarea>` : `<h2>${esc(c.question)}</h2>`}
 <small>Эталонный ответ</small>${editing ? `<textarea id="answer" ${s.demo ? "readonly" : ""}>${esc(s.options[0] || c.reference_answer)}</textarea>` : esc(c.reference_answer)}
 <small>${esc(c.card_type)} · ${esc(c.source_locator)}</small>
 ${c.formula ? esc(c.formula) + " · " + esc(c.variables.join(", ")) : ""}
 <aside><strong>Цитата из конспекта</strong><br>${esc(c.source_quote)}</aside>
 <div class="grid">${editing ? btn("edit", "Подтвердить правку", busy, true) + btn("toggle", "Отмена") : btn("accept", "Принять", busy, true) + btn("toggle", "Редактировать", busy) + btn("delete", "Удалить", busy) + btn("regenerate", "Перегенерировать", busy)}</div></section></div>`;
}
function study(s, p) {
  const c = s.session,
    a = c?.attempt,
    e = a?.evaluation;
  if (!c || c.paused)
    return `<h1>Сессия повторения</h1><p>${c ? "Сессия приостановлена" : p.due ? "Доступно для повторения · " + p.due : "Нет карточек для повторения"}</p><a class="link" href="#home">К материалам</a>`;
  return `<h1>Сессия повторения</h1>Карточка ${c.pos + 1} из ${c.total}<progress value="${c.pos + 1}" max="${c.total}"></progress>
 <section><h2>${esc(c.question)}</h2><label>Ваш ответ
 ${a ? esc(a.answer) : s.demo ? `<select id="answer">${s.options.map((t) => `<option>${esc(t)}</option>`).join("")}</select>` : '<textarea id="answer" maxlength="3000"></textarea>'}</label>
 ${a ? "" : btn("answer", "Проверить ответ", false, true)}</section>
 ${
   a
     ? `<aside><h2>${e ? grades[e.status] : "AI не оценил ответ"}</h2>
 ${e ? esc(e.explanation) + `<p>Пропуски · ${esc(e.missing_points.join(", ") || "—")}<br>Ошибки · ${esc(e.factual_errors.join(", ") || "—")}</p>` : btn("retry", "Повторить проверку")}
 <small>Эталонный ответ</small>${esc(c.reference_answer)}
 <small>Цитата</small>${esc(c.source_quote)}
 ${
   a.disputed
     ? `<p class="warn">Оценка оспорена. Карточка вернётся в следующей доступной сессии. Ответ не засчитан.</p>
        <label>Как вы оцениваете свой ответ? Только для разбора, на повторение не влияет.
        <select id="feedback"><option value="">Не указывать</option><option value="knew">Знал</option><option value="unknown">Не знал</option></select></label>`
     : a.mandatory
       ? `<label>Выберите самооценку<select id="grade"><option value="">Не выбрана</option>${Object.entries(
           grades,
         )
           .map(([v, t]) => `<option value="${v}">${t}</option>`)
           .join("")}</select></label>`
       : btn("dispute", "Оспорить оценку")
 }</aside>${btn("next", "Далее", a.mandatory, true)}`
     : ""
 }
 ${btn("pause", "Приостановить")}`;
}
function progress(s, p) {
  const status = (c) =>
    !c.last
      ? "Не начато"
      : c.last === "correct"
        ? "Усвоено"
        : "Требует внимания";
  return `<h1>Прогресс усвоения</h1><div class="grid">${stat("Принято", p.cards.length)}${stat("Закрыто хотя бы раз", p.percent + "%")}${stat("К повторению", p.due)}${stat("Завершено циклов", p.cycles)}${stat("North Star · циклов до закрытия", p.north_star)}${stat("Оценка оставшихся циклов при верных ответах", p.forecast)}</div>
 <section><h2>Вопросы</h2><label>Последняя оценка<select id="filter">${["", "Не начато", "Усвоено", "Требует внимания"].map((x) => `<option value="${x}" ${filter === x ? "selected" : ""}>${x || "Все статусы"}</option>`).join("")}</select></label>
 <ol>${
   p.cards
     .filter((x) => !filter || status(x) === filter)
     .map((x) => `<li><span>${status(x)}</span>${esc(x.question)}</li>`)
     .join("") || "Нет карточек"
 }</ol></section>
 <section><h2>История</h2>${
   p.history
     .map((x) => {
       const outcome =
         x.result === "disputed"
           ? `Оспорено · назначен повтор (AI предлагал «${grades[x.model_result]}»)`
           : `${grades[x.result] || "Пропущено"} (${x.assessed_by === "student" ? "самооценка" : "AI"})`;
       return `<p>${new Date(x.created_at).toLocaleString("ru")} · ${esc(x.question)} · ${outcome}</p>`;
     })
     .join("") || "Пока нет ответов"
 }</section>`;
}
function render() {
  const page = location.hash.slice(1) || "home";
  const busy = ["queued", "running"].includes(state.job?.status);
  document
    .querySelectorAll("nav a")
    .forEach((x) => x.classList.toggle("active", x.hash === "#" + page));
  const pages = { review, study, progress };
  view.innerHTML = (
    state.document && Object.hasOwn(pages, page) ? pages[page] : home
  )(state, state.progress, busy);
  clearTimeout(timer);
  if (busy) timer = setTimeout(() => refresh(), 2000);
}
view.onsubmit = (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  if (state.document) {
    if (!confirm("Стереть прежнюю колоду, историю и незавершённую сессию?"))
      return;
    form.set("replace", state.document);
    form.set("abandon", "true");
  }
  refresh(() => api("materials", form));
};
view.onchange = (e) => {
  if (e.target.id === "filter") {
    filter = e.target.value;
    render();
  }
  if (e.target.id === "grade")
    view.querySelector("[data-action=next]").disabled = !e.target.value;
};
view.onclick = (e) => {
  const { id, action } = e.target.dataset;
  if (id || action === "toggle") {
    editing = id ? false : !editing;
    selected = id || selected;
    render();
    return;
  }
  if (!action) return;
  const c = state.session;
  const body = { action, document: state.document };
  if (
    action === "cloud" ||
    (action === "start" && !c && state.deck_status === "partial")
  ) {
    if (
      !confirm(
        action === "cloud"
          ? "Разрешить отправку фрагментов, вопросов и ответов облачному провайдеру?"
          : "Часть материала не обработана. Зафиксировать неполную колоду?",
      )
    )
      return;
    body.confirm = true;
  }
  if (action === "start" && c) body.action = "resume";
  if (["accept", "delete", "edit", "regenerate"].includes(action))
    body.card = selected;
  if (action === "edit") {
    body.question = document.querySelector("#q").value;
    body.confirm = true;
  }
  if (["edit", "answer"].includes(action))
    body.answer = document.querySelector("#answer").value;
  if (c) {
    body.card = c.id;
    body.attempt = c.attempt?.id;
  }
  if (action === "next") {
    body.grade = document.querySelector("#grade")?.value;
    body.feedback = document.querySelector("#feedback")?.value || undefined;
  }
  refresh(async () => {
    await api("action", body);
    editing = false;
    if (action === "start") location.hash = "study";
    if (action === "pause") location.hash = "home";
    if (action === "next" && c.pos + 1 === c.total) location.hash = "progress";
  });
};
window.onhashchange = () => {
  editing = false;
  if (!loading) refresh();
};
refresh();
