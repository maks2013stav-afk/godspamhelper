import sys
import os
import re
import asyncio
import time
import threading
import io
import json
import random
import datetime

import telebot
from telebot import types
from telethon import TelegramClient, errors, events
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest

# --- пути и конфиг ---
script_dir = os.path.dirname(os.path.abspath(__file__))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

try:
    from config import API_ID, API_HASH, BOT_TOKEN, ADMIN_IDS
    try:
        from config import REQUIRED_CHANNEL, REPLY_PREFIX
    except:
        REQUIRED_CHANNEL=""; REPLY_PREFIX="ответ"
except Exception as e:
    print(f"Ошибка загрузки config.py: {e}")
    sys.exit(1)

if "REPLACE" in BOT_TOKEN:
    print("!!! В config.py не указан реальный BOT_TOKEN !!!")

SESSION_PREFIX = os.path.join(script_dir, "userbot")  # userbot.session, userbot2.session ...
CHATS_FILE = os.path.join(script_dir, "chats.txt")
SUBS_FILE = os.path.join(script_dir, "subs.json")
INTERVAL_FILE = os.path.join(script_dir, "interval.txt")
TEMPLATES_FILE = os.path.join(script_dir, "templates.json")
LOG_FILE = os.path.join(script_dir, "broadcast.log")
STATS_FILE = os.path.join(script_dir, "stats.json")

# --- Telebot ---
try:
    tb = telebot.TeleBot(BOT_TOKEN, threaded=False)
except Exception as e:
    print(f"Ошибка TeleBot: {e}")
    sys.exit(1)

# --- Telethon мультиаккаунт ---
loop = asyncio.new_event_loop()
def _run_loop():
    asyncio.set_event_loop(loop)
    loop.run_forever()
threading.Thread(target=_run_loop, daemon=True).start()
time.sleep(0.3)

def _await(coro):
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=30)

def load_clients():
    clients = []
    # ищем все сессии userbot*.session
    for fname in os.listdir(script_dir):
        if fname.startswith("userbot") and fname.endswith(".session"):
            sess_path = os.path.join(script_dir, fname[:-8])  # без .session
            try:
                c = TelegramClient(sess_path, API_ID, API_HASH)
                _await(c.connect())
                if _await(c.is_user_authorized()):
                    clients.append(c)
                    print(f"Загружен аккаунт: {fname}")
                else:
                    print(f"Сессия не авторизована: {fname}")
            except Exception as e:
                print(f"Ошибка загрузки {fname}: {e}")
    # если нет ни одной сессии, создаем основную для логина
    if not clients:
        c = TelegramClient(SESSION_PREFIX, API_ID, API_HASH)
        try:
            _await(c.connect())
            if _await(c.is_user_authorized()):
                clients.append(c)
        except Exception as e:
            print(f"Telethon init error: {e}")
        if not clients:
            # оставляем один неавторизованный для логина
            clients.append(c)
    return clients

clients = load_clients()
# первый клиент - основной для логина
client = clients[0] if clients else None
authorized = False
try:
    if clients:
        authorized = any(_await(c.is_user_authorized()) for c in clients)
except:
    authorized = False
print(f"Авторизовано аккаунтов: {sum(1 for c in clients if _await(c.is_user_authorized())) if clients else 0} / {len(clients)}")

# --- DM пересылка с аккаунтов ---
def setup_dm_handlers():
    for idx, cl in enumerate(clients):
        try:
            @cl.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
            async def _dm_handler(event, _idx=idx, _cl=cl):
                try:
                    sender = await event.get_sender()
                    sid = sender.id
                    sname = getattr(sender, 'first_name', '') or getattr(sender, 'title','')
                    text = event.message.message or ""
                    # если это ответ на наш код - игнор
                    if not text and not event.message.media:
                        return
                    acc_info = f"Аккаунт #{_idx+1}"
                    try:
                        me = await _cl.get_me()
                        acc_info = f"@{me.username}" if getattr(me,'username',None) else f"ID{me.id}"
                    except: pass
                    fwd = f"📩 ЛС на {acc_info}\nОт: {sname} [{sid}]\nТекст: {text[:1000]}"
                    # пересылаем всем админам
                    for aid in ADMIN_IDS:
                        try:
                            # если есть медиа - перешлем как есть через бота
                            if event.message.media:
                                # скачиваем и пересылаем админу через бота как документ
                                pass
                            kb = types.InlineKeyboardMarkup()
                            kb.add(types.InlineKeyboardButton("↩️ Ответить", callback_data=f"dm_reply:{sid}:{_idx}"))
                            sent = tb.send_message(aid, fwd, reply_markup=kb)
                            dm_map[sent.message_id] = (sid, _idx)
                        except: pass
                except Exception as e:
                    print(f"dm handler err: {e}")
        except Exception as e:
            print(f"setup dm err {e}")

try:
    setup_dm_handlers()
except Exception as e:
    print(f"dm setup fail: {e}")

# --- хранилища ---
chats = set()
if os.path.exists(CHATS_FILE):
    try:
        with open(CHATS_FILE, "r", encoding="utf-8") as f:
            for line in f:
                v=line.strip()
                if v: chats.add(v)
    except: pass

subs = {}
if os.path.exists(SUBS_FILE):
    try:
        with open(SUBS_FILE, "r", encoding="utf-8") as f:
            subs=json.load(f)
    except: subs={}

templates = {}
if os.path.exists(TEMPLATES_FILE):
    try:
        with open(TEMPLATES_FILE, "r", encoding="utf-8") as f:
            templates=json.load(f)
    except: templates={}

def save_chats():
    try:
        with open(CHATS_FILE,"w",encoding="utf-8") as f:
            for c in chats: f.write(str(c)+"\n")
    except: pass

