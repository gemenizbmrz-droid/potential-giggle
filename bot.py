import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from telegram import Update, ChatPermissions
from telegram.ext import Application, MessageHandler, filters, ContextTypes
from telegram.error import TelegramError

logging.basicConfig(format="%(asctime)s [%(levelname)s] %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN  = "8806116529:AAEpsOfVElNn0BoAKF2k4WkvFsxY_ecOPBs"
CREATOR_ID = 8547898258
DATA_FILE  = "data/db.json"

RANK_TITLE = {5:"Создатель",4:"Старший администратор",3:"Администратор",2:"Старший модератор",1:"Модератор"}
RANK_STARS = {5:"⭐⭐⭐⭐⭐",4:"⭐⭐⭐⭐",3:"⭐⭐⭐",2:"⭐⭐",1:"⭐"}
RANK_ICON  = {5:"👑",4:"🛡",3:"🔰",2:"🔸",1:"🔹"}

# ── БД ──────────────────────────────────────────────────────────────────────
def load_db():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE,"r",encoding="utf-8") as f:
            return json.load(f)
    return {"chat_id":None,"admins":{},"warns":{},"members":{},"ban_forms":[]}

def save_db(db):
    os.makedirs("data",exist_ok=True)
    with open(DATA_FILE,"w",encoding="utf-8") as f:
        json.dump(db,f,ensure_ascii=False,indent=2)

# ── Ранги ────────────────────────────────────────────────────────────────────
def get_rank(db, uid):
    if uid == CREATOR_ID: return 5
    return db["admins"].get(str(uid),{}).get("rank",0)

def can_promote(pr, tr):
    return pr >= 4 and 1 <= tr < pr

# ── Поиск участника ──────────────────────────────────────────────────────────
async def find_member(context, db, username):
    username = username.lower().lstrip("@")
    chat_id = db.get("chat_id")
    if not chat_id:
        return None
    # 1. Кеш
    for uid, info in db.get("members",{}).items():
        if (info.get("username") or "").lower() == username:
            class FU:
                id = int(uid)
                full_name = info.get("name", uid)
                first_name = info.get("name", uid)
                username = info.get("username")
            return FU()
    # 2. Telegram API
    try:
        member = await context.bot.get_chat_member(chat_id, f"@{username}")
        u = member.user
        db.setdefault("members",{})[str(u.id)] = {"username": u.username, "name": u.full_name}
        save_db(db)
        return u
    except TelegramError as e:
        logger.warning(f"find_member @{username}: {e}")
        return None

# ── Форматирование ───────────────────────────────────────────────────────────
def link(user):
    name = getattr(user,"full_name",None) or getattr(user,"first_name",None) or str(user.id)
    return f'<a href="tg://user?id={user.id}">{name}</a>'

def dur_display(td):
    s = int(td.total_seconds())
    if s < 3600:   return f"{s//60} мин."
    if s < 86400:  return f"{s//3600} ч."
    d = td.days
    if d % 7 == 0: return f"{d//7} нед."
    return f"{d} д."

def parse_dur(text):
    t = text.strip().lower()
    pats = [
        (r"(\d+)\s*(мин|минут\w*)",   "minutes"),
        (r"(\d+)\s*(час\w*|ч\.?)",    "hours"),
        (r"(\d+)\s*(ден\w*|дн\w*|д\.?)","days"),
        (r"(\d+)\s*(недел\w*|нед\.?)","weeks"),
    ]
    for p,u in pats:
        m = re.search(p,t)
        if m: return timedelta(**{u:int(m.group(1))})
    m = re.match(r"^(\d+)$",t)
    if m: return timedelta(days=int(m.group(1)))
    return None

MUTE_OFF = ChatPermissions(can_send_messages=False)
MUTE_ON  = ChatPermissions(can_send_messages=True,can_send_polls=True,
                            can_send_other_messages=True,can_add_web_page_previews=True,
                            can_invite_users=True)

