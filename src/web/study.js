const $ = id => document.getElementById(id);
const state = { project: null, documents: [], conversation: null, ai: false };
const token = new URLSearchParams(location.hash.slice(1)).get('token');
if (token) {
  history.replaceState(null, '', location.pathname);
  sessionStorage.setItem('token', token);
}

function updateThemeLabel() {
  const light = document.documentElement.dataset.theme === 'light';
  const label = light ? 'Включить тёмную тему' : 'Включить светлую тему';
  $('themeToggle').title = label;
  $('themeToggle').setAttribute('aria-label', label);
}

$('themeToggle').onclick = () => {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === 'light' ? 'dark' : 'light';
  updateThemeLabel();
  try {
    localStorage.setItem('aidubler.theme', root.dataset.theme);
  } catch { /* Keep the selected theme for this page. */ }
};
updateThemeLabel();

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const use = document.createElementNS(ns, 'use');
  use.setAttribute('href', '/assets/icons.svg#' + name);
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);
  return svg;
}

function row(name, label, action, selected = false) {
  const button = element('button', undefined, selected ? 'row selected' : 'row');
  button.title = label;
  button.append(icon(name), element('span', label));
  button.onclick = action;
  return button;
}

function showError(message) {
  $('error').textContent = message;
  $('error').hidden = false;
  clearTimeout(showError.timer);
  showError.timer = setTimeout(() => $('error').hidden = true, 7500);
}

async function run(label, action) {
  if (!$('busy').hidden) return;
  $('busy').textContent = label;
  $('busy').hidden = false;
  $('error').hidden = true;
  for (const panel of document.querySelectorAll('main,aside')) panel.inert = true;
  try {
    await action();
  } catch (error) {
    showError(error.message);
  } finally {
    $('busy').hidden = true;
    if (state.status && sessionStorage.getItem('token')) refreshModel().catch(() => {});
    for (const panel of document.querySelectorAll('main,aside')) panel.inert = false;
  }
}

async function api(path, body, method = body === undefined ? 'GET' : 'POST') {
  const headers = { Authorization: 'Bearer ' + sessionStorage.getItem('token') };
  if (body !== undefined && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, { method, headers, body });
  } catch {
    throw new Error('Нет связи с приложением. Проверьте запуск сервера и повторите запрос.');
  }
  if (response.status === 401) {
    sessionStorage.removeItem('token');
    login();
    throw new Error('Проверьте токен доступа.');
  }
  if (response.status === 404 && path.startsWith('/voice/')) {
    throw new Error('Сервер запущен без голосовых функций. Закройте старый сервер и запустите start-demo.cmd заново.');
  }
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    const error = new Error(typeof detail === 'string' ? detail : 'Проверьте данные и повторите запрос.');
    error.status = response.status;
    throw error;
  }
  if (response.status === 204) return;
  if (/^(image|audio)\//.test(response.headers.get('Content-Type'))) return response.blob();
  return response.json();
}

function projectApi(path, body) {
  return api('/projects/' + state.project.id + path, body);
}

function modal(title, preview = false) {
  $('caption').textContent = title;
  $('modal').classList.toggle('preview', preview);
  $('content').replaceChildren();
  $('modal').showModal();
  $('modal').scrollTop = 0;
  return $('content');
}

function promptForm(title, placeholder, actionText, submit, secret = false) {
  const content = modal(title);
  const form = element('form');
  const input = element('input');
  input.required = true;
  input.placeholder = placeholder;
  input.setAttribute('aria-label', placeholder);
  input.maxLength = 160;
  if (secret) input.type = 'password';
  form.append(input, element('button', actionText, 'primary'));
  form.onsubmit = event => {
    event.preventDefault();
    if (!input.value.trim()) return;
    $('modal').close();
    submit(input.value.trim());
  };
  content.append(form);
  input.focus();
  return content;
}

function login() {
  const content = promptForm('Вход в AIdubLer', 'Токен аккаунта', 'Войти', value => {
    sessionStorage.clear();
    sessionStorage.setItem('token', value);
    location.reload();
  }, true);
  content.append(element('p', 'Для демо запустите app.py. Для другого аккаунта используйте токен из команды accounts create.'));
}

function newProject() {
  hidePanels();
  promptForm('Новый проект', 'Название проекта', 'Создать', name => run('Создаём проект…', async () => {
    const result = await api('/projects', { name });
    await loadProjects(result.id);
  }));
}

