# GodSpamHelper - деплой на Render (бесплатно)

1. Залей папку на GitHub:
   - создай репо `godspamhelper` на github.com
   - `git init`, `git add .`, `git commit -m "init"`, `git push`

2. Render:
   - https://dashboard.render.com -> New Web Service -> Connect GitHub repo
   - Build: `pip install -r requirements.txt`
   - Start: `python bot.py`
   - Health check: `/health`
   - Добавь Env Vars если хочешь: `API_ID`, `API_HASH`, `BOT_TOKEN` (или оставь config.py)

3. Важно:
   - Залей `userbot.session` и `userbot_*.session` в репо (убери их из .gitignore) или авторизуйся заново через логи Render (введи телефон/код в боте)
   - Чтобы не засыпал: добавь https://uptimerobot.com пинг `https://ТВОЙ-СЕРВИС.onrender.com/health` каждые 5 мин

Локально: `pip install -r requirements.txt` -> `python bot.py`