# ── Красивые сообщения ───────────────────────────────────────────────────────
def msg_mute(tgt, mod, disp, reason):
    return (f"╔══════════════════╗\n"
            f"       🔇 <b>МУТ</b>\n"
            f"╚══════════════════╝\n\n"
            f"👤 <b>Пользователь:</b> {link(tgt)}\n"
            f"⏱ <b>Срок:</b> {disp}\n"
            f"💬 <b>Причина:</b> {reason}\n"
            f"👮 <b>Модератор:</b> {link(mod)}")

def msg_warn(tgt, mod, count, reason, auto_ban=False):
    bar = "🟥"*count + "⬜"*(3-count)
    ex  = "\n\n🚫 <b>3/3 — автобан на 10 дней!</b>" if auto_ban else ""
    return (f"╔══════════════════╗\n"
            f"    ⚠️ <b>ПРЕДУПРЕЖДЕНИЕ</b>\n"
            f"╚══════════════════╝\n\n"
            f"👤 <b>Пользователь:</b> {link(tgt)}\n"
            f"📊 <b>Варны:</b> {bar} ({count}/3)\n"
            f"💬 <b>Причина:</b> {reason}\n"
            f"👮 <b>Модератор:</b> {link(mod)}{ex}")

def msg_ban(tgt, mod, disp, reason):
    hdr = f"🔴 <b>БАН · {disp}</b>" if disp else "🔴 <b>БАН НАВСЕГДА</b>"
    return (f"╔══════════════════╗\n"
            f"     {hdr}\n"
            f"╚══════════════════╝\n\n"
            f"👤 <b>Пользователь:</b> {link(tgt)}\n"
            f"💬 <b>Причина:</b> {reason}\n"
            f"👮 <b>Модератор:</b> {link(mod)}")

def msg_promote(tgt, rank):
    return (f"╔══════════════════╗\n"
            f"   {RANK_ICON[rank]} <b>НАЗНАЧЕНИЕ</b>\n"
            f"╚══════════════════╝\n\n"
            f"✅ {link(tgt)} назначен(а)\n"
            f"{RANK_STARS[rank]} <b>{RANK_TITLE[rank]}</b>")

def msg_demote(tgt, rank):
    if rank == 0: return f"🔻 {link(tgt)} лишён(а) всех прав"
    return (f"🔻 {link(tgt)} понижен(а) до\n"
            f"{RANK_STARS[rank]} <b>{RANK_TITLE[rank]}</b>")

# ── Группа: кеш участников ───────────────────────────────────────────────────
async def on_group_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type not in ("group","supergroup"): return

    db = load_db()
    if db.get("chat_id") is None:
        db["chat_id"] = chat.id
        logger.info(f"Chat registered: {chat.id}")

    u = update.effective_user
    if u and not u.is_bot:
        db.setdefault("members",{})[str(u.id)] = {"username":u.username,"name":u.full_name}

    if str(CREATOR_ID) not in db["admins"]:
        db["admins"][str(CREATOR_ID)] = {"rank":5,"username":None,"name":"Создатель"}

    save_db(db)

    txt = (update.message.text or "").strip().lower() if update.message else ""
    if txt in ("кто админ","кто адм","кто администратор","список админов","adminlist"):
        await show_admins(update, db)

async def show_admins(update, db):
    if not db["admins"]:
        await update.message.reply_text("Список администраторов пуст."); return
    by_rank = {}
    for uid,info in db["admins"].items():
        by_rank.setdefault(info.get("rank",0),[]).append(info)
    lines = ["<b>👥 Администрация чата</b>\n"]
    for r in sorted(by_rank.keys(),reverse=True):
        lines.append(f"{RANK_STARS[r]} <b>{RANK_TITLE[r]}</b>")
        for info in by_rank[r]:
            lines.append(f"  {RANK_ICON[r]} {info.get('name','—')}")
        lines.append("")
    await update.message.reply_html("\n".join(lines))