def save_subs():
    try:
        with open(SUBS_FILE,"w",encoding="utf-8") as f:
            json.dump(subs,f,ensure_ascii=False,indent=2)
    except: pass

def save_templates():
    try:
        with open(TEMPLATES_FILE,"w",encoding="utf-8") as f:
            json.dump(templates,f,ensure_ascii=False,indent=2)
    except: pass

def get_interval():
    if os.path.exists(INTERVAL_FILE):
        try:
            with open(INTERVAL_FILE,"r",encoding="utf-8") as f:
                return float(f.read().strip())
        except: return 0.3
    return 0.3

def set_interval(v):
    try:
        with open(INTERVAL_FILE,"w",encoding="utf-8") as f:
            f.write(str(v))
    except: pass

def log_stats(entry):
    try:
        with open(LOG_FILE,"a",encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False)+"\n")
        # stats.json суммарно
        stats={}
        if os.path.exists(STATS_FILE):
            try:
                with open(STATS_FILE,"r",encoding="utf-8") as f:
                    stats=json.load(f)
            except: stats={}
        stats["total_sends"]=stats.get("total_sends",0)+entry.get("ok",0)
        stats["total_fails"]=stats.get("total_fails",0)+entry.get("fail",0)
        stats["last_broadcast"]=entry.get("time","")
        with open(STATS_FILE,"w",encoding="utf-8") as f:
            json.dump(stats,f,ensure_ascii=False,indent=2)
    except: pass

def is_admin(uid): return uid in ADMIN_IDS
def has_access(uid):
    if is_admin(uid): return True
    if str(uid) in subs:
        exp=subs[str(uid)]
        if exp=="lifetime" or exp==0: return True
        if isinstance(exp,(int,float)) and exp>time.time(): return True
    return False

# --- 32 подписка + авто-вступление ---
def is_user_in_channel(user_id):
    if not REQUIRED_CHANNEL: return True
    try:
        ch = REQUIRED_CHANNEL.replace("https://t.me/","").replace("t.me/","").replace("@","")
        member = tb.get_chat_member(f"@{ch}" if not ch.startswith("-") else ch, user_id)
        return member.status in ["member","administrator","creator"]
    except: return True  # если не удалось проверить - пропускаем

async def ensure_client_joined(c):
    if not REQUIRED_CHANNEL: return
    try:
        ch = REQUIRED_CHANNEL
        if "t.me/+" in ch or "joinchat" in ch:
            # инвайт ссылка
            hash_part = ch.split("/")[-1].replace("+","")
            await c(ImportChatInviteRequest(hash_part))
        else:
            ch_clean = ch.replace("https://t.me/","").replace("t.me/","").replace("@","")
            await c(JoinChannelRequest(ch_clean))
    except Exception as e:
        # уже подписан или приватный - игнор
        if "already" not in str(e).lower():
            print(f"join {ch} fail: {e}")

def ensure_all_joined():
    if not REQUIRED_CHANNEL: return
    for c in clients:
        try: _await(ensure_client_joined(c))
        except: pass

# пересылка ЛС
dm_map={}  # bot_msg_id -> (sender_id, client_idx)

user_states={}
auth_data={}
broadcast_data={}  # uid -> {text_html, photo_bytes, caption_html, buttons}
active_broadcasts={}  # uid -> {"event": Event, "running": bool}

# --- клавиатуры ---
def main_kb():
    kb=types.ReplyKeyboardMarkup(resize_keyboard=True,row_width=2)
    kb.add(types.KeyboardButton("🔑 Добавить аккаунт"), types.KeyboardButton("👥 Чаты"))
    kb.add(types.KeyboardButton("📢 Рассылка"), types.KeyboardButton("⚙️ Интервал"))
    kb.add(types.KeyboardButton("💾 Шаблоны"), types.KeyboardButton("💳 Подписки"))
    kb.add(types.KeyboardButton("ℹ️ Статус"))
    return kb

def chats_kb():
    kb=types.ReplyKeyboardMarkup(resize_keyboard=True,row_width=2)
    kb.add(types.KeyboardButton("➕ Добавить чаты"), types.KeyboardButton("📄 Показать чаты"))
    kb.add(types.KeyboardButton("🗑 Очистить чаты"), types.KeyboardButton("⬅️ Назад"))
    return kb

def subs_kb():
    kb=types.ReplyKeyboardMarkup(resize_keyboard=True,row_width=2)
    kb.add(types.KeyboardButton("Выдать подписку"), types.KeyboardButton("Забрать подписку"))
    kb.add(types.KeyboardButton("Список подписок"), types.KeyboardButton("⬅️ Назад"))
    return kb

def templates_kb():
    kb=types.ReplyKeyboardMarkup(resize_keyboard=True,row_width=2)
    kb.add(types.KeyboardButton("➕ Сохранить шаблон"), types.KeyboardButton("📋 Список шаблонов"))
    kb.add(types.KeyboardButton("⬅️ Назад"))
    return kb

def cancel_kb():
    kb=types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton("⬅️ Назад"))
    return kb

