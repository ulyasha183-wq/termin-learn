# TERMIN.LEARN

Веб-приложение для изучения терминов по собственным файлам Word, Excel и CSV.
Ответы проверяются по смыслу, а не по дословному совпадению: приложение
показывает процент покрытия эталона и подсвечивает переданные, пропущенные и
лишние части.

В репозитории два самостоятельных варианта с одинаковым интерфейсом:

| Вариант | Проверка ответов | Что нужно |
|---|---|---|
| **[TERMIN.LEARN-local](TERMIN.LEARN-local/)** | Локальная LLM через **Ollama** (`qwen2.5:3b` или `qwen2.5:7b`) | Python, Ollama, ~2 ГБ на модель 3B |
| **[TERMIN.LEARN-cloud](TERMIN.LEARN-cloud/)** | Облачный **DeepSeek API** | Python, интернет, API Key DeepSeek |

Текущие версии: local **1.2.0**, cloud **1.1.0**. История изменений — в
[CHANGELOG.md](CHANGELOG.md).

Локальная версия работает офлайн после установки модели. Облачная не требует
Ollama и мощного компьютера, но отправляет тексты ответов в DeepSeek.

---

## Быстрый старт для пользователей

### 1. Скачайте репозиторий

На GitHub нажмите **Code → Download ZIP**, скачайте архив и распакуйте его в
обычную папку. Не запускайте приложение прямо из ZIP-архива.

Можно также клонировать репозиторий, если установлен Git:

```bat
git clone https://github.com/ВАШ_АККАУНТ/termin-learn.git
cd termin-learn
```

### 2. Выберите вариант

#### Локальная версия

1. Установите [Python 3.10+](https://www.python.org/downloads/windows/) с
   галочкой **«Add python.exe to PATH»**.
2. Установите [Ollama для Windows](https://ollama.com/download/windows).
3. Запустите **`start-local.bat`** в корне репозитория.
4. При первом запуске скрипт создаст окружение и проверит Ollama. Модель
   нужно загрузить один раз вручную — приложение не делает это без вашего
   участия:

   ```bat
   ollama pull qwen2.5:3b
   ```

   Либо выберите уже установленную `qwen2.5:7b` в настройках приложения.
5. Браузер откроется на `http://127.0.0.1:5000`.

Подробно: [README локальной версии](TERMIN.LEARN-local/README.md).

#### Облачная версия

1. Установите Python 3.10+.
2. Запустите **`start-cloud.bat`** в корне репозитория.
3. Откройте **«Настройки»**, вставьте API Key DeepSeek и сохраните.
4. Загрузите файл с терминами.

API Key хранится только в локальной базе на вашем компьютере и отправляется
только на `api.deepseek.com`. Никогда не публикуйте ключ и не коммитьте файл
`data/termin_learn.db`.

Подробно: [README облачной версии](TERMIN.LEARN-cloud/README.md).

---

## Возможности

- загрузка тем из `.docx`, `.xlsx` и `.csv`;
- режимы «По порядку», «Вперемешку» и «Трудные»;
- проверка каждого термина сразу или всех ответов в конце;
- пропуск термина с запоминанием пропущенных;
- подсветка смысловых частей эталона и ответа;
- отдельный просмотр терминов с поиском;
- справка внутри приложения;
- локальное хранение тем, результатов и настроек в SQLite;
- в локальной версии — выбор модели 3B/7B и кэш повторных ответов.

---

## Требования

| | Локальная | Облачная |
|---|---|---|
| ОС | Windows 10/11 64-bit | Windows 10/11 64-bit |
| Python | 3.10+ | 3.10+ |
| Интернет | только при установке и загрузке модели | при каждой проверке |
| Дополнительно | Ollama + модель Qwen2.5 | API Key DeepSeek |
| Диск | ~3–4 ГБ (с 3B) | ~0,5 ГБ |

Приложение запускается только на `127.0.0.1` и не открывает доступ из локальной
сети.

---

## Структура репозитория

```text
TERMIN.LEARN/
├── TERMIN.LEARN-local/       # версия с Ollama
│   ├── app.py                # Flask API и база
│   ├── llm.py                # Ollama, выбор модели
│   ├── llm_common.py         # компактный промпт и разбор
│   ├── parsers.py            # DOCX/XLSX/CSV
│   ├── templates/            # HTML и справка
│   ├── static/               # CSS и JavaScript
│   ├── start.bat
│   ├── setup_local.bat
│   └── README.md
├── TERMIN.LEARN-cloud/       # версия с DeepSeek
│   ├── app.py
│   ├── llm.py
│   ├── llm_common.py
│   ├── parsers.py
│   ├── templates/
│   ├── static/
│   ├── start.bat
│   └── README.md
├── tests/                    # автотесты Python
├── .github/                  # CI и шаблоны Issues/PR
├── start-local.bat           # удобный запуск из корня
├── start-cloud.bat
├── CONTRIBUTING.md
├── SECURITY.md
├── CHANGELOG.md
└── LICENSE
```

---

## Для разработчиков

Полная инструкция — в [CONTRIBUTING.md](CONTRIBUTING.md).

Коротко:

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r TERMIN.LEARN-local\requirements.txt
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Запуск вариантов для разработки:

```bat
cd TERMIN.LEARN-local
..\.venv\Scripts\python.exe app.py
```

```bat
cd TERMIN.LEARN-cloud
..\.venv\Scripts\python.exe app.py
```

Оба варианта используют порт `5000`, поэтому одновременно можно запускать
только один. Для локальной разработки LLM можно не запускать: тесты
подменяют вызовы модели.

### Что важно не коммитить

- `.venv/`;
- `data/` и файлы `*.db` — там ваши темы, результаты и API-ключи;
- `__pycache__/`;
- временные файлы pip и тестов.

Всё это уже перечислено в [.gitignore](.gitignore).

---

## Безопасность

- Не публикуйте DeepSeek API Key в Issues, Pull Request и скриншотах.
- В облачной версии ключ хранится в `data/termin_learn.db` в открытом виде.
  Защищайте этот файл.
- Локальная версия отправляет ответы только в Ollama на этом же компьютере.
- В CI включена проверка, что `.venv`, `data`, базы и строки, похожие на API-ключи,
  не попали в Git. Dependabot следит за обновлениями зависимостей.
- О проблеме безопасности сообщайте по инструкции из [SECURITY.md](SECURITY.md).

---

## Лицензия

Проект распространяется по лицензии **MIT**. См. [LICENSE](LICENSE).

Сторонние компоненты: Flask, python-docx, openpyxl, OpenAI Python SDK, Ollama,
Qwen2.5 и DeepSeek API — лицензии перечислены в README соответствующей версии.