function updateQuizAvailability() {
  $('generate').hidden = !state.project || !state.ai;
  $('quizHint').textContent = !state.project ? 'Сначала создайте проект.'
    : !state.ai ? 'ИИ недоступен. Нажмите на колокольчик для настройки. Сохранённые тесты доступны ниже.'
    : 'От 1 до 10 вопросов. ' + (state.status.local ? 'Генерация в Ollama.' : 'Тему и фрагменты получит OpenRouter.');
}

function modeInfo() {
  $('privacy').textContent = $('mode').value === 'local'
    ? 'Поиск по словам на этом компьютере'
    : state.status?.temporary ? 'Временно Ollama. После паузы запросы снова получит OpenRouter.'
    : state.status?.local ? 'Локальная модель Ollama'
    : 'Вопрос, фрагменты и недавние сообщения получит OpenRouter';
}

async function refreshModel() {
  const status = await api('/capabilities');
  if (state.status && !state.ai && status.ai && !state.explicitQuotes) $('mode').value = 'ai';
  state.status = status;
  state.ai = status.ai;
  const button = $('modelStatus');
  button.hidden = false;
  button.classList.toggle('local', !!status.local);
  button.classList.toggle('offline', !status.ai);
  button.title = status.detail || 'Статус ИИ';
  $('modelName').textContent = status.model || 'ИИ';
  $('mode').options[1].disabled = !status.ai;
  if (!status.ai) $('mode').value = 'local';
  modeInfo();
  updateQuizAvailability();
  clearTimeout(refreshModel.timer);
  if (status.local) refreshModel.timer = setTimeout(() => refreshModel().catch(() => {}), 15000);
}

$('modelStatus').onclick = () => {
  const content = modal(state.status.model || 'Статус ИИ');
  content.append(element('p', state.status.detail, 'modelDetail'));
  const check = element('button', 'Обновить статус', 'primary');
  check.onclick = async () => {
    check.disabled = true;
    try {
      await refreshModel();
      if (content.contains(check)) $('modelStatus').click();
    } catch (error) {
      check.textContent = error.message;
      check.disabled = false;
    }
  };
  content.append(check);
};

function openPanel(open) {
  $('chatPanel').hidden = !open;
  $('voiceStage').inert = open;
  $('chatTab').setAttribute('aria-expanded', String(open));
  $('chatTab').classList.toggle('active', open);
  (open ? $('chatPanel') : $('voiceStage')).append($('voiceTools'));
  if (open) {
    if (recording || $('question').readOnly) cancelVoice();
    $('messages').scrollTop = $('messages').scrollHeight;
    $('question').focus();
  }
}

function showTab(quiz) {
  if (quiz) cancelVoice();
  $('chat').hidden = quiz;
  $('quizzes').hidden = !quiz;
  $('chatTab').hidden = quiz;
  $('tutorTab').classList.toggle('active', !quiz);
  $('tutorTab').setAttribute('aria-pressed', String(!quiz));
  $('quizTab').classList.toggle('active', quiz);
  $('quizTab').setAttribute('aria-pressed', String(quiz));
  openPanel(!quiz && !$('chatPanel').hidden);
}

function cleanAnswer(text) {
  return text.replace(/\s*\[S\d+\]/gi, '').replace(/ +([,.!?])/g, '$1').trim();
}

