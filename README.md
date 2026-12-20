# AIdubLer

## Показ через браузер

На Windows запустите `start-demo.cmd`. Из установленного окружения можно также
выполнить `python app.py`. Демо открывается на 127.0.0.1:8010. Оставьте окно сервера
открытым до конца показа. Остановка — Ctrl+C. При следующем запуске данные
останутся в `work/demo/`, а браузер получит новый токен демо-аккаунта

Режим «Цитаты из файлов» ищет фразы по словам в тексте на компьютере.
Для ответа модель получает вопрос, найденные фрагменты и часть диалога.
При удалённом вычислении эмбеддингов провайдер также получает поисковые
запросы и фрагменты, для которых ещё нет сохранённых векторов.

### AI-Powered Adaptive Learning Platform

An AI-powered platform for studying your own materials with a personal AI tutor. Users upload documents, explore them through explanations and dialogue, complete practice activities, receive feedback, and track their progress.

> **Important:** This project is intended for a Russian-speaking audience. The AI assistant must analyze uploaded texts and communicate with users in Russian: the interface, explanations, questions, tests, feedback, and recommendations must be in Russian.

## What the Product Does

- Create learning projects and folders.
- Upload materials: documents, articles, notes, and presentations.
- Structure materials into topics and key concepts.
- Generate text-based explanations based on uploaded materials.
- Chat with an AI tutor: ask questions, request examples, and discuss difficult topics.
- Generate questions and interactive tests.
- Evaluate answers and provide feedback.
- Identify topics that require further practice.
- Visualize progress and recommend next learning activities.

## Core User Flow

The user creates a project, uploads materials, studies the structured content, talks with the AI tutor, completes tests, and receives recommendations for further topics.

## MVP

The first version includes:

- Text-based study of uploaded materials.
- An AI tutor in a chat format.
- Questions, tests, and automated feedback.
- Progress tracking by topic and project.
- Recommendations for review and further learning.

## Not Included in MVP

- Audio and video generation.
- Subtitles and subtitle synchronization.
- Real-time voice conversations with the AI.
- Fully automated long-term personalized learning paths.

## Limitations

- The AI may make mistakes or misinterpret materials; responses should be grounded in uploaded sources and allow verification.
- Processing large documents and generating responses may take time.
- Using external AI services creates API costs.

Учебные проекты, материалы, ИИ-тьютор, квизы и прогресс. Backend использует
FastAPI, SQLite и OpenRouter.

## Запуск backend

Из корня репозитория с Python 3.12+ и uv выполните:

```console
uv sync --locked --no-python-downloads
uv run --no-sync python -m src.backend.accounts create student
uv run --no-sync python -m uvicorn src.main:app --host 127.0.0.1 --port 8000
```

Для генерации ответов, тем и квизов через OpenRouter скопируйте `.env.example` в `.env`,
впишите `OPENROUTER_API_KEY` и запустите или перезапустите сервер. При необходимости
выберите чат-модель с поддержкой JSON через `AIDUBLER_CHAT_MODEL`. Настройки
`AI_TUTOR_MODELS` (первый элемент списка) и `QUIZ_MODEL` переопределяют её для
своих операций. При включённых эмбеддингах OpenRouter получает фрагменты
материалов и поисковые запросы. Проекты, загрузка, поиск по словам и
просмотр сохранённых данных доступны при пустом ключе. Поиск по словам также
можно включить с ключом, оставив `AIDUBLER_EMBEDDING_MODEL` пустым.

Без ключа приложение сразу использует Ollama на компьютере с сервером.
При ошибке OpenRouter весь сервер переходит на локальные модели на 5 минут.
Следующий запрос после паузы снова может отправить данные в OpenRouter.
Для полностью локальной работы оставьте ключ пустым. Нажмите на название
модели в шапке сайта, чтобы узнать причину переключения.