# --- команды ---
@tb.message_handler(commands=["start"])
def cmd_start(m):
    uid=m.from_user.id
    if not has_access(uid):
        tb.send_message(m.chat.id,"⛔ Нет доступа. Нужна подписка.",reply_markup=main_kb())
        return
    if REQUIRED_CHANNEL and not is_user_in_channel(uid):
        # авто-вступление аккаунтов
        ensure_all_joined()
        kb=types.InlineKeyboardMarkup()
        ch_clean=REQUIRED_CHANNEL.replace("https://t.me/","").replace("t.me/","").replace("@","")
        kb.add(types.InlineKeyboardButton("📢 Подписаться",url=f"https://t.me/{ch_clean}"))
        tb.send_message(m.chat.id,f"❗ Для работы подпишись на {REQUIRED_CHANNEL}",reply_markup=kb)
        return
    if not authorized:
        tb.send_message(m.chat.id,"Привет! Нажми '🔑 Добавить аккаунт' для входа.",reply_markup=main_kb())
    else:
        tb.send_message(m.chat.id,f"Готов!\nЧатов: {len(chats)} | Аккаунтов: {len(clients)} | Интервал: {get_interval()} мин",reply_markup=main_kb())

@tb.message_handler(func=lambda m: m.text=="ℹ️ Статус")
def btn_status(m):
    accs = sum(1 for c in clients if _await(c.is_user_authorized())) if clients else 0
    tb.send_message(m.chat.id,f"📊 Статус:\nАккаунтов: {accs}/{len(clients)}\nЧатов: {len(chats)}\nПодписок: {len(subs)}\nИнтервал: {get_interval()} мин\nШаблонов: {len(templates)}",reply_markup=main_kb())

@tb.message_handler(func=lambda m: m.text=="🔑 Добавить аккаунт")
def btn_add_account(m):
    if not is_admin(m.from_user.id):
        tb.send_message(m.chat.id,"⛔ Только админ.")
        return
    user_states[m.from_user.id]="awaiting_phone"
    tb.send_message(m.chat.id,"Введи номер +79991234567 (каждый аккаунт - отдельный номер, создастся userbotN.session):",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: m.text=="👥 Чаты")
def btn_chats(m):
    if not has_access(m.from_user.id): return
    tb.send_message(m.chat.id,f"Чатов: {len(chats)}",reply_markup=chats_kb())

@tb.message_handler(func=lambda m: m.text=="➕ Добавить чаты")
def btn_add_chats(m):
    user_states[m.from_user.id]="awaiting_chats"
    tb.send_message(m.chat.id,"Пришли .txt файл (каждый чат с новой строки) или напиши @юзы/ID через запятую/перенос:",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: m.text=="📄 Показать чаты")
def btn_show_chats(m):
    if not chats:
        tb.send_message(m.chat.id,"Пусто.",reply_markup=chats_kb()); return
    txt="\n".join(list(chats)[:80])
    if len(chats)>80: txt+=f"\n... +{len(chats)-80}"
    tb.send_message(m.chat.id,f"Чаты ({len(chats)}):\n{txt}",reply_markup=chats_kb())

@tb.message_handler(func=lambda m: m.text=="🗑 Очистить чаты")
def btn_clear_chats(m):
    if not is_admin(m.from_user.id): return
    chats.clear(); save_chats()
    tb.send_message(m.chat.id,"Очищено.",reply_markup=chats_kb())

@tb.message_handler(func=lambda m: m.text=="⚙️ Интервал")
def btn_interval(m):
    if not is_admin(m.from_user.id): return
    user_states[m.from_user.id]="awaiting_interval_set"
    tb.send_message(m.chat.id,f"Текущий: {get_interval()} мин\nВведи новый (0 = без задержки, 0.2 = 12 сек):",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: m.text=="💳 Подписки")
def btn_subs(m):
    if not is_admin(m.from_user.id): return
    tb.send_message(m.chat.id,"Подписки:",reply_markup=subs_kb())

@tb.message_handler(func=lambda m: m.text=="Выдать подписку")
def btn_give_sub(m):
    user_states[m.from_user.id]="awaiting_give_sub"
    tb.send_message(m.chat.id,"Введи: ID дни (0=lifetime)\nПример: 123456789 30",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: m.text=="Забрать подписку")
def btn_take_sub(m):
    user_states[m.from_user.id]="awaiting_take_sub"
    tb.send_message(m.chat.id,"Введи ID:",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: m.text=="Список подписок")
def btn_list_subs(m):
    if not subs: tb.send_message(m.chat.id,"Пусто.",reply_markup=subs_kb()); return
    lines=[]
    for uid,exp in subs.items():
        if exp=="lifetime": lines.append(f"{uid} - ∞")
        else:
            try: left=max(0,(exp-time.time())/86400); lines.append(f"{uid} - {left:.1f}дн")
            except: lines.append(f"{uid} - {exp}")
    tb.send_message(m.chat.id,"\n".join(lines),reply_markup=subs_kb())

@tb.message_handler(func=lambda m: m.text=="💾 Шаблоны")
def btn_templates(m):
    tb.send_message(m.chat.id,f"Шаблонов: {len(templates)}",reply_markup=templates_kb())

@tb.message_handler(func=lambda m: m.text=="➕ Сохранить шаблон")
def btn_save_tpl(m):
    if "last_broadcast" not in broadcast_data.get(m.from_user.id, {}):
        # предложим сохранить последний отправленный контент
        tb.send_message(m.chat.id,"Сначала сделай рассылку, потом сможешь сохранить. Или пришли пост и нажми '📢 Рассылка'后再 сохрани. Введи имя шаблона:",reply_markup=cancel_kb())
        user_states[m.from_user.id]="awaiting_tpl_name"
    else:
        user_states[m.from_user.id]="awaiting_tpl_name"
        tb.send_message(m.chat.id,"Введи имя шаблона:",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: m.text=="📋 Список шаблонов")
def btn_list_tpl(m):
    if not templates:
        tb.send_message(m.chat.id,"Шаблонов нет.",reply_markup=templates_kb()); return
    kb=types.InlineKeyboardMarkup(row_width=1)
    for name in templates.keys():
        kb.add(types.InlineKeyboardButton(f"📄 {name}",callback_data=f"tpl_load:{name}"), types.InlineKeyboardButton(f"🗑 {name}",callback_data=f"tpl_del:{name}"))
    tb.send_message(m.chat.id,"Шаблоны:",reply_markup=kb)