function showMessages(messages = [], keepQuestion = false) {
  const ready = state.documents.length > 0;
  if (!keepQuestion) displayQuestion('');
  $('mic').hidden = !ready || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder;
  $('messages').replaceChildren();
  $('mic').disabled = !ready;
  $('question').disabled = $('send').disabled = !ready;
  $('greeting').textContent = ready ? 'Что разберём сегодня?' : state.project ? 'Добавьте материал' : 'С чего начнём?';
  $('guidance').textContent = ready
    ? ($('mic').hidden ? 'Микрофон недоступен. Откройте чат, чтобы написать вопрос.'
      : 'Нажмите микрофон, задайте вопрос и нажмите ещё раз для отправки.')
    : state.project ? 'Загрузите лекцию или конспект, чтобы задавать вопросы по тексту.'
    : 'Создайте проект для лекций, вопросов и тестов.';
  $('start').hidden = ready;
  $('start').replaceChildren(icon(state.project ? 'Upload' : 'Plus'), state.project ? 'Выбрать файл' : 'Создать проект');
  $('start').onclick = state.project ? chooseFile : newProject;
  if (!messages.length) $('messages').append(element('p', ready ? 'Чем могу помочь?' : 'Сначала добавьте материал.'));
  for (const message of messages) {
    const article = element('article', undefined, message.role);
    if (message.role === 'assistant') {
      const tutor = ['ok', 'conversation'].includes(message.status);
      const label = message.status === 'excerpt' ? 'Цитата из материала'
        : tutor ? 'ИИ-тьютор' : 'Поиск по материалам';
      const author = element('b', label);
      author.prepend(icon(tutor ? 'AudioLines' : 'BookOpen'));
      article.append(author);
    }
    article.append(document.createTextNode(message.role === 'assistant' ? cleanAnswer(message.content) : message.content));
    if (message.status !== 'conversation') {
      for (const source of message.sources) article.append(sourceButton(source));
    }
    $('messages').append(article);
  }
  $('questions').textContent = messages.filter(message => message.role === 'user').length;
  $('messages').scrollTop = $('messages').scrollHeight;
}

function sourceButton(source) {
  if (!state.documents.some(doc => doc.id === source.document_id)) {
    return element('small', 'Источник удалён · ' + source.source, 'source');
  }
  const position = source.page_number ? 'стр. ' + source.page_number
    : source.location.replace('slide:', 'слайд ').replace('document', 'текст');
  const button = element('button', undefined, 'source');
  button.type = 'button';
  button.append(icon('FileText'), source.source + ', ' + position, icon('ArrowUpRight'));
  button.onclick = () => openSource(source);
  return button;
}

function openSource(source) {
  hidePanels();
  run('Открываем источник…', async () => {
    if (source.page_number) {
      const picture = await projectApi('/documents/' + source.document_id + '/pages/' + source.page_number);
      const img = element('img');
      img.alt = 'Страница ' + source.page_number;
      img.src = URL.createObjectURL(picture);
      $('modal').addEventListener('close', () => URL.revokeObjectURL(img.src), { once: true });
      modal(source.source + ', стр. ' + source.page_number, true).append(img);
    } else {
      const chunks = await projectApi('/chunks');
      const content = modal(source.source, true);
      for (const chunk of chunks.filter(c => c.document_id === source.document_id && (!source.chunk_id || c.id === source.chunk_id))) {
        if (chunk.location.startsWith('slide:')) content.append(element('b', chunk.location.replace('slide:', 'Слайд ')));
        content.append(element('p', chunk.text));
      }
    }
  });
}

function progress(summary) {
  $('done').textContent = summary?.completed_quizzes || 0;
  $('files').textContent = state.documents.length;
  $('percent').textContent = summary?.percent == null ? '—' : summary.percent + '%';
  $('ring').style.setProperty('--progress', (summary?.percent || 0) + '%');
  $('topics').replaceChildren();
  if (!summary?.topics.length) $('topics').append(element('p', 'Здесь появятся результаты тестов по темам.'));
  for (const topic of summary?.topics || []) {
    const metric = element('div', undefined, 'metric');
    metric.append(element('span', topic.name), element('b', topic.last_percent == null ? '—' : topic.last_percent + '%'));
    $('topics').append(metric);
  }
  const next = summary?.recommendation;
  if (next) $('topics').append(element('p', (next.action === 'review' ? 'Повторите тему «' : 'Изучите тему «') + next.topic + '».'));
}

function drawThreads() {
  $('dialogs').replaceChildren(...state.threads.map(thread =>
    row('MessageSquare', thread.title, () => {
      hidePanels();
      run('Загружаем диалог…', async () => { await openChat(thread); openPanel(true); });
    }, thread.id === state.conversation?.id)));
  if (!state.threads.length) $('dialogs').append(element('p', 'Пока нет диалогов'));
}

async function openChat(thread, keepQuestion = false) {
  cancelVoice();
  const messages = thread ? (await projectApi('/conversations/' + thread.id)).messages : [];
  state.conversation = thread;
  $('question').value = '';
  showTab(false);
  showMessages(messages, keepQuestion);
  drawThreads();
}