# ── ЛС ──────────────────────────────────────────────────────────────────────
PENDING = "pending"

async def on_private_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private": return
    db   = load_db()
    user = update.effective_user
    rank = get_rank(db, user.id)
    if rank == 0:
        await update.message.reply_text("❌ У вас нет прав администратора."); return

    raw   = update.message.text.strip()
    lines = [l.strip() for l in raw.splitlines() if l.strip()]

    # Ждём @username
    if PENDING in context.user_data and raw.startswith("@"):
        p = context.user_data.pop(PENDING)
        un = raw.lstrip("@")
        if p["type"] == "mute":    await do_mute(update,context,db,user,rank,un,p["dur"],p["reason"])
        elif p["type"] == "warn":  await do_warn(update,context,db,user,rank,un,p["reason"])
        elif p["type"] == "ban":   await do_ban(update,context,db,user,rank,un,p.get("dur"),p["reason"])
        elif p["type"] == "promote": await do_promote(update,context,db,user,rank,un,p["tr"])
        elif p["type"] == "demote":  await do_demote(update,context,db,user,rank,un,p["tr"])
        return

    # Повысить N @username
    m = re.match(r"^повысить\s+(\d)\s+@?(\S+)$", raw, re.I)
    if m:
        await do_promote(update,context,db,user,rank,m.group(2),int(m.group(1))); return

    # Понизить N @username
    m = re.match(r"^понизить\s+(\d)\s+@?(\S+)$", raw, re.I)
    if m:
        await do_demote(update,context,db,user,rank,m.group(2),int(m.group(1))); return

    # Принять / Отклонить
    m = re.match(r"^принять\s+(\d+)$", raw, re.I)
    if m and rank >= 4:
        await do_accept(update,context,db,user,int(m.group(1))); return

    m = re.match(r"^отклонить\s+(\d+)$", raw, re.I)
    if m and rank >= 4:
        await do_reject(update,context,db,user,int(m.group(1))); return

    if raw.lower() == "формы" and rank >= 4:
        await show_forms(update,db); return

    # /ban форма
    m = re.match(r"^/ban\s+(\d+)[,\s]+@?(\S+)[,\s]+by\s+@?(\S+)", raw, re.I)
    if m:
        await do_submit(update,context,db,user,int(m.group(1)),m.group(2),m.group(3)); return

    if len(lines) >= 1:
        action = lines[0].lower()
        tgt, reason = _tr(lines)

        # МУТ
        mm = re.match(r"^мут\s+(.+)$", action)
        if mm:
            dur_s = mm.group(1).split("@")[0].strip()  # срок — до @username
            if rank < 1: await update.message.reply_text("❌ Нужен Модератор+."); return
            if tgt: await do_mute(update,context,db,user,rank,tgt,dur_s,reason)
            else:
                context.user_data[PENDING]={"type":"mute","dur":dur_s,"reason":reason}
                await update.message.reply_html(f"✏️ Укажите @username:")
            return

        # ВАРН
        if action in ("варн","warn"):
            if rank < 2: await update.message.reply_text("❌ Нужен Старший модератор+."); return
            if tgt: await do_warn(update,context,db,user,rank,tgt,reason)
            else:
                context.user_data[PENDING]={"type":"warn","reason":reason}
                await update.message.reply_text("✏️ Укажите @username:")
            return

        # БАН на срок
        bm = re.match(r"^бан\s+(.+)$", action)
        if bm:
            dur_s = bm.group(1).split("@")[0].strip()
            if rank < 3: await update.message.reply_text("❌ Нужен Администратор+."); return
            if tgt: await do_ban(update,context,db,user,rank,tgt,dur_s,reason)
            else:
                context.user_data[PENDING]={"type":"ban","dur":dur_s,"reason":reason}
                await update.message.reply_html(f"✏️ Укажите @username:")
            return

        # БАН навсегда
        if action == "бан":
            if rank < 3: await update.message.reply_text("❌ Нужен Администратор+."); return
            if tgt: await do_ban(update,context,db,user,rank,tgt,None,reason)
            else:
                context.user_data[PENDING]={"type":"ban","dur":None,"reason":reason}
                await update.message.reply_text("✏️ Укажите @username:")
            return

    await send_help(update)

