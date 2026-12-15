const $ = id => document.getElementById(id);
const state = { project: null, documents: [], conversation: null, ai: false };
const token = new URLSearchParams(location.hash.slice(1)).get('token');
if (token) {
  history.replaceState(null, '', location.pathname);
  sessionStorage.setItem('token', token);
}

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
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new Error(typeof detail === 'string' ? detail : 'Проверьте данные и повторите запрос.');
  }
  if (response.headers.get('Content-Type')?.startsWith('image/')) return response.blob();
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

function modeInfo() {
  const local = $('mode').value === 'local';
  $('privacy').textContent = local
    ? 'Поиск по словам на этом компьютере'
    : 'Вопрос, фрагменты и недавние сообщения получит OpenRouter';
  $('question').placeholder = local ? 'Найти цитату в материалах…' : 'Задать вопрос ИИ-тьютору…';
  if (state.documents.length) {
    $('guidance').textContent = local
      ? 'Введите вопрос, чтобы найти цитату в материалах.'
      : 'ИИ объяснит тему по вашим материалам и покажет источник.';
  }
  if ($('simplify')) $('simplify').hidden = local;
}

function showTab(quiz) {
  $('chat').hidden = quiz;
  $('quizzes').hidden = !quiz;
  $('chatTab').classList.toggle('active', !quiz);
  $('quizTab').classList.toggle('active', quiz);
}

function showMessages(messages = []) {
  const ready = state.documents.length > 0;
  $('welcome').hidden = messages.length > 0;
  $('messages').hidden = !messages.length;
  $('messages').replaceChildren();
  $('question').disabled = $('send').disabled = !ready;
  $('greeting').textContent = ready ? 'Что разберём сегодня?' : state.project ? 'Добавьте материал' : 'С чего начнём?';
  $('guidance').textContent = state.project ? 'Загрузите лекцию или конспект, чтобы задавать вопросы по тексту.'
    : 'Создайте проект для лекций, вопросов и тестов.';
  $('start').hidden = ready;
  $('start').replaceChildren(icon(state.project ? 'Upload' : 'Plus'), state.project ? 'Выбрать файл' : 'Создать проект');
  $('start').onclick = state.project ? chooseFile : newProject;
  for (const message of messages) {
    const article = element('article', undefined, message.role);
    if (message.role === 'assistant') {
      const label = message.status === 'excerpt' ? 'Цитата из материала'
        : message.status === 'ok' ? 'ИИ-тьютор' : 'Поиск по материалам';
      const author = element('b', label);
      author.prepend(icon(message.status === 'ok' ? 'AudioLines' : 'BookOpen'));
      article.append(author);
    }
    if (message.status === 'ok') {
      renderAnswer(article, message);
    } else {
      article.append(document.createTextNode(message.content));
      for (const source of message.sources) article.append(sourceButton(source));
    }
    $('messages').append(article);
  }
  $('questions').textContent = messages.filter(message => message.role === 'user').length;
  if (messages.at(-1)?.status === 'ok') {
    const simpler = element('button', 'Объясни проще');
    simpler.id = 'simplify';
    simpler.onclick = () => {
      $('question').value = 'Объясни проще';
      $('composer').requestSubmit();
    };
    $('messages').append(simpler);
  }
  modeInfo();
  $('messages').scrollTop = $('messages').scrollHeight;
}

function renderAnswer(article, message) {
  const sources = [];
  const refs = new Map();
  for (const source of message.sources) {
    let index = sources.findIndex(item => source.page_number &&
      item.document_id === source.document_id && item.page_number === source.page_number);
    if (index < 0) index = sources.push(source) - 1;
    refs.set(source.id, index + 1);
  }
  const text = message.content.replace(/[ \t]*(?:\[S\d+\])+/g, group => {
    if (sources.length === 1) return '';
    const numbers = [...group.matchAll(/\[(S\d+)\]/g)].map(match => refs.get(match[1]));
    return ' [' + [...new Set(numbers)].join(', ') + ']';
  });
  article.append(document.createTextNode(text.trim()));
  sources.forEach((source, i) => {
    const button = sourceButton(source);
    if (sources.length > 1) button.prepend('[' + (i + 1) + '] ');
    article.append(button);
  });
}