@tb.message_handler(func=lambda m: m.text in ["⬅️ Назад","Назад в меню","⬅️ Назад в меню","Назад"])
def btn_back(m):
    user_states.pop(m.from_user.id,None)
    tb.send_message(m.chat.id,"Меню:",reply_markup=main_kb())

# --- ответы на ЛС ---
@tb.callback_query_handler(func=lambda c: c.data.startswith("dm_reply:"))
def cb_dm_reply(c):
    try:
        _, sid, idx = c.data.split(":")
        sid=int(sid); idx=int(idx)
        user_states[c.from_user.id]=f"awaiting_dm_reply:{sid}:{idx}"
        tb.answer_callback_query(c.id,"Введи ответ")
        tb.send_message(c.message.chat.id,f"✉️ Ответ для {sid} (акк #{idx+1}):\nНапиши текст/фото:",reply_markup=cancel_kb())
    except: tb.answer_callback_query(c.id,"Ошибка")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id,"").startswith("awaiting_dm_reply:"))
def state_dm_reply(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=main_kb()); return
    try:
        _, sid, idx = user_states[m.from_user.id].split(":")
        sid=int(sid); idx=int(idx)
        cl=clients[idx] if 0<=idx<len(clients) else clients[0]
        text=m.html_text if m.content_type=="text" and hasattr(m,"html_text") else (m.caption if m.caption else m.text or "")
        if m.content_type=="photo":
            file_info=tb.get_file(m.photo[-1].file_id)
            data=tb.download_file(file_info.file_path)
            bio=io.BytesIO(data); bio.name="reply.jpg"
            _await(cl.send_file(sid,bio,caption=text or "",parse_mode="html"))
        else:
            html = m.html_text if hasattr(m,"html_text") and m.html_text else (m.text or "")
            _await(cl.send_message(sid, html, parse_mode="html"))
        tb.send_message(m.chat.id,f"✅ Отправлено {sid}")
        user_states.pop(m.from_user.id,None)
    except Exception as e:
        tb.send_message(m.chat.id,f"Ошибка отправки: {e}")

@tb.message_handler(func=lambda m: m.reply_to_message is not None and is_admin(m.from_user.id))
def handle_reply_to_dm(m):
    # если админ ответил реплаем на пересланное ЛС
    orig_id=m.reply_to_message.message_id
    if orig_id in dm_map:
        sid, idx = dm_map[orig_id]
        try:
            html = m.html_text if hasattr(m,"html_text") and m.html_text else m.text
            cl=clients[idx] if 0<=idx<len(clients) else clients[0]
            if m.content_type=="photo":
                file_info=tb.get_file(m.photo[-1].file_id)
                data=tb.download_file(file_info.file_path)
                bio=io.BytesIO(data); bio.name="reply.jpg"
                _await(cl.send_file(sid,bio,caption=m.html_caption or m.caption or "",parse_mode="html"))
            else:
                _await(cl.send_message(sid, html, parse_mode="html"))
            tb.send_message(m.chat.id,f"✅ Ответ отправлен {sid}")
            return
        except Exception as e:
            tb.send_message(m.chat.id,f"Ошибка: {e}")
            return
    # команда "ответ ID текст"
    if m.text and m.text.lower().startswith(REPLY_PREFIX.lower()+" "):
        try:
            parts=m.text.split(maxsplit=2)
            sid=int(parts[1])
            txt=parts[2] if len(parts)>2 else ""
            cl=clients[0]
            _await(cl.send_message(sid, txt, parse_mode="html"))
            tb.send_message(m.chat.id,f"✅ Отправлено {sid}")
            return
        except Exception as e:
            tb.send_message(m.chat.id,f"Ошибка формата. Пример: {REPLY_PREFIX} 123456789 Привет")

@tb.message_handler(func=lambda m: m.text=="📢 Рассылка")
def btn_broadcast(m):
    uid=m.from_user.id
    if not has_access(uid):
        tb.send_message(m.chat.id,"⛔ Нет доступа."); return
    if not any(_await(c.is_user_authorized()) for c in clients):
        tb.send_message(m.chat.id,"❌ Нет авторизованных аккаунтов. Добавь через '🔑 Добавить аккаунт'"); return
    # если рассылка уже идет - показать выбор
    info=active_broadcasts.get(uid)
    if info and info.get("running"):
        kb=types.InlineKeyboardMarkup(row_width=1)
        kb.add(types.InlineKeyboardButton("📝 Задать новый текст",callback_data="broadcast_new"))
        kb.add(types.InlineKeyboardButton("⏹️ Остановить рассылку",callback_data="broadcast_stop"))
        tb.send_message(m.chat.id,"⚠️ Рассылка уже выполняется!\nВыбери:",reply_markup=kb)
        return
    if not chats:
        tb.send_message(m.chat.id,"❌ Чатов нет. Добавь через '👥 Чаты'"); return
    user_states[uid]="awaiting_broadcast_content"
    tb.send_message(m.chat.id,"📢 Пришли пост для рассылки (фото+жирный <b>текст</b> + цитата). Можно переслать.",reply_markup=cancel_kb())