def _tr(lines):
    """
    Вытащить @username и причину из строк.
    Поддерживает форматы:
      - Мут 1 час @username\nПричина   (username в первой строке)
      - Мут 1 час\n@username\nПричина  (username на второй строке)
      - Мут 1 час\n@username           (без причины)
    """
    tgt = None
    reason = "Не указана"

    # Ищем @username в ЛЮБОЙ строке (включая первую с action)
    all_tokens = []
    for l in lines:
        all_tokens.extend(l.split())

    # Найдём первый токен начинающийся с @
    uname_idx = None
    for i, tok in enumerate(all_tokens):
        if tok.startswith("@"):
            tgt = tok.lstrip("@")
            uname_idx = i
            break

    if tgt and uname_idx is not None:
        # Всё после @username — причина
        rest = all_tokens[uname_idx+1:]
        if rest:
            reason = " ".join(rest)

    return tgt, reason

async def send_help(update):
    await update.message.reply_html(
        "ℹ️ <b>Команды (пишите в ЛС):</b>\n\n"
        "🔇 <b>Мут</b>\n<code>Мут 24 часа\n@username\nПричина</code>\n\n"
        "⚠️ <b>Варн</b> (3 → автобан 10 дней)\n<code>Варн\n@username\nПричина</code>\n\n"
        "🔴 <b>Бан на срок</b>\n<code>Бан 5 дней\n@username\nПричина</code>\n\n"
        "🔴 <b>Бан навсегда</b>\n<code>Бан\n@username\nПричина</code>\n\n"
        "⬆️ <code>Повысить 4 @username</code>\n"
        "⬇️ <code>Понизить 1 @username</code>\n\n"
        "📋 Форма: <code>/ban дней, @user, by @вы</code>\n\n"
        "<b>Ранги:</b> 1=Мод · 2=Ст.Мод · 3=Адм · 4=Ст.Адм"
    )

# ── Действия ─────────────────────────────────────────────────────────────────
async def do_mute(update,context,db,mod,rank,username,dur_str,reason):
    td = parse_dur(dur_str)
    if not td:
        await update.message.reply_html(f"❌ Не понял срок: <b>{dur_str}</b>\nПример: <code>30 минут · 2 часа · 1 день</code>"); return
    chat_id = db.get("chat_id")
    tgt = await find_member(context,db,username)
    if not tgt:
        await update.message.reply_text(f"❌ @{username} не найден.\nПользователь должен написать в чате хотя бы раз."); return
    until = datetime.now(timezone.utc)+td
    try:
        await context.bot.restrict_chat_member(chat_id=chat_id,user_id=tgt.id,permissions=MUTE_OFF,until_date=until)
    except TelegramError as e:
        await update.message.reply_text(f"❌ Telegram: {e}"); return
    disp = dur_display(td)
    await context.bot.send_message(chat_id=chat_id,text=msg_mute(tgt,mod,disp,reason),parse_mode="HTML")
    await update.message.reply_text(f"✅ Мут на {disp} выдан.")

async def do_warn(update,context,db,mod,rank,username,reason):
    chat_id = db.get("chat_id")
    tgt = await find_member(context,db,username)
    if not tgt:
        await update.message.reply_text(f"❌ @{username} не найден.\nПользователь должен написать в чате хотя бы раз."); return
    uid = str(tgt.id)
    db["warns"][uid] = db["warns"].get(uid,0)+1
    count = db["warns"][uid]; save_db(db)
    ab = count >= 3
    await context.bot.send_message(chat_id=chat_id,text=msg_warn(tgt,mod,count,reason,ab),parse_mode="HTML")
    if ab:
        until = datetime.now(timezone.utc)+timedelta(days=10)
        try:
            await context.bot.ban_chat_member(chat_id=chat_id,user_id=tgt.id,until_date=until)
        except TelegramError as e:
            await update.message.reply_text(f"❌ Не удалось забанить: {e}"); return
        db["warns"][uid]=0; save_db(db)
        await update.message.reply_text("✅ 3 варна — автобан на 10 дней.")
    else:
        await update.message.reply_text(f"✅ Варн {count}/3 выдан.")