function sourceButton(source) {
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
      for (const chunk of chunks.filter(c => source.chunk_id ? c.id === source.chunk_id : c.document_id === source.document_id)) {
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
  $('suggestions').replaceChildren();
  if (!summary?.topics.length) $('topics').append(element('p', 'Здесь появятся результаты тестов по темам.'));
  for (const topic of summary?.topics || []) {
    const metric = element('div', undefined, 'metric');
    metric.append(element('span', topic.name), element('b', topic.last_percent == null ? '—' : topic.last_percent + '%'));
    $('topics').append(metric);
    if (state.ai && state.documents.length) {
      const suggestion = element('button', topic.name);
      suggestion.onclick = () => {
        $('topic').value = topic.name;
        $('topic').focus();
      };
      $('suggestions').append(suggestion);
    }
  }
  const next = summary?.recommendation;
  if (next) $('topics').append(element('p', (next.action === 'review' ? 'Повторите тему «' : 'Изучите тему «') + next.topic + '».'));
}

function drawThreads() {
  $('dialogs').replaceChildren(...state.threads.map(thread =>
    row('MessageSquare', thread.title, () => {
      hidePanels();
      run('Загружаем диалог…', () => openChat(thread));
    }, thread.id === state.conversation?.id)));
  if (!state.threads.length) $('dialogs').append(element('p', 'Пока нет диалогов'));
}

async function openChat(thread) {
  const messages = thread ? (await projectApi('/conversations/' + thread.id)).messages : [];
  state.conversation = thread;
  $('question').value = '';
  showTab(false);
  showMessages(messages);
  drawThreads();
}

async function loadProjects(selectedId) {
  const projects = await api('/projects');
  state.project = projects.find(p => p.id === selectedId) || projects.at(-1);
  const current = state.project;
  $('projectName').textContent = current?.name || 'Учебные проекты';
  $('projects').replaceChildren(...projects.map(project => {
    const active = project.id === current.id;
    return row(active ? 'FolderOpen' : 'Folder', project.name, () => {
      hidePanels();
      run('Открываем проект…', () => loadProjects(project.id));
    }, active);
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
  $('generate').hidden = $('analyze').hidden = true;
  $('quizHint').textContent = !current ? 'Сначала создайте проект.'
    : !state.ai ? 'Для создания теста нужен ключ OpenRouter в .env. Сохранённые тесты доступны ниже.'
    : 'Сначала загрузите материал.';
  if (!current) return;
  const [documents, threads, summary, quizzes] = await Promise.all([
    projectApi('/documents'), projectApi('/conversations'), projectApi('/progress'), projectApi('/quizzes')
  ]);
  state.documents = documents;
  state.threads = threads;
  if (state.ai && documents.length) {
    $('generate').hidden = $('analyze').hidden = false;
    $('quizHint').textContent = 'От 1 до 10 вопросов. Для подбора тем и создания теста фрагменты материалов получит OpenRouter.';
  }
  for (const doc of documents) {
    const pdf = doc.original_filename.toLowerCase().endsWith('.pdf');
    $('documents').append(row('FileText', doc.original_filename, () => openSource({
      source: doc.original_filename, document_id: doc.id, page_number: pdf ? 1 : null
    })));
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
  if (!content || !state.documents.length) return;
  const local = $('mode').value === 'local';
  run(local ? 'Ищем цитату…' : 'ИИ готовит ответ по материалам…', async () => {
    if (!state.conversation) {
      state.conversation = await projectApi('/conversations', { title: content.slice(0, 65) });
      state.threads.unshift(state.conversation);
      drawThreads();
    }
    const thread = state.conversation;
    await projectApi('/conversations/' + thread.id + '/messages', { content, local });
    await openChat(thread);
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

$('analyze').onclick = () => run('ИИ подбирает темы…', async () => {
  await projectApi('/topics/analyze', {});
  progress(await projectApi('/progress'));
});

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
$('newChat').onclick = () => { hidePanels(); openChat(null); $('question').focus(); };
$('mode').onchange = modeInfo;
$('chatTab').onclick = () => showTab(false);
$('quizTab').onclick = () => showTab(true);
$('close').onclick = () => $('modal').close();
$('account').onclick = () => {
  hidePanels();
  const content = modal('Мой аккаунт');
  content.append(element('p', state.ai ? 'Ключ OpenRouter настроен.' : 'OPENROUTER_API_KEY'));
  content.append(row('CircleUserRound', 'Войти с другим токеном', login));
};
$('veil').onclick = hidePanels;
for (const [button, panel] of [['shelf', 'library'], ['stats', 'progress']]) {
  $(button).onclick = () => { $(panel).classList.add('open'); $('veil').hidden = false; };
}
drawWeek();
if (!sessionStorage.getItem('token')) login();
else run('Открываем проекты…', async () => {
  state.ai = (await api('/capabilities')).ai;
  $('mode').options[1].disabled = !state.ai;
  $('mode').value = state.ai ? 'ai' : 'local';
  modeInfo();
  await loadProjects(Number(sessionStorage.getItem('project')));
});