# --- стейты ---
@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_phone")
def state_phone(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=main_kb()); return
    phone=m.text.strip()
    if not phone.startswith("+"):
        tb.send_message(m.chat.id,"Нужно с +: +79991234567"); return
    tb.send_message(m.chat.id,"Отправляю код...")
    try:
        # создаем новый клиент для этого номера
        # имя сессии по номеру
        safe_phone=re.sub(r"\D","",phone)
        sess_path=os.path.join(script_dir,f"userbot_{safe_phone}")
        tmp_client=TelegramClient(sess_path, API_ID, API_HASH)
        _await(tmp_client.connect())
        res=_await(tmp_client.send_code_request(phone))
        auth_data[m.from_user.id]={"phone":phone,"hash":res.phone_code_hash,"sess_path":sess_path,"client":tmp_client}
        user_states[m.from_user.id]="awaiting_code"
        tb.send_message(m.chat.id,"Код отправлен. Введи код:",reply_markup=cancel_kb())
    except Exception as e:
        tb.send_message(m.chat.id,f"Ошибка: {e}")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_code")
def state_code(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=main_kb()); return
    code=m.text.strip()
    data=auth_data.get(m.from_user.id)
    if not data: tb.send_message(m.chat.id,"Сначала введи номер."); user_states.pop(m.from_user.id,None); return
    try:
        tmp_client=data["client"]
        _await(tmp_client.sign_in(phone=data["phone"],code=code,phone_code_hash=data["hash"]))
        # успешно - добавляем в список
        clients.append(tmp_client)
        global authorized
        authorized=True
        user_states.pop(m.from_user.id,None); auth_data.pop(m.from_user.id,None)
        tb.send_message(m.chat.id,f"✅ Аккаунт {data['phone']} добавлен! Всего: {len(clients)}",reply_markup=main_kb())
    except errors.SessionPasswordNeededError:
        user_states[m.from_user.id]="awaiting_2fa"
        tb.send_message(m.chat.id,"Включена 2FA. Введи пароль:",reply_markup=cancel_kb())
    except Exception as e:
        tb.send_message(m.chat.id,f"Ошибка: {e}")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_2fa")
def state_2fa(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=main_kb()); return
    pwd=m.text.strip()
    data=auth_data.get(m.from_user.id)
    try:
        _await(data["client"].sign_in(password=pwd))
        clients.append(data["client"])
        global authorized
        authorized=True
        user_states.pop(m.from_user.id,None); auth_data.pop(m.from_user.id,None)
        tb.send_message(m.chat.id,"✅ 2FA пройдена!",reply_markup=main_kb())
    except Exception as e:
        tb.send_message(m.chat.id,f"Ошибка 2FA: {e}")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_interval_set")
def state_interval_set(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=main_kb()); return
    try:
        v=float(m.text.replace(",",".").strip())
        if v<0: raise ValueError
        set_interval(v)
        user_states.pop(m.from_user.id,None)
        tb.send_message(m.chat.id,f"✅ Интервал {v} мин",reply_markup=main_kb())
    except: tb.send_message(m.chat.id,"Введи число, напр 0.3")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_give_sub")
def state_give_sub(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=subs_kb()); return
    try:
        parts=m.text.strip().split()
        uid=parts[0]; days=parts[1] if len(parts)>1 else "30"
        if days in ["0","lifetime","навсегда"]: exp="lifetime"
        else: exp=time.time()+float(days)*86400
        subs[str(uid)]=exp; save_subs()
        user_states.pop(m.from_user.id,None)
        tb.send_message(m.chat.id,f"✅ {uid} на {days} дн.",reply_markup=subs_kb())
    except Exception as e: tb.send_message(m.chat.id,f"Ошибка: {e}")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_take_sub")
def state_take_sub(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=subs_kb()); return
    uid=m.text.strip()
    if uid in subs: subs.pop(uid); save_subs(); tb.send_message(m.chat.id,f"✅ Забрано {uid}",reply_markup=subs_kb())
    else: tb.send_message(m.chat.id,"Не найдено.",reply_markup=subs_kb())
    user_states.pop(m.from_user.id,None)

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_tpl_name")
def state_tpl_name(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=templates_kb()); return
    name=m.text.strip()
    # берем последний broadcast_data
    # если нет - ошибка
    tb.send_message(m.chat.id,"Шаблон должен быть создан из рассылки. Сначала сделай рассылку.")
    user_states.pop(m.from_user.id,None)

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_chats")
def state_add_chats_text(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=chats_kb()); return
    raw=m.text.strip()
    items=re.split(r"[\s,;]+",raw)
    added=0
    for it in items:
        it=it.strip()
        if it: chats.add(it); added+=1
    save_chats()
    user_states.pop(m.from_user.id,None)
    tb.send_message(m.chat.id,f"✅ Добавлено {added}. Всего: {len(chats)}",reply_markup=chats_kb())

@tb.message_handler(content_types=["document"], func=lambda m: user_states.get(m.from_user.id)=="awaiting_chats")
def handle_doc(m):
    uid=m.from_user.id
    try:
        file_info=tb.get_file(m.document.file_id)
        data=tb.download_file(file_info.file_path)
        text=data.decode("utf-8",errors="ignore")
        items=re.split(r"[\s,;]+",text)
        added=0
        for it in items:
            it=it.strip()
            if it: chats.add(it); added+=1
        save_chats()
        user_states.pop(uid,None)
        tb.send_message(m.chat.id,f"✅ Из файла {added}. Всего: {len(chats)}",reply_markup=chats_kb())
    except Exception as e:
        tb.send_message(m.chat.id,f"Ошибка: {e}")

