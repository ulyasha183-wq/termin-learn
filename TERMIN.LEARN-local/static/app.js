(() => {
  'use strict';

  const state = {
    settings: null,
    topics: [],
    terms: [],
    termsTopic: null,
    selectedTopic: null,
    pendingMode: null,
    session: null,
    currentQuestion: null,
    result: null,
    summary: null,
    busy: false,
    finishing: false,
    settingsDirty: false,
  };

  const MODE_LABELS = {
    ordered: 'По порядку',
    shuffled: 'Вперемешку',
    difficult: 'Трудные',
  };

  const $ = (id) => document.getElementById(id);

  let noticeTimer = null;
  let lastFocused = null;

  document.addEventListener('DOMContentLoaded', init);

  async function init() {
    bindEvents();
    try {
      await loadSettings();
    } catch (error) {
      showNotice(error.message, 'error');
    }
    await loadTopics();
  }

  function bindEvents() {
    $('settingsBtn').addEventListener('click', openSettings);
    $('helpBtn').addEventListener('click', openHelp);
    $('uploadBtn').addEventListener('click', openUpload);
    $('emptyUploadBtn').addEventListener('click', openUpload);
    $('noticeClose').addEventListener('click', hideNotice);

    $('uploadForm').addEventListener('submit', uploadTopic);
    $('docxFile').addEventListener('change', onFileChosen);

    $('settingsForm').addEventListener('submit', saveSettings);
    $('settingsTabBtn').addEventListener('click', () => showSettingsTab('settings'));
    $('helpTabBtn').addEventListener('click', () => showSettingsTab('help'));
    $('refreshLocalBtn').addEventListener('click', refreshLocalStatus);
    $('localModelSelect').addEventListener('change', () => {
      state.settingsDirty = true;
      previewLocalModel();
    });
    $('thresholdInput').addEventListener('input', () => {
      if (!$('settingsModal').hidden) state.settingsDirty = true;
    });
    $('clearKeyBtn').addEventListener('click', clearApiKey);

    $('submitAnswerBtn').addEventListener('click', submitAnswer);
    $('skipBtn').addEventListener('click', skipQuestion);
    $('retryBtn').addEventListener('click', submitAnswer);
    $('nextBtn').addEventListener('click', nextQuestion);
    $('stopBtn').addEventListener('click', stopSession);
    $('summaryHomeBtn').addEventListener('click', goHome);
    $('summaryRepeatBtn').addEventListener('click', repeatSession);

    $('termsBackBtn').addEventListener('click', goHome);
    $('termsSearch').addEventListener('input', renderTermRows);

    $('answerInput').addEventListener('keydown', (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        event.preventDefault();
        submitAnswer();
      }
    });

    $('topicsList').addEventListener('click', onTopicAction);

    document.querySelectorAll('[data-mode]').forEach((button) => {
      button.addEventListener('click', () => openCheckModeModal(button.dataset.mode));
    });
    document.querySelectorAll('[data-check-mode]').forEach((button) => {
      button.addEventListener('click', () => {
        startSession(state.pendingMode, button.dataset.checkMode, false);
      });
    });
    $('checkModeBackBtn').addEventListener('click', () => {
      closeModal('checkModeModal');
      openModal('modeModal', null);
    });

    document.querySelectorAll('[data-close]').forEach((element) => {
      element.addEventListener('click', () => closeModal(element.dataset.close));
    });

    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      const open = Array.from(document.querySelectorAll('.modal:not([hidden])')).pop();
      if (open) closeModal(open.id);
    });
  }

  // ---------- API ----------

  class ApiError extends Error {
    constructor(message, status = 0) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
    }
  }

  async function api(path, options = {}) {
    const requestOptions = { ...options, headers: { ...(options.headers || {}) } };
    if (requestOptions.body && !(requestOptions.body instanceof FormData) && typeof requestOptions.body !== 'string') {
      requestOptions.body = JSON.stringify(requestOptions.body);
      requestOptions.headers['Content-Type'] = 'application/json';
    }
    requestOptions.headers['Accept'] = 'application/json';

    let response;
    try {
      response = await fetch(path, requestOptions);
    } catch (error) {
      throw new ApiError('Не удалось соединиться с приложением. Проверьте, что оно запущено.', 0);
    }

    const text = await response.text();
    let data = {};
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (error) {
        data = {};
      }
    }
    if (!response.ok) {
      throw new ApiError(data.error || `Ошибка сервера (HTTP ${response.status}).`, response.status);
    }
    return data;
  }

  // ---------- Настройки и темы ----------

  async function loadSettings() {
    const data = await api('/api/settings');
    state.settings = data;
    applySettings();
    if (!$('settingsModal').hidden && !state.settingsDirty) renderSettings();
    return data;
  }

  function applySettings() {
    const settings = state.settings;
    if (!settings) return;
    const badge = $('variantBadge');
    badge.textContent = settings.variant_label;
    badge.hidden = false;
    $('thresholdInput').value = settings.threshold;
    $('homeSubtitle').textContent =
      `Порог для «Трудных»: ${settings.threshold}%. Загрузите .docx, .xlsx или .csv либо продолжите работу с темой.`;
  }

  async function loadTopics() {
    try {
      const data = await api('/api/topics');
      state.topics = data.topics;
      renderTopics();
    } catch (error) {
      showNotice(error.message, 'error');
    }
  }

  function renderTopics() {
    const list = $('topicsList');
    const empty = $('emptyState');
    if (!state.topics.length) {
      list.innerHTML = '';
      empty.hidden = false;
      return;
    }
    empty.hidden = true;
    list.innerHTML = state.topics.map(topicCardHtml).join('');
  }

  function topicCardHtml(topic) {
    const score = topic.last_score;
    const scoreText = score === null ? '—' : formatScore(score);
    const scoreLabel = score === null ? 'нет результата' : 'последний результат';
    const lastText = topic.has_progress && topic.last_session_at
      ? `Последний раз: ${formatDate(topic.last_session_at)}`
      : 'Ещё не проходилась';
    const safeName = escapeHtml(topic.name);
    return `
      <article class="topic-card" data-topic-id="${topic.id}">
        <div class="topic-main">
          <h2 class="topic-name">${safeName}</h2>
          <div class="topic-meta">
            <span>${termWord(topic.term_count)}</span>
            <span class="meta-dot" aria-hidden="true"></span>
            <span>${escapeHtml(lastText)}</span>
          </div>
        </div>
        <div class="topic-score">
          <span class="topic-score-value ${scoreClass(score)}">${scoreText}</span>
          <span class="topic-score-label">${scoreLabel}</span>
        </div>
        <div class="topic-actions">
          <button class="btn btn-secondary" type="button" data-action="start">Начать</button>
          <button class="btn btn-quiet" type="button" data-action="view">Просмотр терминов</button>
        </div>
        <button class="icon-btn topic-delete" type="button" data-action="delete"
                aria-label="Удалить тему ${safeName}" title="Удалить тему">×</button>
      </article>
    `;
  }

  function onTopicAction(event) {
    const button = event.target.closest('[data-action]');
    if (!button) return;
    const card = button.closest('.topic-card');
    if (!card) return;
    const topic = state.topics.find((item) => item.id === Number(card.dataset.topicId));
    if (!topic) return;

    if (button.dataset.action === 'start') {
      openModeModal(topic);
    } else if (button.dataset.action === 'view') {
      openTerms(topic);
    } else if (button.dataset.action === 'delete') {
      deleteTopic(topic);
    }
  }

  async function openTerms(topic) {
    state.termsTopic = topic;
    state.terms = [];
    $('termsTopicName').textContent = topic.name;
    $('termsSummary').textContent = termWord(topic.term_count);
    $('termsSearch').value = '';
    $('termsFound').textContent = '';
    $('termsTableBody').innerHTML = '<tr><td colspan="2" class="terms-empty">Загрузка терминов…</td></tr>';
    $('termsEmpty').hidden = true;
    showView('terms');
    window.scrollTo({ top: 0, behavior: 'auto' });
    try {
      const data = await api(`/api/topics/${topic.id}/terms`);
      state.terms = data.terms;
      $('termsTopicName').textContent = data.topic.name;
      $('termsSummary').textContent = termWord(data.terms.length);
      renderTermRows();
    } catch (error) {
      showNotice(error.message, 'error');
      goHome();
    }
  }

  function renderTermRows() {
    const query = $('termsSearch').value.trim().toLocaleLowerCase('ru-RU');
    const terms = query
      ? state.terms.filter((item) => (
          item.term.toLocaleLowerCase('ru-RU').includes(query)
          || item.definition.toLocaleLowerCase('ru-RU').includes(query)
        ))
      : state.terms;
    $('termsFound').textContent = query ? `Найдено: ${terms.length}` : '';
    $('termsEmpty').hidden = terms.length > 0;
    $('termsTableBody').innerHTML = terms.map((item) => `
      <tr>
        <td>${escapeHtml(item.term)}</td>
        <td>${escapeHtml(item.definition)}</td>
      </tr>
    `).join('');
  }

  async function deleteTopic(topic) {
    if (!window.confirm(`Удалить тему «${topic.name}»? Все её результаты будут удалены.`)) {
      return;
    }
    try {
      await api(`/api/topics/${topic.id}`, { method: 'DELETE' });
      await loadTopics();
      showNotice('Тема удалена.');
    } catch (error) {
      showNotice(error.message, 'error');
    }
  }

  // ---------- Загрузка DOCX / XLSX / CSV ----------

  function openUpload() {
    $('uploadForm').reset();
    $('fileName').textContent = 'Выберите файл .docx, .xlsx или .csv';
    $('fileMark').textContent = 'FILE';
    $('uploadSubmit').disabled = true;
    $('uploadSubmit').textContent = 'Загрузить';
    $('uploadError').hidden = true;
    openModal('uploadModal', 'topicName');
  }

  function onFileChosen() {
    const file = $('docxFile').files[0];
    const errorBox = $('uploadError');
    errorBox.hidden = true;
    if (!file) {
      $('fileName').textContent = 'Выберите файл .docx, .xlsx или .csv';
      $('fileMark').textContent = 'FILE';
      $('uploadSubmit').disabled = true;
      return;
    }
    const extension = file.name.includes('.')
      ? `.${file.name.split('.').pop().toLowerCase()}`
      : '';
    $('fileName').textContent = file.name;
    $('fileMark').textContent = extension ? extension.slice(1, 5).toUpperCase() : 'FILE';
    if (!['.docx', '.xlsx', '.csv'].includes(extension)) {
      showUploadError('Поддерживаются файлы .docx, .xlsx и .csv.');
      $('uploadSubmit').disabled = true;
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      showUploadError('Файл больше 25 МБ.');
      $('uploadSubmit').disabled = true;
      return;
    }
    $('uploadSubmit').disabled = false;
  }

  async function uploadTopic(event) {
    event.preventDefault();
    const file = $('docxFile').files[0];
    if (!file) {
      showUploadError('Выберите файл .docx, .xlsx или .csv.');
      return;
    }
    const formData = new FormData();
    formData.append('file', file);
    formData.append('name', $('topicName').value.trim());

    const submit = $('uploadSubmit');
    submit.disabled = true;
    submit.textContent = 'Загружаем…';
    $('uploadError').hidden = true;

    try {
      const data = await api('/api/topics', { method: 'POST', body: formData });
      closeModal('uploadModal');
      await loadTopics();
      showNotice(`Тема «${data.topic.name}» загружена: ${termWord(data.topic.term_count)}.`);
    } catch (error) {
      showUploadError(error.message);
    } finally {
      submit.textContent = 'Загрузить';
      submit.disabled = !$('docxFile').files[0];
    }
  }

  function showUploadError(message) {
    const box = $('uploadError');
    box.textContent = message;
    box.hidden = false;
  }

  // ---------- Выбор режима ----------

  function openModeModal(topic) {
    state.selectedTopic = topic;
    $('modeTopicName').textContent = `«${topic.name}» · ${termWord(topic.term_count)}`;
    $('modeError').hidden = true;

    const difficultButton = $('difficultModeBtn');
    difficultButton.hidden = !topic.has_progress;
    difficultButton.disabled = topic.difficult_count === 0;
    const threshold = state.settings ? state.settings.threshold : 70;
    if (!topic.has_progress) {
      $('difficultModeDesc').textContent = '';
    } else if (topic.difficult_count === 0) {
      $('difficultModeDesc').textContent =
        `Нет терминов ниже ${threshold}% и пропущенных терминов.`;
    } else {
      $('difficultModeDesc').textContent =
        `${termWord(topic.difficult_count)} с точностью ниже ${threshold}% или пропущенные. ` +
        'Термин с низкой точностью будет возвращаться до достижения порога.';
    }

    document.querySelectorAll('[data-mode]').forEach((button) => {
      button.disabled = button.id === 'difficultModeBtn'
        ? (!topic.has_progress || topic.difficult_count === 0)
        : false;
    });
    openModal('modeModal', null);
  }

  function openCheckModeModal(mode) {
    const topic = state.selectedTopic;
    if (!topic) return;
    state.pendingMode = mode;
    $('checkModeSummary').textContent =
      `«${topic.name}» · ${MODE_LABELS[mode]} · ${termWord(topic.term_count)}`;
    $('checkModeError').hidden = true;
    document.querySelectorAll('[data-check-mode]').forEach((button) => {
      button.disabled = false;
    });
    closeModal('modeModal');
    openModal('checkModeModal', null);
  }

  async function startSession(mode, checkMode, fromSummary) {
    const topic = state.selectedTopic;
    if (!topic || !mode || !checkMode) return;
    if (state.busy) return;
    state.busy = true;
    hideNotice();

    document.querySelectorAll('[data-mode]').forEach((button) => {
      button.disabled = true;
    });
    document.querySelectorAll('[data-check-mode]').forEach((button) => {
      button.disabled = true;
    });
    $('modeError').hidden = true;
    $('checkModeError').hidden = true;

    try {
      const data = await api(`/api/topics/${topic.id}/sessions`, {
        method: 'POST',
        body: { mode, check_mode: checkMode },
      });
      state.session = {
        ...data.session,
        mode,
        check_mode: checkMode,
        threshold: data.session.threshold ?? (state.settings ? state.settings.threshold : 70),
      };
      state.currentQuestion = data.question;
      state.result = null;
      state.summary = null;
      closeModal('checkModeModal');
      closeModal('modeModal');
      if (!data.question) {
        await finishSession();
        return;
      }
      renderQuestion();
      showView('session');
    } catch (error) {
      if (fromSummary) {
        showNotice(error.message, 'error');
      } else {
        const box = $('checkModeError');
        box.textContent = error.message;
        box.hidden = false;
        document.querySelectorAll('[data-check-mode]').forEach((button) => {
          button.disabled = false;
        });
      }
    } finally {
      state.busy = false;
      document.querySelectorAll('[data-mode]').forEach((button) => {
        if (button.id === 'difficultModeBtn') {
          button.disabled = !topic.has_progress || topic.difficult_count === 0;
        } else {
          button.disabled = false;
        }
      });
      document.querySelectorAll('[data-check-mode]').forEach((button) => {
        button.disabled = false;
      });
    }
  }

  // ---------- Сеанс ----------

  function renderQuestion() {
    const question = state.currentQuestion;
    const session = state.session;
    if (!question || !session) return;

    $('sessionTopicName').textContent = session.topic_name;
    const checkLabel = session.check_mode === 'batch' ? ' · проверка в конце' : '';
    $('sessionModeBadge').textContent =
      `${MODE_LABELS[session.mode] || session.mode}${checkLabel}`;
    $('repeatBadge').hidden = session.mode !== 'difficult';
    $('skipBadge').hidden = !question.skip_count;
    $('sessionProgress').textContent =
      `Отвечено: ${question.answered_count} · В очереди: ${question.remaining_count}`;

    $('questionTerm').textContent = question.term;
    $('answerInput').value = '';
    $('answerInput').disabled = false;
    $('answerArea').hidden = false;
    $('resultArea').hidden = true;
    $('answerError').hidden = true;
    $('checking').hidden = true;
    $('submitAnswerBtn').disabled = false;
    $('submitAnswerBtn').textContent = 'Отправить';
    $('skipBtn').disabled = false;
    $('stopBtn').disabled = false;
    $('highlightNote').hidden = true;
    $('nextBtn').textContent = 'Следующий термин';
    $('answerHint').textContent = session.check_mode === 'batch'
      ? 'Ответы проверятся после завершения сеанса. Ctrl+Enter — отправить.'
      : 'Оценивается смысл, а не дословная формулировка. Ctrl+Enter — отправить.';
    window.scrollTo({ top: 0, behavior: 'auto' });
    setTimeout(() => $('answerInput').focus(), 20);
  }

  async function submitAnswer() {
    if (state.busy || !state.currentQuestion || !state.session) return;
    const answer = $('answerInput').value.trim();
    if (!answer) {
      showNotice('Введите ответ перед отправкой.', 'error');
      $('answerInput').focus();
      return;
    }

    state.busy = true;
    hideNotice();
    $('answerInput').disabled = true;
    $('submitAnswerBtn').disabled = true;
    $('submitAnswerBtn').textContent = 'Проверяем…';
    $('skipBtn').disabled = true;
    $('stopBtn').disabled = true;
    $('checking').hidden = false;
    $('answerError').hidden = true;

    try {
      const data = await api(`/api/sessions/${state.session.id}/answer`, {
        method: 'POST',
        body: { item_id: state.currentQuestion.item_id, answer },
      });
      if (state.session.check_mode === 'batch') {
        state.result = null;
        await advanceAfterBatchAnswer(data);
      } else {
        state.result = data;
        renderResult(data);
      }
    } catch (error) {
      showAnswerError(error.message);
    } finally {
      state.busy = false;
      $('checking').hidden = true;
      $('answerInput').disabled = false;
      $('submitAnswerBtn').disabled = false;
      $('submitAnswerBtn').textContent = 'Отправить';
      $('skipBtn').disabled = state.finishing;
      $('stopBtn').disabled = state.finishing;
    }
  }

  async function advanceAfterBatchAnswer(data) {
    if (data.is_last) {
      await finishSession();
      return;
    }
    if (data.next_question) {
      state.currentQuestion = data.next_question;
      renderQuestion();
      return;
    }
    const next = await api(`/api/sessions/${state.session.id}/next`);
    if (next.done) {
      await finishSession();
      return;
    }
    state.currentQuestion = next.question;
    renderQuestion();
  }

  async function skipQuestion() {
    if (state.busy || !state.currentQuestion || !state.session) return;
    const itemId = state.currentQuestion.item_id;
    state.busy = true;
    $('answerInput').disabled = true;
    $('submitAnswerBtn').disabled = true;
    $('skipBtn').disabled = true;
    $('stopBtn').disabled = true;
    $('answerError').hidden = true;
    $('checking').hidden = false;
    $('checkingText').textContent = 'Сохраняем пропуск…';

    try {
      const data = await api(`/api/sessions/${state.session.id}/skip`, {
        method: 'POST',
        body: { item_id: itemId },
      });
      if (data.deferred) {
        showNotice('Термин пропущен и вернётся в конец очереди этого сеанса.');
      }
      if (data.is_last) {
        await finishSession();
      } else if (data.question) {
        state.currentQuestion = data.question;
        renderQuestion();
      } else {
        await finishSession();
      }
    } catch (error) {
      showNotice(error.message, 'error');
      $('answerInput').disabled = false;
      $('submitAnswerBtn').disabled = false;
      $('skipBtn').disabled = false;
      $('stopBtn').disabled = false;
    } finally {
      state.busy = false;
      $('checking').hidden = true;
      $('checkingText').textContent = 'Проверяем ответ — это может занять до минуты…';
      if (!$('sessionView').hidden) {
        $('answerInput').disabled = false;
        $('submitAnswerBtn').disabled = false;
        $('skipBtn').disabled = state.finishing;
        $('stopBtn').disabled = state.finishing;
      }
    }
  }

  function renderResult(data) {
    const result = data.result;
    const score = Number(result.score);
    const scoreElement = $('termScore');
    scoreElement.textContent = formatScore(score);
    scoreElement.className = `score-value ${scoreClass(score)}`;

    $('answerArea').hidden = true;
    $('resultArea').hidden = false;
    $('answerError').hidden = true;

    const reference = highlightText(result.reference, [
      { parts: result.covered_parts || [], cls: 'covered' },
      { parts: result.missed_parts || [], cls: 'missed' },
    ]);
    $('referenceText').innerHTML = reference.html;

    const userAnswer = highlightText(result.answer, [
      { parts: result.wrong_parts || [], cls: 'wrong' },
    ]);
    $('userAnswerText').innerHTML = userAnswer.html;

    const threshold = state.session ? state.session.threshold : 70;
    let note;
    if (data.requeued) {
      note = `Точность ниже порога ${threshold}%. Термин вернётся в очереди — закрепите ответ.`;
    } else if (score >= 80) {
      note = 'Смысл эталона передан хорошо.';
    } else if (score >= 50) {
      note = 'Смысл передан частично — посмотрите на пропущенные части.';
    } else {
      note = 'Смысл передан слабо. Сравните ответ с эталоном.';
    }
    if (data.cached) {
      note = 'Ответ совпал с предыдущим — использован сохранённый результат. ' + note;
    }
    $('resultNote').textContent = note;

    const unmatched = [];
    reference.unmatched.forEach((item) => {
      if (item.cls === 'missed') unmatched.push(`пропущено: «${item.fragment}»`);
    });
    userAnswer.unmatched.forEach((item) => unmatched.push(`лишнее в ответе: «${item.fragment}»`));
    const noteBox = $('highlightNote');
    if (unmatched.length) {
      noteBox.innerHTML = `<strong>Не удалось подсветить дословно:</strong> ${escapeHtml(unmatched.join('; '))}`;
      noteBox.hidden = false;
    } else {
      noteBox.hidden = true;
      noteBox.textContent = '';
    }

    $('sessionProgress').textContent = data.pending_count
      ? `Отвечено: ${data.answered_count} · В очереди: ${data.pending_count}`
      : `Отвечено: ${data.answered_count}`;
    $('nextBtn').textContent = data.is_last ? 'Показать результат' : 'Следующий термин';
    $('stopBtn').disabled = false;
    $('resultArea').scrollIntoView({ block: 'nearest', behavior: 'auto' });
    setTimeout(() => $('nextBtn').focus(), 20);
  }

  function showAnswerError(message) {
    $('answerErrorText').textContent = message;
    $('answerError').hidden = false;
    $('answerArea').hidden = false;
    $('resultArea').hidden = true;
  }

  async function nextQuestion() {
    if (state.busy || !state.session) return;
    if (state.result && state.result.is_last) {
      await finishSession();
      return;
    }

    state.busy = true;
    $('nextBtn').disabled = true;
    const label = $('nextBtn').textContent;
    $('nextBtn').textContent = 'Загружаем…';
    try {
      const data = await api(`/api/sessions/${state.session.id}/next`);
      if (data.done) {
        await finishSession();
        return;
      }
      state.currentQuestion = data.question;
      state.result = null;
      renderQuestion();
    } catch (error) {
      showNotice(error.message, 'error');
      $('nextBtn').textContent = label;
    } finally {
      state.busy = false;
      $('nextBtn').disabled = false;
    }
  }

  async function stopSession() {
    if (state.busy || state.finishing) return;
    if (!window.confirm('Завершить сеанс? Уже отвеченные термины войдут в итоговый процент.')) {
      return;
    }
    await finishSession();
  }

  async function finishSession() {
    if (!state.session || state.finishing) return;
    state.finishing = true;
    state.busy = true;
    hideNotice();
    $('stopBtn').disabled = true;
    $('nextBtn').disabled = true;
    try {
      const data = await api(`/api/sessions/${state.session.id}/finish`, { method: 'POST' });
      state.summary = data.summary;
      renderSummary(data.summary);
      renderBatchDetails(data.summary);
      showView('summary');
      await loadTopics();
      window.scrollTo({ top: 0, behavior: 'auto' });
    } catch (error) {
      showNotice(error.message, 'error');
      $('nextBtn').disabled = false;
      $('stopBtn').disabled = false;
    } finally {
      state.finishing = false;
      state.busy = false;
    }
  }

  function renderSummary(summary) {
    const score = summary.score;
    const topic = summary.topic_name;
    const skipped = summary.skipped_count || 0;
    $('summaryTopic').textContent = topic;
    const scoreElement = $('summaryScore');
    if (score === null) {
      scoreElement.textContent = '—';
      scoreElement.className = 'summary-score score-empty';
      $('summaryText').textContent = skipped
        ? 'Вы завершили сеанс без ответов: термины были пропущены. Они сохранены для режима «Трудные» и не вошли в процент.'
        : 'Вы завершили сеанс, не ответив ни на один термин. Процент темы не изменился.';
    } else {
      scoreElement.textContent = formatScore(score);
      scoreElement.className = `summary-score ${scoreClass(score)}`;
      if (score >= 80) {
        $('summaryText').textContent =
          'Отличный результат: смысл большинства терминов передан верно.';
      } else if (score >= 60) {
        $('summaryText').textContent =
          'Неплохой результат. Обратите внимание на термины, где смысл передан частично.';
      } else {
        $('summaryText').textContent =
          'Есть над чем поработать. Запустите тему снова или потренируйте трудные термины.';
      }
      if (summary.mode === 'difficult' && score < summary.threshold) {
        $('summaryText').textContent +=
          ' Часть терминов всё ещё ниже порога — режим «Трудные» поможет их закрепить.';
      }
      if (summary.check_mode === 'batch' && summary.details && summary.details.length) {
        $('summaryText').textContent +=
          ' Ниже — сравнение по каждому ответу с подсветкой смысловых частей.';
      }
    }
    if (skipped && score !== null) {
      $('summaryText').textContent +=
        ` Пропущено терминов: ${skipped} — они не входят в итоговый процент и остаются в «Трудных».`;
    }
    $('summaryAnswered').textContent = summary.answered_count;
    $('summaryAnsweredLabel').textContent = answerWord(summary.answered_count);
    $('summarySkipped').textContent = skipped;
    $('summaryThreshold').textContent = `${summary.threshold}%`;
  }

  function renderBatchDetails(summary) {
    const container = $('batchDetails');
    const details = summary.check_mode === 'batch' ? (summary.details || []) : [];
    if (!details.length) {
      container.hidden = true;
      $('batchTableBody').innerHTML = '';
      return;
    }

    const attempts = new Set();
    const duplicate = details.some((item) => {
      if (attempts.has(item.term_id)) return true;
      attempts.add(item.term_id);
      return false;
    });
    $('batchDuplicateNote').hidden = !duplicate;
    $('batchDetailsMeta').textContent = `Всего ответов: ${details.length}`;
    $('batchTableBody').innerHTML = details.map((item) => {
      const reference = highlightText(item.reference, [
        { parts: item.covered_parts || [], cls: 'covered' },
        { parts: item.missed_parts || [], cls: 'missed' },
      ]);
      const answer = highlightText(item.answer, [
        { parts: item.wrong_parts || [], cls: 'wrong' },
      ]);
      const attempt = item.attempt > 1
        ? `<span class="batch-attempt">попытка ${item.attempt}</span>`
        : '';
      const cached = item.cached
        ? '<span class="batch-cache">из кэша</span>'
        : '';
      return `
        <tr>
          <td class="batch-term">${escapeHtml(item.term)}${attempt}${cached}</td>
          <td><div class="batch-text">${answer.html}</div></td>
          <td><div class="batch-text">${reference.html}</div></td>
          <td><span class="batch-score ${scoreClass(item.score)}">${formatScore(item.score)}</span></td>
        </tr>
      `;
    }).join('');
    container.hidden = false;
  }

  async function repeatSession() {
    if (!state.session) return;
    await startSession(state.session.mode, state.session.check_mode, true);
  }

  function goHome() {
    state.session = null;
    state.currentQuestion = null;
    state.result = null;
    state.summary = null;
    state.terms = [];
    state.termsTopic = null;
    $('batchDetails').hidden = true;
    $('termsSearch').value = '';
    showView('home');
    loadTopics();
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  // ---------- Подсветка ----------

  function highlightText(text, groups) {
    const source = String(text ?? '');
    const lower = source.toLocaleLowerCase('ru-RU');
    const marks = new Array(source.length).fill('');
    const unmatched = [];

    groups.forEach((group) => {
      (group.parts || []).forEach((raw) => {
        const fragment = String(raw ?? '').trim();
        if (!fragment) return;
        const indices = findAll(lower, fragment.toLocaleLowerCase('ru-RU'));
        if (!indices.length) {
          unmatched.push({ cls: group.cls, fragment });
          return;
        }
        indices.forEach((start) => {
          const end = Math.min(source.length, start + fragment.length);
          for (let index = start; index < end; index += 1) {
            if (group.cls === 'missed' || group.cls === 'wrong') {
              marks[index] = group.cls;
            } else if (!marks[index]) {
              marks[index] = group.cls;
            }
          }
        });
      });
    });

    let html = '';
    let index = 0;
    while (index < source.length) {
      const cls = marks[index];
      let end = index + 1;
      while (end < source.length && marks[end] === cls) end += 1;
      const chunk = escapeHtml(source.slice(index, end));
      html += cls ? `<mark class="hl-${cls}">${chunk}</mark>` : chunk;
      index = end;
    }
    return { html, unmatched };
  }

  function findAll(haystack, needle) {
    const result = [];
    if (!needle) return result;
    let start = 0;
    while (start <= haystack.length - needle.length) {
      const found = haystack.indexOf(needle, start);
      if (found === -1) break;
      result.push(found);
      start = found + needle.length;
    }
    return result;
  }

  // ---------- Настройки ----------

  async function openSettings() {
    $('settingsMessage').hidden = true;
    $('settingsError').hidden = true;
    $('apiKeyInput').value = '';
    state.settingsDirty = false;
    showSettingsTab('settings');
    if (state.settings) renderSettings();
    openModal('settingsModal', 'thresholdInput');
    try {
      await loadSettings();
    } catch (error) {
      $('settingsError').textContent = error.message;
      $('settingsError').hidden = false;
    }
  }

  function openHelp() {
    const scroll = document.querySelector('#helpModal .help-scroll');
    if (scroll) scroll.scrollTop = 0;
    openModal('helpModal', null);
  }

  function showSettingsTab(tab) {
    const isHelp = tab === 'help';
    $('settingsPane').hidden = isHelp;
    $('settingsHelpPane').hidden = !isHelp;
    $('settingsTabBtn').classList.toggle('is-active', !isHelp);
    $('helpTabBtn').classList.toggle('is-active', isHelp);
    $('settingsTabBtn').setAttribute('aria-selected', String(!isHelp));
    $('helpTabBtn').setAttribute('aria-selected', String(isHelp));
  }

  function renderSettings() {
    const settings = state.settings;
    if (!settings) return;
    $('thresholdInput').value = settings.threshold;
    const llm = settings.llm;
    const isLocal = llm.kind === 'local';
    $('localSettings').hidden = !isLocal;
    $('cloudSettings').hidden = isLocal;

    if (isLocal) {
      fillModelSelect(llm);
      renderLocalStatus(llm);
    } else {
      const keyValue = llm.has_key
        ? `<span class="status-pill ok">сохранён</span> ${escapeHtml(llm.key_hint)}`
        : '<span class="status-pill warn">не указан</span>';
      $('cloudStatus').innerHTML = [
        statusRow('API Key', keyValue),
        statusRow('Модель', `<code>${escapeHtml(llm.model)}</code>`),
        statusRow('Endpoint', `<code>${escapeHtml(llm.base_url)}</code>`),
      ].join('');
      $('apiKeyInput').placeholder = llm.has_key
        ? 'Оставьте пустым, чтобы сохранить текущий ключ'
        : 'sk-…';
      $('clearKeyBtn').hidden = !llm.has_key;
    }
  }

  function fillModelSelect(llm) {
    const select = $('localModelSelect');
    const options = Array.isArray(llm.model_options) ? llm.model_options : [];
    select.innerHTML = options.map((item) => (
      `<option value="${escapeHtml(item.id)}">${escapeHtml(item.label)} (${escapeHtml(item.size)})</option>`
    )).join('');
    select.value = llm.model;
    updateModelDescription(llm.model, options);
  }

  function updateModelDescription(model, options) {
    const option = (options || []).find((item) => item.id === model);
    $('localModelDescription').textContent = option
      ? `${option.size}. ${option.description}`
      : '';
  }

  function renderLocalStatus(status) {
    $('localStatus').innerHTML = [
      statusRow('Ollama установлен', pill(status.installed, 'Да', 'Нет')),
      statusRow('Сервер Ollama', pill(status.running, 'Запущен', 'Не отвечает')),
      statusRow(`Модель ${escapeHtml(status.model)}`, pill(status.model_present, 'Загружена', 'Не загружена')),
      statusRow('Endpoint', `<code>${escapeHtml(status.endpoint)}</code>`),
    ].join('');
    $('localMessage').textContent = status.message;
    $('localMessage').className = `status-message ${status.ready ? '' : 'status-warning-text'}`;
    const missing = status.installed && status.running && !status.model_present;
    $('modelMissing').hidden = !missing;
    if (missing) {
      $('modelPullCommand').textContent = `ollama pull ${status.model}`;
    }
    if (Array.isArray(status.model_options)) {
      updateModelDescription(status.model, status.model_options);
    }
  }

  async function previewLocalModel() {
    const model = $('localModelSelect').value;
    const options = state.settings && state.settings.llm
      ? state.settings.llm.model_options
      : [];
    updateModelDescription(model, options);
    $('modelMissing').hidden = true;
    $('settingsError').hidden = true;
    $('settingsMessage').hidden = true;
    $('localMessage').textContent = 'Проверяю выбранную модель…';
    $('localMessage').className = 'status-message';
    try {
      const status = await api(`/api/llm/status?model=${encodeURIComponent(model)}`);
      renderLocalStatus(status);
    } catch (error) {
      showSettingsError(error.message);
    }
  }

  async function saveSettings(event) {
    event.preventDefault();
    const threshold = Number($('thresholdInput').value);
    if (!Number.isInteger(threshold) || threshold < 1 || threshold > 100) {
      showSettingsError('Порог должен быть целым числом от 1 до 100.');
      return;
    }
    const payload = { threshold };
    const isLocal = state.settings && state.settings.variant === 'local';
    const isCloud = state.settings && state.settings.variant === 'cloud';
    if (isLocal) {
      payload.local_model = $('localModelSelect').value;
    }
    if (isCloud) {
      const key = $('apiKeyInput').value.trim();
      if (key) payload.api_key = key;
    }

    const button = $('saveSettingsBtn');
    button.disabled = true;
    button.textContent = 'Сохраняем…';
    $('settingsError').hidden = true;
    $('settingsMessage').hidden = true;
    try {
      const data = await api('/api/settings', { method: 'POST', body: payload });
      state.settings = data;
      state.settingsDirty = false;
      applySettings();
      renderSettings();
      $('apiKeyInput').value = '';
      $('settingsMessage').textContent = 'Настройки сохранены.';
      $('settingsMessage').hidden = false;
      await loadTopics();
    } catch (error) {
      showSettingsError(error.message);
    } finally {
      button.disabled = false;
      button.textContent = 'Сохранить';
    }
  }

  async function refreshLocalStatus() {
    const button = $('refreshLocalBtn');
    button.disabled = true;
    button.textContent = 'Проверяем…';
    try {
      const model = $('localModelSelect').value;
      const status = await api(`/api/llm/status?model=${encodeURIComponent(model)}`);
      if (state.settings) state.settings.llm = status;
      renderLocalStatus(status);
      $('settingsMessage').textContent = status.ready
        ? 'Ollama готов к работе.'
        : 'Ollama пока не готов — смотрите подсказку ниже.';
      $('settingsMessage').hidden = false;
    } catch (error) {
      showSettingsError(error.message);
    } finally {
      button.disabled = false;
      button.textContent = 'Проверить снова';
    }
  }

  async function clearApiKey() {
    if (!window.confirm('Удалить сохранённый API Key DeepSeek?')) return;
    const threshold = Number($('thresholdInput').value) || 70;
    try {
      const data = await api('/api/settings', {
        method: 'POST',
        body: { threshold, clear_api_key: true },
      });
      state.settings = data;
      applySettings();
      renderSettings();
      $('apiKeyInput').value = '';
      $('settingsMessage').textContent = 'API Key удалён.';
      $('settingsMessage').hidden = false;
    } catch (error) {
      showSettingsError(error.message);
    }
  }

  function showSettingsError(message) {
    $('settingsMessage').hidden = true;
    const box = $('settingsError');
    box.textContent = message;
    box.hidden = false;
  }

  function statusRow(label, valueHtml) {
    return `<div class="status-row"><span class="status-label">${label}</span><span class="status-value">${valueHtml}</span></div>`;
  }

  function pill(ok, goodText, badText) {
    return ok
      ? `<span class="status-pill ok">${goodText}</span>`
      : `<span class="status-pill bad">${badText}</span>`;
  }

  // ---------- Модальные окна и утилиты ----------

  function openModal(id, focusId) {
    const modal = $(id);
    if (!modal) return;
    lastFocused = document.activeElement;
    modal.hidden = false;
    document.body.classList.add('modal-open');
    if (focusId) {
      setTimeout(() => {
        const element = $(focusId);
        if (element) element.focus();
      }, 20);
    } else {
      setTimeout(() => {
        const first = modal.querySelector('button:not([disabled]), input:not([disabled]), textarea:not([disabled])');
        if (first) first.focus();
      }, 20);
    }
  }

  function closeModal(id) {
    const modal = $(id);
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    if (!document.querySelector('.modal:not([hidden])')) {
      document.body.classList.remove('modal-open');
    }
    if (lastFocused && typeof lastFocused.focus === 'function') {
      lastFocused.focus();
      lastFocused = null;
    }
  }

  function showView(name) {
    $('homeView').hidden = name !== 'home';
    $('termsView').hidden = name !== 'terms';
    $('sessionView').hidden = name !== 'session';
    $('summaryView').hidden = name !== 'summary';
  }

  function showNotice(message, type = 'success') {
    const notice = $('notice');
    $('noticeText').textContent = message;
    notice.className = `notice${type === 'error' ? ' notice-error' : ''}`;
    notice.hidden = false;
    if (noticeTimer) window.clearTimeout(noticeTimer);
    if (type !== 'error') {
      noticeTimer = window.setTimeout(hideNotice, 5000);
    }
  }

  function hideNotice() {
    $('notice').hidden = true;
    if (noticeTimer) {
      window.clearTimeout(noticeTimer);
      noticeTimer = null;
    }
  }

  function formatScore(score) {
    const number = Number(score);
    if (!Number.isFinite(number)) return '—';
    return `${Math.round(number)}%`;
  }

  function scoreClass(score) {
    if (score === null || score === undefined) return 'score-empty';
    const number = Number(score);
    if (number >= 80) return 'score-good';
    if (number >= 50) return 'score-mid';
    return 'score-low';
  }

  function formatDate(value) {
    if (!value) return '';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '';
    try {
      return new Intl.DateTimeFormat('ru-RU', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(date);
    } catch (error) {
      return date.toLocaleString('ru-RU');
    }
  }

  function termWord(count) {
    const number = Number(count) || 0;
    const mod10 = number % 10;
    const mod100 = number % 100;
    let word = 'терминов';
    if (mod10 === 1 && mod100 !== 11) word = 'термин';
    else if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) word = 'термина';
    return `${number} ${word}`;
  }

  function answerWord(count) {
    const number = Number(count) || 0;
    const mod10 = number % 10;
    const mod100 = number % 100;
    if (mod10 === 1 && mod100 !== 11) return 'ответ';
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return 'ответа';
    return 'ответов';
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (character) => {
      const map = {
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      };
      return map[character];
    });
  }
})();