function deletable(button, project, doc) {
  const box = element('div', undefined, 'deletable');
  const remove = element('button', undefined, 'remove');
  const name = doc ? doc.original_filename : project.name;
  remove.title = 'Удалить ' + name;
  remove.setAttribute('aria-label', remove.title);
  remove.append(icon('Trash'));
  remove.onclick = () => {
    const warning = doc ? 'Файл и его фрагменты будут удалены. Диалоги и тесты сохранятся.'
      : 'Будут удалены все материалы, диалоги, тесты и прогресс проекта.';
    if (!confirm('Удалить «' + name + '»? ' + warning + ' Отменить это действие нельзя.')) return;
    hidePanels();
    run('Удаляем…', async () => {
      await api('/projects/' + project.id + (doc ? '/documents/' + doc.id : ''), undefined, 'DELETE');
      await loadProjects(state.project?.id);
    });
  };
  box.append(button, remove);
  return box;
}

async function loadProjects(selectedId) {
  const projects = await api('/projects');
  state.project = projects.find(p => p.id === selectedId) || projects.at(-1);
  const current = state.project;
  $('projectName').textContent = current?.name || 'Учебные проекты';
  $('projects').replaceChildren(...projects.map(project => {
    const active = project.id === current.id;
    return deletable(row(active ? 'FolderOpen' : 'Folder', project.name, () => {
      hidePanels();
      run('Открываем проект…', () => loadProjects(project.id));
    }, active), project);
  }));
  sessionStorage.setItem('project', current?.id || '');
  $('newChat').disabled = !current;
  $('documents').replaceChildren();
  $('exercise').replaceChildren();
  $('quizList').replaceChildren();
  $('generate').reset();
  state.documents = [];
  state.threads = [];
  await openChat(null);
  progress();
  if (!current) $('projects').append(row('Plus', 'Новый проект', newProject));
  updateQuizAvailability();
  if (!current) return;
  const [documents, threads, summary, quizzes] = await Promise.all([
    projectApi('/documents'), projectApi('/conversations'), projectApi('/progress'), projectApi('/quizzes')
  ]);
  state.documents = documents;
  state.threads = threads;
  for (const doc of documents) {
    const pdf = doc.original_filename.toLowerCase().endsWith('.pdf');
    $('documents').append(deletable(row('FileText', doc.original_filename, () => openSource({
      source: doc.original_filename, document_id: doc.id, page_number: pdf ? 1 : null
    })), current, doc));
  }
  progress(summary);
  drawQuizzes(quizzes);
  await openChat(threads[0]);
}

function chooseFile() {
  hidePanels();
  if (!state.project) return newProject();
  $('file').click();
}

$('file').onchange = () => {
  const file = $('file').files[0];
  $('file').value = '';
  if (!file) return;
  if (file.size > 20 * 1024 * 1024) return showError('Максимальный размер файла — 20 МиБ.');
  run('Читаем материал…', async () => {
    const form = new FormData();
    form.append('file', file);
    await projectApi('/documents', form);
    await loadProjects(state.project.id);
  });
};

$('composer').onsubmit = event => {
  event.preventDefault();
  const content = $('question').value.trim();
  const byVoice = $('chatPanel').hidden;
  if (!content || !state.documents.length) return;
  run('Ищем ответ в материалах…', async () => {
    if (!state.conversation) {
      state.conversation = await projectApi('/conversations', { title: content.slice(0, 65) });
      state.threads.unshift(state.conversation);
      drawThreads();
    }
    const thread = state.conversation;
    const exchange = await projectApi('/conversations/' + thread.id + '/messages', { content, local: $('mode').value === 'local' });
    await openChat(thread, byVoice);
    const answer = cleanAnswer(exchange.assistant.content);
    if ($('readAloud').checked) speakAnswer(answer);
    else if (byVoice) openPanel(true);
  }).then(() => $('question').focus());
};
$('question').onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('composer').requestSubmit();
  }
};

function drawQuizzes(quizzes) {
  $('quizList').replaceChildren(...quizzes.map(quiz => row(
    quiz.submitted ? 'CircleCheck' : 'ListChecks', quiz.topic + (quiz.submitted ? ' · Результат' : ''),
    () => run('Открываем тест…', async () => {
      const path = '/quizzes/' + quiz.id;
      const test = await projectApi(path);
      renderQuiz(test, test.submitted ? await projectApi(path + '/attempt') : null);
    })
  )));
}