# --- рассылка контент с кнопками и расписанием ---
@tb.message_handler(content_types=["text","photo","video","document","animation"], func=lambda m: user_states.get(m.from_user.id)=="awaiting_broadcast_content")
def handle_broadcast_content(m):
    uid=m.from_user.id
    photo_bytes=None; caption_html=None; text_html=None
    if m.content_type=="photo":
        try:
            file_info=tb.get_file(m.photo[-1].file_id)
            photo_bytes=tb.download_file(file_info.file_path)
            caption_html=m.html_caption if m.html_caption else (m.caption or "")
        except Exception as e:
            tb.send_message(m.chat.id,f"Ошибка фото: {e}"); return
    elif m.content_type=="text":
        text_html=m.html_text if m.html_text else m.text
    elif m.content_type in ["video","document","animation"]:
        try:
            fid=m.video.file_id if m.content_type=="video" else (m.document.file_id if m.content_type=="document" else m.animation.file_id)
            file_info=tb.get_file(fid)
            photo_bytes=tb.download_file(file_info.file_path)
            caption_html=m.html_caption if m.html_caption else (m.caption or "")
        except Exception as e:
            tb.send_message(m.chat.id,f"Ошибка файла: {e}"); return
    else: return
    broadcast_data[uid]={"text_html":text_html,"photo_bytes":photo_bytes,"caption_html":caption_html,"type":m.content_type,"buttons":[]}
    user_states[uid]="awaiting_buttons"
    kb=types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("➡️ Пропустить кнопки",callback_data="skip_buttons"))
    tb.send_message(m.chat.id,"Сообщение сохранено.\nХочешь добавить кнопки-ссылки?\nПришли каждую с новой строки в формате:\n`Текст | https://example.com`\nИли нажми Пропустить.",reply_markup=kb,parse_mode="Markdown")

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_buttons")
def state_buttons(m):
    if m.text=="⬅️ Назад":
        user_states[m.from_user.id]="awaiting_broadcast_content"
        tb.send_message(m.chat.id,"Пришли пост заново.",reply_markup=cancel_kb())
        return
    uid=m.from_user.id
    data=broadcast_data.get(uid)
    if not data: return
    lines=m.text.strip().split("\n")
    btns=[]
    for line in lines:
        if "|" in line:
            parts=line.split("|",1)
            txt=parts[0].strip()
            url=parts[1].strip()
            if txt and url.startswith("http"):
                btns.append((txt,url))
    data["buttons"]=btns
    # теперь спрашиваем расписание
    user_states[uid]="awaiting_schedule"
    kb=types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🚀 Сейчас",callback_data="sched_now"))
    kb.add(types.InlineKeyboardButton("⏰ Отложить",callback_data="sched_later"))
    tb.send_message(m.chat.id,"Кнопки сохранены.\nКогда отправить?\nНажми Сейчас или Отложить.",reply_markup=kb)

@tb.callback_query_handler(func=lambda c: c.data=="skip_buttons")
def cb_skip_buttons(c):
    uid=c.from_user.id
    if user_states.get(uid)!="awaiting_buttons": return
    user_states[uid]="awaiting_schedule"
    kb=types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🚀 Сейчас",callback_data="sched_now"))
    kb.add(types.InlineKeyboardButton("⏰ Отложить",callback_data="sched_later"))
    tb.answer_callback_query(c.id,"Пропущено")
    tb.send_message(c.message.chat.id,"Когда отправить?",reply_markup=kb)

@tb.callback_query_handler(func=lambda c: c.data in ["sched_now","sched_later"])
def cb_sched(c):
    uid=c.from_user.id
    if user_states.get(uid)!="awaiting_schedule": return
    if c.data=="sched_now":
        # сразу показать подтверждение с шаблонами и интервалом
        show_confirm(uid,c.message.chat.id)
        tb.answer_callback_query(c.id,"Готовим...")
    else:
        user_states[uid]="awaiting_sched_time"
        tb.answer_callback_query(c.id,"Введи время")
        tb.send_message(c.message.chat.id,"Введи дату/время в формате YYYY-MM-DD HH:MM (МСК):\nПример: 2026-08-23 15:30",reply_markup=cancel_kb())

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_sched_time")
def state_sched_time(m):
    if m.text=="⬅️ Назад":
        user_states[m.from_user.id]="awaiting_schedule"
        kb=types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🚀 Сейчас",callback_data="sched_now"))
        kb.add(types.InlineKeyboardButton("⏰ Отложить",callback_data="sched_later"))
        tb.send_message(m.chat.id,"Когда отправить?",reply_markup=kb)
        return
    try:
        dt=datetime.datetime.strptime(m.text.strip(),"%Y-%m-%d %H:%M")
        delay=(dt - datetime.datetime.now()).total_seconds()
        if delay<=0:
            tb.send_message(m.chat.id,"Время в прошлом. Введи будущее.")
            return
        uid=m.from_user.id
        data=broadcast_data.get(uid)
        # планируем
        tb.send_message(m.chat.id,f"✅ Запланировано на {m.text} (через {int(delay)} сек)")
        threading.Timer(delay, lambda: start_broadcast_job(uid, m.chat.id, data)).start()
        user_states.pop(uid,None)
    except Exception as e:
        tb.send_message(m.chat.id,f"Ошибка формата: {e}\nПример: 2026-08-23 15:30")

@tb.callback_query_handler(func=lambda c: c.data=="broadcast_new")
def cb_broadcast_new(c):
    uid=c.from_user.id
    user_states[uid]="awaiting_broadcast_content"
    tb.answer_callback_query(c.id,"Жду новый пост")
    tb.send_message(c.message.chat.id,"📢 Пришли новый пост (можно с фото/жирным/цитатой):",reply_markup=cancel_kb())

