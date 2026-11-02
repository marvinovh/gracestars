# Стартовый словарь «5 букв»

Загружается в базу один раз при первом запуске (`wordle_seed` в bot.py, флаг `settings.wordle_seeded`).
Дальше слова правятся в админке (настройки → «5 букв» → слова) — файлы больше не читаются.

- `allowed.txt` — допустимые попытки: все существительные из 5 букв из [Harrix/Russian-Nouns](https://github.com/Harrix/Russian-Nouns) (MIT), ё → е.
- `answers.txt` — загадываемые: те из них, что есть в частотном словаре [hermitdave/FrequencyWords](https://github.com/hermitdave/FrequencyWords) (MIT, ru 50k),
  без форм слов, прилагательных, имён, грубых и деликатных слов (отобрано вручную 02.11.2026).