function renderQuiz(quiz, result) {
  const form = element('form');
  form.append(element('h3', quiz.topic + (result ? ' · ' + result.percent + '%' : '')));
  for (const item of quiz.questions) {
    const field = element('fieldset');
    field.append(element('legend', item.id + '. ' + item.text));
    const feedback = result?.feedback.find(f => f.question_id === item.id);
    if (item.multiple) field.append(element('small', 'Выберите несколько вариантов'));
    item.options.forEach((text, index) => {
      const label = element('label');
      const input = element('input');
      input.type = item.multiple ? 'checkbox' : 'radio';
      input.name = String(item.id);
      input.value = index;
      if (feedback) {
        input.checked = feedback.selected_options.includes(index);
        input.disabled = true;
        if (feedback.correct_options.includes(index)) label.className = 'correct';
        else if (input.checked) label.className = 'wrong';
      }
      label.append(input, text);
      field.append(label);
    });
    if (feedback) field.append(element('p', (feedback.is_correct ? 'Верно. ' : 'Ошибка. ') + feedback.explanation), sourceButton(feedback.source));
    form.append(field);
  }
  if (!result) form.append(element('button', 'Проверить ответы', 'primary'));
  form.onsubmit = event => {
    event.preventDefault();
    const data = new FormData(form);
    const answers = {};
    for (const question of quiz.questions) {
      answers[question.id] = data.getAll(String(question.id)).map(Number);
      if (!answers[question.id].length) return showError('Ответьте на все вопросы.');
    }
    run('Проверяем ответы…', async () => {
      const result = await projectApi('/quizzes/' + quiz.id + '/attempt', { answers });
      renderQuiz(quiz, result);
      progress(await projectApi('/progress'));
      drawQuizzes(await projectApi('/quizzes'));
    });
  };
  $('exercise').replaceChildren(form);
  $('exercise').scrollIntoView({ block: 'start' });
}

$('generate').onsubmit = event => {
  event.preventDefault();
  run('Составляем тест…', async () => {
    const quiz = await projectApi('/quizzes', { topic: $('topic').value.trim(), num_questions: Number($('amount').value) });
    drawQuizzes(await projectApi('/quizzes'));
    renderQuiz(quiz);
  });
};

function hidePanels() {
  $('veil').hidden = true;
  $('library').classList.remove('open');
  $('progress').classList.remove('open');
}

function drawWeek() {
  const now = new Date();
  $('today').textContent = now.toLocaleDateString('ru', { day: 'numeric', month: 'long', year: 'numeric' });
  const day = (now.getDay() + 6) % 7;
  ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].forEach((label, index) => {
    const date = new Date(now);
    date.setDate(now.getDate() - day + index);
    const item = element('span', label, index === day ? 'today' : '');
    item.append(element('b', date.getDate()));
    $('week').append(item);
  });
}

document.querySelectorAll('[data-icon]').forEach(node => node.replaceWith(icon(node.dataset.icon)));
$('new').onclick = newProject;
$('attach').onclick = $('upload').onclick = chooseFile;
$('newChat').onclick = () => { hidePanels(); openChat(null); openPanel(true); };
$('mode').onchange = () => {
  state.explicitQuotes = $('mode').value === 'local';
  modeInfo();
};
$('tutorTab').onclick = () => { showTab(false); openPanel(false); };
$('chatTab').onclick = () => { showTab(false); openPanel($('chatPanel').hidden); };
$('closeChat').onclick = () => { openPanel(false); $('chatTab').focus(); };
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('modal').open && !$('chatPanel').hidden) openPanel(false);
});
$('quizTab').onclick = () => showTab(true);
$('close').onclick = () => $('modal').close();
$('account').onclick = () => {
  hidePanels();
  const content = modal('Мой аккаунт');
  content.append(element('p', state.status?.model || 'Статус ИИ неизвестен'));
  content.append(row('CircleUserRound', 'Войти с другим токеном', login));
};
$('veil').onclick = hidePanels;
for (const [button, panel] of [['shelf', 'library'], ['stats', 'progress']]) {
  $(button).onclick = () => { $(panel).classList.add('open'); $('veil').hidden = false; };
}
document.addEventListener('DOMContentLoaded', () => {
  drawWeek();
  if (!sessionStorage.getItem('token')) login();
  else run('Открываем проекты…', async () => {
    await refreshModel();
    $('mode').value = state.ai ? 'ai' : 'local';
    modeInfo();
    await loadProjects(Number(sessionStorage.getItem('project')));
  });

});