async def do_ban(update,context,db,mod,rank,username,dur_str,reason):
    chat_id = db.get("chat_id")
    tgt = await find_member(context,db,username)
    if not tgt:
        await update.message.reply_text(f"❌ @{username} не найден.\nПользователь должен написать в чате хотя бы раз."); return
    if dur_str:
        td = parse_dur(dur_str)
        if not td:
            await update.message.reply_html(f"❌ Не понял срок: <b>{dur_str}</b>"); return
        until = datetime.now(timezone.utc)+td; disp = dur_display(td)
        try: await context.bot.ban_chat_member(chat_id=chat_id,user_id=tgt.id,until_date=until)
        except TelegramError as e:
            await update.message.reply_text(f"❌ Telegram: {e}"); return
    else:
        disp = None
        try: await context.bot.ban_chat_member(chat_id=chat_id,user_id=tgt.id)
        except TelegramError as e:
            await update.message.reply_text(f"❌ Telegram: {e}"); return
    await context.bot.send_message(chat_id=chat_id,text=msg_ban(tgt,mod,disp,reason),parse_mode="HTML")
    await update.message.reply_text(f"✅ Бан {'на '+disp if disp else 'навсегда'} выдан.")

async def do_promote(update,context,db,mod,mod_rank,username,tr):
    if not can_promote(mod_rank,tr):
        await update.message.reply_text(f"❌ Нельзя назначить ранг {tr}. Ваш ранг: {mod_rank}."); return
    chat_id = db.get("chat_id")
    tgt = await find_member(context,db,username)
    if not tgt:
        await update.message.reply_text(f"❌ @{username} не найден.\nПользователь должен написать в чате хотя бы раз."); return
    uid = str(tgt.id)
    name = getattr(tgt,"full_name",None) or getattr(tgt,"first_name",None) or str(uid)
    db["admins"][uid]={"rank":tr,"username":getattr(tgt,"username",None),"name":name}
    save_db(db)
    try:
        await context.bot.promote_chat_member(
            chat_id=chat_id,user_id=tgt.id,
            can_delete_messages=True,can_restrict_members=True,
            can_pin_messages=(tr>=3),can_manage_chat=(tr>=4),can_promote_members=(tr>=4))
        await context.bot.set_chat_administrator_custom_title(chat_id=chat_id,user_id=tgt.id,custom_title=RANK_TITLE[tr])
    except TelegramError as e:
        logger.warning(f"promote TG: {e}")
    await context.bot.send_message(chat_id=chat_id,text=msg_promote(tgt,tr),parse_mode="HTML")
    await update.message.reply_text(f"✅ {RANK_TITLE[tr]} назначен(а).")

async def do_demote(update,context,db,mod,mod_rank,username,tr):
    if mod_rank < 4:
        await update.message.reply_text("❌ Недостаточно прав."); return
    chat_id = db.get("chat_id")
    tgt = await find_member(context,db,username)
    if not tgt:
        await update.message.reply_text(f"❌ @{username} не найден."); return
    uid = str(tgt.id)
    name = getattr(tgt,"full_name",None) or getattr(tgt,"first_name",None) or str(uid)
    if tr == 0: db["admins"].pop(uid,None)
    else: db["admins"][uid]={"rank":tr,"username":getattr(tgt,"username",None),"name":name}
    save_db(db)
    try:
        await context.bot.promote_chat_member(
            chat_id=chat_id,user_id=tgt.id,
            can_delete_messages=(tr>0),can_restrict_members=(tr>0),
            can_pin_messages=(tr>=3),can_manage_chat=False,can_promote_members=False)
    except TelegramError as e:
        logger.warning(f"demote TG: {e}")
    await context.bot.send_message(chat_id=chat_id,text=msg_demote(tgt,tr),parse_mode="HTML")
    await update.message.reply_text("✅ Готово.")