Установите и запустите [Ollama](https://ollama.com), затем выполните:

```console
ollama pull hf.co/bartowski/Ministral-8B-Instruct-2410-GGUF:Q4_K_M
ollama pull nomic-embed-text
```

Другое имя локальной модели с поддержкой JSON можно указать в
`AIDUBLER_OLLAMA_MODEL`. Если Ollama или модель чата отсутствует, генерация
в резервном режиме недоступна. При недоступности nomic-embed-text поиск
продолжает работать по словам.

### Голосовой режим и удаление материалов

Откройте сайт через localhost, 127.0.0.1 или HTTPS. Добавьте материал,
нажмите «Говорить» и разрешите доступ к микрофону. Повторное нажатие
отправляет вопрос, Esc отменяет запись. Через минуту запись отправится
автоматически. После остановки Whisper Small распознаёт всю запись за один
проход. Готовый вопрос появляется над микрофоном и отправляется тьютору.
При первом запуске он загружает модель. Записи в базе не сохраняются.

Тьютор озвучивает ответы локально через Silero v5.6. По умолчанию говорит
Евгений. Выберите Айдара и нажмите «Послушать», чтобы сравнить голоса.
При первом использовании нужны интернет и место для кэша моделей.
Голосовые записи и текст ответа не отправляются внешним сервисам озвучки.
Настройки OpenRouter для генерации ответов описаны выше.

Кнопка «Чат» открывает переписку и источники поверх голосового экрана.
Закройте её крестиком или клавишей Esc. Если тьютор не разобрал вопрос,
он попросит повторить его. В таком случае история останется без изменений.

В одном проекте нельзя повторно загрузить материал с тем же извлечённым
текстом. Имя файла, метаданные и различия в пробелах не учитываются.
Перед созданием теста каждое значимое слово темы должно встретиться
в материалах хотя бы столько раз, сколько запрошено вопросов. Русские
словоформы и часть производных слов объединяются по основе. Перекрытия
фрагментов и ранее загруженные полные копии не увеличивают счётчик.
Затем модель проверяет соответствие темы проекту и приводит цитату.

Корзина в боковой панели удаляет выбранный источник или проект после
подтверждения. Удаление источника сохраняет историю ответов и тесты,
включая уже приведённые цитаты. Удаление проекта очищает и эту историю.

Откройте [Swagger UI](http://127.0.0.1:8000/docs), нажмите **Authorize** и
вставьте токен, выведенный командой `accounts create`. Клиенты отправляют его
в заголовке `Authorization: Bearer <токен>`. Токен действует после перезапуска.
Команда `accounts rotate student` выпускает новый токен и отзывает прежний.
Для назначения владельца старому проекту с ID 1 используйте
`uv run --no-sync python -m src.backend.accounts claim student 1`.
До назначения владельца такой проект доступен через прежний локальный Python CRUD.

По умолчанию данные сохраняются в `data/aidubler.db` и `data/uploads/`.
Пути можно задать переменными окружения `AIDUBLER_DB` и `AIDUBLER_UPLOADS`.
Для CLI можно также передать путь к БД через `accounts --db <путь>`.

## Сценарий MVP через API

После создания проекта подставляйте возвращённый `id` в маршруты, начиная с
`/projects/{id}`.

| Действие | Запрос | Данные |
|---|---|---|
| Создать проект | `POST /projects` | `{"name":"Химия","goal":"Изучить вещества"}` |
| Загрузить материал | `POST /projects/{id}/documents` | Multipart-поле `file`, например `materials/Химия. Вещество.pdf` |
| Выделить темы | `POST /projects/{id}/topics/analyze` | Использует загруженные материалы. `PUT /projects/{id}/topics` задаёт темы и предварительные зависимости вручную |
| Проверить поиск | `GET /projects/{id}/search?q=вещества` | Фрагменты в порядке релевантности с именем файла и страницей PDF или слайдом PPTX |
| Начать диалог | `POST /projects/{id}/conversations` | `{"title":"Вещества"}` |
| Задать вопрос | `POST /projects/{id}/conversations/{conversation_id}/messages` | `{"content":"Что такое вещество?"}` |
| Получить квиз | `POST /projects/{id}/quizzes` | `{"topic":"Вещества","num_questions":3}` |
| Сдать квиз | `POST /projects/{id}/quizzes/{quiz_id}/attempt` | Например, `{"answers":{"1":[0],"2":[1,2],"3":[0]}}`. Ключи — ID вопросов, индексы вариантов начинаются с нуля |
| Посмотреть прогресс | `GET /projects/{id}/progress` | Общий результат, история, темы и рекомендация |

Тьютор показывает названия документов и страницы или слайды. При отсутствии
контекста либо недействительных ссылках он сообщает, что материала недостаточно.
Проверка ссылок подтверждает, что фрагмент входит в переданный модели контекст.
Квиз выдаёт правильные варианты и пояснения после сдачи. Повтор с теми же
вариантами возвращает сохранённый результат.

Освоение темы определяется по последней попытке. Результат ниже 80% требует
повторения сразу, от 80% — через семь дней. Из тем с освоенными предварительными
темами система сначала предлагает повторение, начиная с самого низкого
результата, затем предлагает ещё не пройденную тему.

Ответы `401` требуют токен, `404` означают, что запись недоступна по указанному
идентификатору. `400` и `422` сообщают об ошибках данных, `409` — о конфликте
с текущим состоянием. Некорректный ответ модели возвращает `502`, недоступность
провайдера или отсутствие ключа — `503`. Описание ошибки находится в `detail`.

## Как сохраняются фрагменты

API принимает PDF, DOCX и PPTX размером до 20 МиБ. Превышение даёт `413`,
формат без загрузчика — `415`. Пустые, повреждённые или защищённые паролем
документы возвращают `400`.

1. API проверяет существование проекта и расширение файла.
2. Файл записывается под уникальным именем в папку проекта.
3. `load_document` из `src/ai/fragmentation` извлекает текст по страницам PDF,
   слайдам PPTX или всему DOCX. Исходное имя возвращается в поле `source`.
4. `chunk_documents` разбивает текст на фрагменты, сохраняя `location`.
5. Документ и все его фрагменты записываются одной транзакцией SQLite.
   Если обработка или запись завершается ошибкой, файл удаляется.

Таблица `document_chunks` хранит `text`, `document_id`, `source`, `location`,
`page_number` и `chunk_index`. Страницы PDF нумеруются с 1; у DOCX и PPTX
`page_number` равен `null`, а `location` содержит `document` или `slide:N`.
`chunk_index` начинается с 0 внутри каждой страницы/слайда/документа.
Выборка `GET /projects/{project_id}/chunks` использует связь
`document_chunks.document_id → documents.project_id` и возвращает фрагменты
только указанного проекта. То же доступно из Python через
`src.backend.documents.list_project_chunks`.

PDF, для открытия которого PyMuPDF применяет восстановление, и PDF с паролем
отклоняются. Скан без извлекаемого текста требует OCR; OCR пока не реализован.

Результаты ручной проверки первоначальной загрузки документов приведены в
[docs/manual-document-check.md](docs/manual-document-check.md).

## Тесты

```console
uv run --no-sync python -m pytest -q
```

Сквозной тест использует демо-PDF, настоящую SQLite и тестовый AI-провайдер.
Ключ и сеть для тестов генерации не требуются.