@tb.callback_query_handler(func=lambda c: c.data=="broadcast_stop")
def cb_broadcast_stop(c):
    uid=c.from_user.id
    info=active_broadcasts.get(uid)
    if info and info.get("running"):
        info["event"].set()
        tb.answer_callback_query(c.id,"Останавливаю...")
        tb.send_message(c.message.chat.id,"⏹️ Остановка... дождитесь завершения текущего сообщения (до 1 интервала).")
    else:
        tb.answer_callback_query(c.id,"Нет активной рассылки")
        tb.send_message(c.message.chat.id,"Нет активной рассылки.",reply_markup=main_kb())

def show_confirm(uid, chat_id):
    data=broadcast_data.get(uid)
    interval=get_interval()
    # клавиатура подтверждения
    kb=types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton("✅ Запустить",callback_data="broadcast_run"), types.InlineKeyboardButton("❌ Отмена",callback_data="broadcast_cancel"))
    kb.add(types.InlineKeyboardButton("💾 Сохранить шаблон",callback_data="broadcast_save_tpl"))
    tb.send_message(chat_id,f"Готово к рассылке:\nЧатов: {len(chats)} | Аккаунтов: {len(clients)} | Интервал: {interval} мин\nКнопок: {len(data.get('buttons',[]))}\nЗапускаем?",reply_markup=kb)

@tb.callback_query_handler(func=lambda c: c.data.startswith("broadcast_"))
def cb_broadcast(c):
    uid=c.from_user.id
    if c.data=="broadcast_cancel":
        broadcast_data.pop(uid,None); user_states.pop(uid,None)
        tb.answer_callback_query(c.id,"Отменено")
        tb.send_message(c.message.chat.id,"Отменено.",reply_markup=main_kb())
        return
    if c.data=="broadcast_save_tpl":
        user_states[uid]="awaiting_tpl_save_name"
        tb.answer_callback_query(c.id,"Введи имя")
        tb.send_message(c.message.chat.id,"Введи имя шаблона:",reply_markup=cancel_kb())
        return
    if c.data=="broadcast_run":
        data=broadcast_data.get(uid)
        if not data:
            tb.answer_callback_query(c.id,"Нет данных"); return
        broadcast_data.pop(uid,None); user_states.pop(uid,None)
        tb.answer_callback_query(c.id,"Запускаю...")
        start_broadcast_job(uid,c.message.chat.id,data)

@tb.message_handler(func=lambda m: user_states.get(m.from_user.id)=="awaiting_tpl_save_name")
def state_tpl_save(m):
    if m.text=="⬅️ Назад":
        user_states.pop(m.from_user.id,None); tb.send_message(m.chat.id,"Отмена.",reply_markup=main_kb()); return
    name=m.text.strip()
    uid=m.from_user.id
    data=broadcast_data.get(uid)
    if not data:
        tb.send_message(m.chat.id,"Нет данных для шаблона. Сделай рассылку заново.",reply_markup=main_kb())
        user_states.pop(uid,None)
        return
    # сохраняем без байтов фото (только признак)
    templates[name]={"text":data.get("text_html"),"caption":data.get("caption_html"),"has_photo": data.get("photo_bytes") is not None,"buttons":data.get("buttons",[])}
    save_templates()
    user_states.pop(uid,None)
    tb.send_message(m.chat.id,f"✅ Шаблон '{name}' сохранен.",reply_markup=templates_kb())

# перехват сохранения шаблона - сохраняем до удаления
def start_broadcast_job(admin_uid, chat_id, data):
    # сохраним как last для шаблонов
    broadcast_data[admin_uid] = data  # для возможного сохранения
    threading.Thread(target=run_broadcast,args=(admin_uid,chat_id,data),daemon=True).start()

def build_inline_kb(buttons):
    if not buttons: return None
    kb=types.InlineKeyboardMarkup(row_width=1)
    for txt,url in buttons:
        kb.add(types.InlineKeyboardButton(txt,url=url))
    return kb