# ── Формы ────────────────────────────────────────────────────────────────────
async def do_submit(update,context,db,user,days,tgt_un,sub_un):
    form={"id":len(db.get("ban_forms",[]))+1,"days":days,"target_username":tgt_un,
          "submitter_id":user.id,"submitter_name":user.full_name,"submitter_username":sub_un,"status":"pending"}
    db.setdefault("ban_forms",[]).append(form); save_db(db)
    await update.message.reply_html(f"✅ Форма <b>#{form['id']}</b> подана. Ожидайте решения.")
    notify=(f"📋 <b>Форма на бан #{form['id']}</b>\n\n"
            f"👤 Цель: @{tgt_un}\n📅 Срок: {days} дней\n👮 Подал: @{sub_un}\n\n"
            f"<code>Принять {form['id']}</code>\n<code>Отклонить {form['id']}</code>")
    seniors={CREATOR_ID}|{int(uid) for uid,info in db["admins"].items() if info.get("rank",0)>=4}
    for sid in seniors:
        try: await context.bot.send_message(sid,notify,parse_mode="HTML")
        except TelegramError: pass

async def do_accept(update,context,db,mod,fid):
    form=next((f for f in db.get("ban_forms",[]) if f["id"]==fid and f["status"]=="pending"),None)
    if not form:
        await update.message.reply_text("❌ Форма не найдена."); return
    form["status"]="accepted"; save_db(db)
    chat_id=db.get("chat_id")
    tgt=await find_member(context,db,form["target_username"])
    if not tgt:
        await update.message.reply_text(f"❌ @{form['target_username']} не найден."); return
    until=datetime.now(timezone.utc)+timedelta(days=form["days"])
    try: await context.bot.ban_chat_member(chat_id=chat_id,user_id=tgt.id,until_date=until)
    except TelegramError as e:
        await update.message.reply_text(f"❌ {e}"); return
    reason=f"Форма #{fid}, by @{form['submitter_username']}"
    await context.bot.send_message(chat_id=chat_id,text=msg_ban(tgt,mod,f"{form['days']} д.",reason),parse_mode="HTML")
    await update.message.reply_text(f"✅ Форма #{fid} принята.")
    try: await context.bot.send_message(form["submitter_id"],f"✅ Форма <b>#{fid}</b> принята.",parse_mode="HTML")
    except TelegramError: pass

async def do_reject(update,context,db,mod,fid):
    form=next((f for f in db.get("ban_forms",[]) if f["id"]==fid and f["status"]=="pending"),None)
    if not form:
        await update.message.reply_text("❌ Форма не найдена."); return
    form["status"]="rejected"; save_db(db)
    await update.message.reply_text(f"✅ Форма #{fid} отклонена.")
    try: await context.bot.send_message(form["submitter_id"],f"❌ Форма <b>#{fid}</b> отклонена.",parse_mode="HTML")
    except TelegramError: pass

async def show_forms(update,db):
    pend=[f for f in db.get("ban_forms",[]) if f["status"]=="pending"]
    if not pend:
        await update.message.reply_text("📋 Нет ожидающих форм."); return
    lines=["📋 <b>Ожидающие формы:</b>\n"]
    for f in pend:
        lines.append(f"<b>#{f['id']}</b> · @{f['target_username']} · {f['days']} д. · by @{f['submitter_username']}")
    lines.append("\n<code>Принять N</code> / <code>Отклонить N</code>")
    await update.message.reply_html("\n".join(lines))

# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.TEXT, on_group_msg))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT, on_private_msg))
    logger.info("🤖 Iris | Чат-менеджер запущен")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