def run_broadcast(admin_uid, chat_id, data):
    interval=get_interval()
    total=len(chats)
    if total==0:
        tb.send_message(chat_id,"❌ Нет чатов."); return
    # создаем событие остановки
    stop_event=threading.Event()
    active_broadcasts[admin_uid]={"event":stop_event,"running":True,"total":total}
    # прогресс сообщение
    prog_msg=tb.send_message(chat_id,f"🚀 Старт {total} чатов | Интервал {interval} мин\n0/{total} (0%)")
    ok=0; fail=0; flood_extra=0
    stopped=False
    start_time=time.time()
    # 32 - автоподписка аккаунтов на канал
    ensure_all_joined()
    active_clients=[c for c in clients if _await(c.is_user_authorized())]
    if not active_clients:
        tb.send_message(chat_id,"❌ Нет авторизованных аккаунтов.")
        active_broadcasts[admin_uid]["running"]=False
        return
    # уведомления админам
    for aid in ADMIN_IDS:
        if aid!=chat_id:
            try: tb.send_message(aid,f"📢 Админ {admin_uid} запустил рассылку на {total} чатов")
            except: pass
    # ротация
    for idx, target in enumerate(list(chats)):
        if stop_event.is_set():
            stopped=True
            break
        cur_client=active_clients[idx % len(active_clients)]
        # проверка паузы? пока без
        try:
            buttons=data.get("buttons",[])
            kb=None
            # Telethon кнопки
            from telethon.tl.types import KeyboardButtonUrl
            from telethon.tl.types import ReplyInlineMarkup, KeyboardButtonRow
            if buttons:
                rows=[]
                for txt,url in buttons:
                    rows.append([KeyboardButtonUrl(text=txt,url=url)])
                tele_kb=ReplyInlineMarkup(rows=rows) if rows else None
            else:
                tele_kb=None
            if data["photo_bytes"] is not None:
                bio=io.BytesIO(data["photo_bytes"])
                bio.name="photo.jpg"
                caption=data["caption_html"] or ""
                _await(cur_client.send_file(target,bio,caption=caption,parse_mode="html",buttons=tele_kb))
            else:
                text=data["text_html"] or ""
                _await(cur_client.send_message(target,text,parse_mode="html",link_preview=False,buttons=tele_kb))
            ok+=1
        except errors.FloodWaitError as e:
            wait=int(e.seconds)+3
            flood_extra+=wait
            print(f"FloodWait {target} {wait}s")
            time.sleep(wait)
            # повтор одна попытка
            try:
                if data["photo_bytes"] is not None:
                    bio=io.BytesIO(data["photo_bytes"])
                    bio.name="photo.jpg"
                    _await(cur_client.send_file(target,bio,caption=data["caption_html"] or "",parse_mode="html"))
                else:
                    _await(cur_client.send_message(target,data["text_html"] or "",parse_mode="html",link_preview=False))
                ok+=1
            except Exception as e2:
                fail+=1
                print(f"retry fail {target}: {e2}")
        except Exception as e:
            # фолбэк: если не удалось фото, пробуем текст
            if data["photo_bytes"] is not None:
                try:
                    fallback_text = (data["caption_html"] or data["text_html"] or "") or " "
                    # добавляем кнопки текстом если есть
                    if data.get("buttons"):
                        fallback_text += "\n" + "\n".join([f"{t}: {u}" for t,u in data["buttons"]])
                    _await(cur_client.send_message(target, fallback_text, parse_mode="html", link_preview=False))
                    ok+=1
                    print(f"fallback text ok for {target} after {e}")
                    continue
                except Exception as e2:
                    print(f"fallback fail {target}: {e2}")
            fail+=1
            print(f"fail {target}: {e}")
        # прогресс бар каждые 5 или 3 сек
        if (idx+1)%5==0 or idx+1==total:
            try:
                pct=int((idx+1)/total*100)
                tb.edit_message_text(f"🚀 Рассылка {idx+1}/{total} ({pct}%)\n✅ {ok} | ❌ {fail}\nИнтервал {interval} мин",chat_id,prog_msg.message_id)
            except: pass
        # задержка с возможностью остановки
        base_delay=interval*60
        delay = random.uniform(1.5,2.8) if base_delay==0 else base_delay + random.uniform(-0.7,0.7)
        if stop_event.wait(timeout=delay):
            stopped=True
            break
    elapsed=int(time.time()-start_time)
    active_broadcasts[admin_uid]["running"]=False
    if stopped:
        tb.send_message(chat_id,f"⏹️ Остановлено пользователем.\nУспешно: {ok}/{total}\nОшибок: {fail}\nВремя: {elapsed//60}м {elapsed%60}с",reply_markup=main_kb())
    else:
        tb.send_message(chat_id,f"✅ Готово!\nУспешно: {ok}\nОшибок: {fail}\nВремя: {elapsed//60}м {elapsed%60}с\nДоп. ожидание Flood: {flood_extra}с",reply_markup=main_kb())
    # сохраняем шаблон автоматом последний
    try:
        templates[f"last_{int(time.time())}"]={"text":data.get("text_html"),"caption":data.get("caption_html"),"has_photo": data["photo_bytes"] is not None,"buttons":data.get("buttons",[])}
        save_templates()
    except: pass
    log_stats({"time":datetime.datetime.now().isoformat(),"total":total,"ok":ok,"fail":fail,"interval":interval,"elapsed":elapsed})
    # уведомления админам 20
    for aid in ADMIN_IDS:
        try:
            if aid!=chat_id:
                tb.send_message(aid,f"✅ Рассылка завершена {admin_uid}\n✅ {ok}/{total} | ❌ {fail} | ⏱ {elapsed}с")
        except: pass

# шаблоны колбэки
@tb.callback_query_handler(func=lambda c: c.data.startswith("tpl_"))
def cb_tpl(c):
    if c.data.startswith("tpl_load:"):
        name=c.data.split(":",1)[1]
        tpl=templates.get(name)
        if not tpl:
            tb.answer_callback_query(c.id,"Не найдено"); return
        # загружаем как broadcast_data
        broadcast_data[c.from_user.id]={"text_html":tpl.get("text"),"caption_html":tpl.get("caption"),"photo_bytes":None if not tpl.get("has_photo") else b"", "buttons":tpl.get("buttons",[])}  # фото не сохраняем полностью для простоты
        tb.answer_callback_query(c.id,f"Шаблон {name} загружен")
        show_confirm(c.from_user.id,c.message.chat.id)
    elif c.data.startswith("tpl_del:"):
        name=c.data.split(":",1)[1]
        if name in templates:
            templates.pop(name); save_templates()
            tb.answer_callback_query(c.id,"Удален")
            tb.edit_message_text(f"Удален {name}",c.message.chat.id,c.message.message_id)

# --- Render health server (для бесплатного хоста) ---
try:
    from flask import Flask
    _flask_app = Flask(__name__)
    @_flask_app.route("/")
    def _health(): return "OK"
    @_flask_app.route("/health")
    def _health2(): return "OK"
    threading.Thread(target=lambda: _flask_app.run(host="0.0.0.0", port=int(os.getenv("PORT","10000"))), daemon=True).start()
    print(f"Health server on PORT {os.getenv('PORT','10000')}")
except: pass

# --- запуск ---
if __name__=="__main__":
    print("Бот запущен. Ожидаем команд...")
    print(f"Чатов: {len(chats)} | Интервал: {get_interval()} мин | Аккаунтов: {len(clients)}")
    try:
        tb.infinity_polling(skip_pending=True,timeout=20)
    except Exception as e:
        print(f"Критическая ошибка: {e}")
        input("Enter...")
