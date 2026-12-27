"""
Spikebot (@Vlaslovebot) Cloud 24/7 Server (Render / Koyeb / Railway / Cloud Run)
Автономный облачный веб-сервер (FastAPI + Telegram Webhook/Polling + Director Tim Bridge):
- Работает 24/7 БЕЗ включенного компьютера Власлава.
- Не требует тяжелого Chrome/Selenium (минимальное потребление RAM < 120 МБ — идеально для Render Free 512MB).
- Поддерживает ВСЕ функции v20: купоны ставок + PNG Flex-карты (с кириллицей на Linux), Telegram Stars (150/1500 XTR),
  калькулятор валуя (/ev, /bank), расписание (/schedule), AI-Скаут (/scout), разбор любого матча КХЛ и совместный тест с @Mixa_MK.
- Держит связь ТОЛЬКО с Директором Тимом (через /api/director/briefing и GitHub Issues при наличии GITHUB_TOKEN),
  чтобы Директор в Офисе видел метрики, лиды и пожелания партнеров и планировал развитие.
"""

import os
import re
import sys
import json
import time
import ssl
import threading
import urllib.request
import urllib.error
from datetime import datetime
from typing import Dict, Any, Optional
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

ssl._create_default_https_context = ssl._create_unverified_context

from analytics_core.knowledge_base import KnowledgeBase
from analytics_core.predictor_engine import PredictorEngine
from analytics_core.outcome_tracker import OutcomeTracker
from analytics_core.self_learning_model import SelfLearningModel
from analytics_core.self_analysis_audit import SelfAnalysisAudit
from analytics_core.commercial_packaging import CommercialPackaging

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
BOT_USERNAME = os.environ.get("BOT_USERNAME", "Vlaslovebot")
RENDER_EXTERNAL_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
DIRECTOR_REPO = os.environ.get("DIRECTOR_REPO", "GlobalTeamPartners/remote-agents-control").strip()

SUBSCRIBERS_FILE = os.path.join(BASE_DIR, "subscribers.json")
DAILY_INSIGHTS_FILE = os.path.join(BASE_DIR, "daily_insights.json")
CO_TESTING_LOG_FILE = os.path.join(BASE_DIR, "co_testing_log.json")
DIRECTOR_INBOX_FILE = os.path.join(BASE_DIR, "director_cloud_inbox.json")
FLEX_CARD_FILE = os.path.join(BASE_DIR, "flex_card_latest.png")

TRUSTED_PARTNER_USERNAMES = {"mixa_mk": "Михаил (@Mixa_MK)"}
VLASLAV_ID = "8538272428"
YURI_ID = "173185967"

kb = KnowledgeBase()
predictor = PredictorEngine(kb)
tracker = OutcomeTracker(kb)
model = SelfLearningModel(kb)
audit = SelfAnalysisAudit(kb, model)

SUBS_LOCK = threading.Lock()
AWAITING_CUSTOM_STAT_USERS = set()
LAST_UPDATE_ID = 0
BOOT_TIME = datetime.utcnow().isoformat() + "Z"

REPLY_KEYBOARD_MENU = {
    "keyboard": [
        [{"text": "⚡ Сигнал + Flex-карта (Тест)"}, {"text": "🧠 Аудит самоанализа (Win Rate & ROI)"}],
        [{"text": "🏆 Рейтинг лучших инсайтов дня"}, {"text": "🧮 Калькулятор Валуя и Банка"}],
        [{"text": "📊 Совместный тест (@Mixa_MK)"}, {"text": "💼 Тарифы и способы продажи"}]
    ],
    "resize_keyboard": True,
    "is_persistent": True
}

app = FastAPI(title="Spikebot (@Vlaslovebot) KHL Cloud 24/7", version="20.1-cloud")


def load_json(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path: str, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_subscribers() -> Dict[str, Any]:
    with SUBS_LOCK:
        return load_json(SUBSCRIBERS_FILE, {
            VLASLAV_ID: {"teams": [], "bankroll": 50000},
            YURI_ID: {"teams": [], "bankroll": 50000},
            "76562163": {"teams": [], "bankroll": 50000, "username": "Mixa_MK", "first_name": "Михаил", "role": "partner_tester", "live_alerts": True}
        })


def save_subscribers(subs: Dict[str, Any]):
    with SUBS_LOCK:
        save_json(SUBSCRIBERS_FILE, subs)


def get_partner_chat_ids(subs=None):
    subs = subs or get_subscribers()
    res = []
    for cid, info in subs.items():
        if not isinstance(info, dict):
            continue
        if info.get("role") in ("partner_admin", "partner_tester", "vip_subscriber") or info.get("vip") or str(info.get("username", "")).lower() in TRUSTED_PARTNER_USERNAMES:
            res.append((str(cid), info))
    return res


def push_to_director_tim(author: str, category: str, text: str):
    """Сохраняет событие в облачный инбокс Директора Тима и (если задан GITHUB_TOKEN) создает задачу в Virtual Office"""
    inbox = load_json(DIRECTOR_INBOX_FILE, [])
    item = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "author": author,
        "category": category,
        "text": text,
        "project": "Юра"
    }
    inbox.append(item)
    save_json(DIRECTOR_INBOX_FILE, inbox[-200:])

    if GITHUB_TOKEN and DIRECTOR_REPO:
        try:
            url = f"https://api.github.com/repos/{DIRECTOR_REPO}/issues"
            payload = {
                "title": f"CMD: TIM: [Cloud Spikebot | {category}] {author}: {text[:80]} | PROJ: Юра",
                "body": f"**Источник:** Spikebot Cloud 24/7 (`@{BOT_USERNAME}`)\n**Автор:** {author}\n**Категория:** {category}\n\n{text}",
                "labels": ["cloud-bot", "khl"]
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"token {GITHUB_TOKEN}",
                    "Content-Type": "application/json",
                    "User-Agent": "Spikebot-Cloud-24x7"
                }
            )
            urllib.request.urlopen(req, timeout=8)
        except Exception as e:
            print(f"[DirectorBridge] GitHub push skipped: {e}")


def tg_api(method: str, payload: dict, timeout: int = 12):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_telegram_message(chat_id, text, reply_markup=None):
    data = {"chat_id": str(chat_id), "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_markup:
        data["reply_markup"] = reply_markup
    try:
        tg_api("sendMessage", data)
    except urllib.error.HTTPError as e:
        if e.code == 400:
            data_plain = {"chat_id": str(chat_id), "text": re.sub(r"<[^>]+>", "", text)}
            if reply_markup:
                data_plain["reply_markup"] = reply_markup
            try:
                tg_api("sendMessage", data_plain)
            except Exception:
                pass
    except Exception as e:
        print(f"sendMessage err {chat_id}: {e}")


def send_telegram_photo(chat_id, photo_path, caption="", reply_markup=None):
    if not os.path.exists(photo_path):
        if caption:
            send_telegram_message(chat_id, caption, reply_markup=reply_markup)
        return False
    boundary = f"----SpikeCloud{int(time.time() * 1000)}"
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    parts = []

    def add_field(k, v):
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))

    add_field("chat_id", str(chat_id))
    if caption:
        add_field("caption", caption[:970])
        add_field("parse_mode", "HTML")
    if reply_markup:
        add_field("reply_markup", json.dumps(reply_markup, ensure_ascii=False))
    with open(photo_path, "rb") as pf:
        img_bytes = pf.read()
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"{os.path.basename(photo_path)}\"\r\nContent-Type: image/png\r\n\r\n".encode("utf-8")
        + img_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    req = urllib.request.Request(url, data=b"".join(parts), headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        urllib.request.urlopen(req, timeout=15)
        return True
    except Exception as e:
        print(f"sendPhoto err {chat_id}: {e}")
        if caption:
            send_telegram_message(chat_id, caption, reply_markup=reply_markup)
        return False


def send_stars_invoice(chat_id, title, description, payload_id, stars_amount):
    try:
        tg_api("sendInvoice", {
            "chat_id": str(chat_id),
            "title": title,
            "description": description,
            "payload": payload_id,
            "provider_token": "",
            "currency": "XTR",
            "prices": [{"label": title, "amount": int(stars_amount)}]
        })
    except Exception as e:
        print(f"sendInvoice err: {e}")
        send_telegram_message(chat_id, f"⭐ Оформление «{title}» ({stars_amount} Stars) зафиксировано! Свяжитесь с @Vlaslove для мгновенной активации.", reply_markup=REPLY_KEYBOARD_MENU)


def generate_daily_rating_message():
    insights = load_json(DAILY_INSIGHTS_FILE, [])
    today_str = datetime.now().strftime("%d.%m.%Y")
    if not insights:
        return f"📊 <b>РЕЙТИНГ ИНСАЙТОВ ДНЯ ({today_str})</b>\n\nМатчи игрового дня в процессе анализа."
    sorted_ins = sorted(insights, key=lambda x: x.get("score", 0), reverse=True)
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    msg = f"🏆 <b>ИТОГОВЫЙ РЕЙТИНГ ИНСАЙТОВ ДНЯ | КХЛ</b>\n📅 <i>{today_str} • Облачное ядро Spikebot 24/7</i>\n\n"
    for i, item in enumerate(sorted_ins[:5]):
        prob = item.get("probability")
        p_str = f" • Вероятность: <b>{prob}%</b>" if prob else ""
        msg += f"{medals[i]} <b>{i+1} МЕСТО — Оценка {item.get('score', 8.5)}/10.0{p_str}</b>\n"
        msg += f"🏒 <b>{item.get('match', '')}</b> ({item.get('period', 1)}-й период)\n"
        msg += f"💡 {item.get('headline', '')}\n🏷 <i>{item.get('tier', 'A-класс')}</i>\n\n"
    return msg


def send_demo_prediction(chat_id):
    subs = get_subscribers()
    u_bank = float(subs.get(str(chat_id), {}).get("bankroll", 50000))
    res = CommercialPackaging.generate_matchup_forecast(kb, model, "Спартак - Динамо Москва", sender_label="Spikebot Cloud 24/7", bankroll_rub=u_bank)
    if res:
        html_msg, pred_obj = res
        CommercialPackaging.generate_flex_card_png(pred_obj, FLEX_CARD_FILE)
        send_telegram_photo(chat_id, FLEX_CARD_FILE, caption=f"⚡ <b>КУПОН SPIKEBOT CLOUD 24/7 | {pred_obj['match_name']}</b>")
        inline_kb = {
            "inline_keyboard": [
                [{"text": "⭐ Купить Day Pass (150 Stars)", "callback_data": "buy_stars_day"}, {"text": "🧮 Проверить свой кэф", "callback_data": "show_ev_calc"}],
                [{"text": "📅 Расписание КХЛ (МСК)", "callback_data": "show_schedule"}]
            ]
        }
        send_telegram_message(chat_id, html_msg, reply_markup=inline_kb)


def send_commercial_plans(chat_id):
    plans = CommercialPackaging.get_commercial_plans()
    msg = (
        f"💼 <b>ВИТРИНА ПОДПИСОК И B2B ПРОДАЖ | SPIKEBOT (@{BOT_USERNAME})</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"⭐ <b>1. {plans['tier_0_day_pass_stars']['name']}</b> — <b>{plans['tier_0_day_pass_stars']['price_month']}</b>\n"
        f"💎 <b>2. {plans['tier_1_telegram_vip']['name']}</b> — <b>{plans['tier_1_telegram_vip']['price_month']}</b>\n"
        f"📢 <b>3. {plans['tier_2_capper_whitelabel']['name']}</b> — <b>{plans['tier_2_capper_whitelabel']['price_month']}</b>\n"
        f"🔌 <b>4. {plans['tier_2_b2b_api']['name']}</b> — <b>{plans['tier_2_b2b_api']['price_month']}</b>\n"
        f"🏢 <b>5. {plans['tier_4_enterprise_license']['name']}</b> — <b>{plans['tier_4_enterprise_license']['price_one_off']}</b>\n\n"
        "👇 <b>Выберите тариф для мгновенной оплаты внутри Telegram:</b>"
    )
    kb_pay = {
        "inline_keyboard": [
            [{"text": "⭐ Купить Day Pass — 150 Telegram Stars", "callback_data": "buy_stars_day"}],
            [{"text": "💎 Купить VIP 30 дней — 1500 Telegram Stars", "callback_data": "buy_stars_vip"}],
            [{"text": "🤝 Заявка на White-Label / B2B API", "callback_data": "lead_whitelabel"}]
        ]
    }
    send_telegram_message(chat_id, msg, reply_markup=kb_pay)


def process_telegram_update(update: Dict[str, Any]):
    subs = get_subscribers()
    changed = False

    if "pre_checkout_query" in update:
        try:
            tg_api("answerPreCheckoutQuery", {"pre_checkout_query_id": update["pre_checkout_query"]["id"], "ok": True})
        except Exception:
            pass
        return

    if "message" in update and "successful_payment" in update["message"]:
        cid = str(update["message"]["chat"]["id"])
        stars = update["message"]["successful_payment"].get("total_amount", 0)
        uname = update["message"]["from"].get("username", "")
        subs.setdefault(cid, {"teams": [], "bankroll": 50000})
        subs[cid]["role"] = "vip_subscriber"
        subs[cid]["live_alerts"] = True
        subs[cid]["username"] = uname
        save_subscribers(subs)
        send_telegram_message(cid, f"🎉 <b>Оплата {stars} ⭐ Stars принята! VIP-доступ активирован 24/7.</b>", reply_markup=REPLY_KEYBOARD_MENU)
        send_telegram_message(VLASLAV_ID, f"💰 <b>ПРОДАЖА В ОБЛАКЕ @{BOT_USERNAME}:</b> @{uname} оплатил {stars} ⭐ Stars!")
        push_to_director_tim(f"@{uname}", "SALE_STARS", f"Оплачено {stars} Telegram Stars")
        return

    if "message" in update and "text" in update["message"]:
        msg_obj = update["message"]
        cid = str(msg_obj["chat"]["id"])
        text = msg_obj["text"].strip()
        text_lower = text.lower()
        uname = msg_obj["from"].get("username", "")
        fname = msg_obj["from"].get("first_name", "")
        uname_low = uname.lower()

        if cid not in subs:
            subs[cid] = {"teams": [], "bankroll": 50000}
            changed = True
        if uname and subs[cid].get("username") != uname:
            subs[cid]["username"] = uname
            subs[cid]["first_name"] = fname
            changed = True

        if uname_low in TRUSTED_PARTNER_USERNAMES or "partner_mixa_mk" in text_lower:
            if subs[cid].get("role") != "partner_tester":
                subs[cid]["role"] = "partner_tester"
                subs[cid]["live_alerts"] = True
                changed = True

        if changed:
            save_subscribers(subs)

        if text_lower.startswith("/start") or text in ["/menu", "меню", "старт"]:
            send_telegram_message(
                cid,
                f"☁️ <b>Spikebot (@{BOT_USERNAME}) v20 Cloud 24/7 активен!</b>\n\n"
                "Бот работает автономно в облаке 24/7 (без привязки к ноутбуку).\n"
                "• Напишите любую пару команд КХЛ (напр. <code>Спартак - Динамо</code>) для AI-прогноза с датой и временем матча\n"
                "• Команда <code>/schedule</code> — расписание ближайших игр (МСК)\n"
                "• Команда <code>/ev 1.90 76</code> — калькулятор валуя и банка",
                reply_markup=REPLY_KEYBOARD_MENU
            )
        elif any(k in text_lower for k in ["аудит", "audit", "win rate", "roi", "самоанализ"]) or text in ["/audit", "/stats"]:
            send_telegram_message(cid, audit.format_telegram_audit_report(), reply_markup=REPLY_KEYBOARD_MENU)
        elif any(k in text_lower for k in ["расписание", "когда игр", "кто сегодня играет"]) or text in ["/schedule", "/games"]:
            send_telegram_message(cid, CommercialPackaging.format_upcoming_schedule_message(), reply_markup=REPLY_KEYBOARD_MENU)
        elif len(CommercialPackaging.extract_teams_from_query(kb, text)) >= 2:
            sender_lbl = f"{fname} (@{uname})" if uname else fname
            u_bank = float(subs.get(cid, {}).get("bankroll", 50000))
            res = CommercialPackaging.generate_matchup_forecast(kb, model, text, sender_label=sender_lbl, bankroll_rub=u_bank)
            if res:
                f_html, f_pred = res
                png_p = os.path.join(BASE_DIR, f"flex_matchup_{cid}.png")
                CommercialPackaging.generate_flex_card_png(f_pred, png_p)
                send_telegram_photo(cid, png_p, caption=f"🏒 <b>{f_pred['match_name']} • {CommercialPackaging.resolve_match_datetime(f_pred)}</b>")
                send_telegram_message(cid, f_html, reply_markup=REPLY_KEYBOARD_MENU)
        elif any(k in text_lower for k in ["сигнал + flex", "пример прогноза", "демо", "demo"]) or text in ["/demo", "/test"]:
            send_demo_prediction(cid)
        elif any(k in text_lower for k in ["рейтинг", "топ", "rating", "инсайт"]) or text in ["/rating", "/top"]:
            send_telegram_message(cid, generate_daily_rating_message(), reply_markup=REPLY_KEYBOARD_MENU)
        elif any(k in text_lower for k in ["калькулятор", "валуя и банка"]) or text_lower.startswith(("/ev", "/bank")):
            if text_lower.startswith("/bank"):
                m_b = re.search(r"(\d+)", text)
                subs[cid]["bankroll"] = max(1000, int(m_b.group(1))) if m_b else 50000
                save_subscribers(subs)
                send_telegram_message(cid, f"💰 Банк обновлен: <b>{subs[cid]['bankroll']:,} ₽</b>".replace(",", " "), reply_markup=REPLY_KEYBOARD_MENU)
            else:
                nums = re.findall(r"\d+(?:[.,]\d+)?", text)
                odd_v = float(nums[0].replace(",", ".")) if len(nums) >= 1 else 1.88
                prob_v = float(nums[1].replace(",", ".")) if len(nums) >= 2 else 76.5
                send_telegram_message(cid, CommercialPackaging.calculate_custom_ev_and_kelly(odd_v, prob_v, float(subs[cid].get("bankroll", 50000))), reply_markup=REPLY_KEYBOARD_MENU)
        elif any(k in text_lower for k in ["тариф", "продаж", "купить", "vip"]) or text in ["/commercial", "/buy", "/plans", "/vip"]:
            send_commercial_plans(cid)
        elif text_lower.startswith(("/scout", "/player", "скаут ")):
            q_n = re.sub(r"^(/scout|/player|скаут)\s*", "", text, flags=re.IGNORECASE).strip() or "Гусев"
            send_telegram_message(cid, CommercialPackaging.format_player_scout_report(kb, model, q_n), reply_markup=REPLY_KEYBOARD_MENU)
        elif any(k in text_lower for k in ["совместный тест", "mixa_mk"]) or text in ["/cotest", "/sendstats"]:
            send_telegram_message(
                cid,
                f"📊 <b>СОВМЕСТНЫЙ ТЕСТ CLOUD 24/7 (@Mixa_MK)</b>\n"
                f"• Напишите 2 команды (напр. <code>Торпедо - СКА</code>) или <code>/stat Яшкин 4 броска кэф 1.88</code>.\n"
                f"• Расписание матчей (МСК): <code>/schedule</code>",
                reply_markup=REPLY_KEYBOARD_MENU
            )
        elif text_lower.startswith(("/stat ", "стат ")) or any(w in text_lower for w in ["брос", "кэф", "коэф", "вбрас", "блок", "итб"]):
            clean_st = re.sub(r"^(/stat|стат)\s+", "", text, flags=re.IGNORECASE).strip()
            rep_html, p_obj = CommercialPackaging.analyze_submitted_partner_stats(kb, model, clean_st, f"{fname} (@{uname})", float(subs[cid].get("bankroll", 50000)))
            png_p = os.path.join(BASE_DIR, f"flex_cotest_{cid}.png")
            CommercialPackaging.generate_flex_card_png(p_obj, png_p)
            send_telegram_photo(cid, png_p, caption=f"🎟 <b>ТЕСТ КУПОНА | {p_obj['predicted_outcome']}</b>")
            send_telegram_message(cid, rep_html, reply_markup=REPLY_KEYBOARD_MENU)
        else:
            # Передаем пожелания партнеров (Юрия / Михаила / Власлава) напрямую Директору Тиму в облачный брифинг
            if cid in (VLASLAV_ID, YURI_ID) or subs.get(cid, {}).get("role") == "partner_tester":
                push_to_director_tim(f"{fname} (@{uname})", "PARTNER_FEEDBACK", text)
                if cid != VLASLAV_ID:
                    send_telegram_message(VLASLAV_ID, f"💬 <b>Сообщение от {fname} (@{uname}) (передано Директору Тиму):</b>\n<i>«{text}»</i>")
                send_telegram_message(cid, "✅ <b>Принято и передано Директору Тиму для развития сервиса!</b>", reply_markup=REPLY_KEYBOARD_MENU)
            else:
                send_telegram_message(cid, "Используйте кнопки меню ниже или напишите 2 команды КХЛ (напр. <code>Спартак - Динамо</code>):", reply_markup=REPLY_KEYBOARD_MENU)

    elif "callback_query" in update:
        cb = update["callback_query"]
        cid = str(cb["from"]["id"])
        cb_data = cb.get("data", "")
        cb_u = cb["from"].get("username", "")
        try:
            tg_api("answerCallbackQuery", {"callback_query_id": cb["id"], "text": "Готово!"})
        except Exception:
            pass
        if cb_data == "buy_stars_day":
            send_stars_invoice(cid, "Day Pass — Сигналы вечера КХЛ", "Все S/A-сигналы и PNG-купоны на 24 часа.", "khl_day_150", 150)
        elif cb_data == "buy_stars_vip":
            send_stars_invoice(cid, "VIP Клуб КХЛ (30 дней)", "Полный безлимит на Live-сигналы, Flex-карты и AI-Скаут.", "khl_vip_1500", 1500)
        elif cb_data == "lead_whitelabel":
            push_to_director_tim(f"@{cb_u}", "B2B_WHITELABEL_LEAD", f"Запрос White-Label / B2B API от @{cb_u} (ID {cid})")
            send_telegram_message(VLASLAV_ID, f"🔥 <b>B2B ЛИД В ОБЛАКЕ:</b> @{cb_u} (ID {cid}) запросил White-Label!")
            send_telegram_message(cid, "✅ Заявка на White-Label / B2B API принята и передана администратору!", reply_markup=REPLY_KEYBOARD_MENU)
        elif cb_data == "show_schedule":
            send_telegram_message(cid, CommercialPackaging.format_upcoming_schedule_message(), reply_markup=REPLY_KEYBOARD_MENU)
        elif cb_data == "show_ev_calc":
            send_telegram_message(cid, CommercialPackaging.calculate_custom_ev_and_kelly(1.88, 76.5, 50000), reply_markup=REPLY_KEYBOARD_MENU)


def _background_polling_loop():
    """Если RENDER_EXTERNAL_URL не задан (локально или worker-режим), работает long-polling"""
    global LAST_UPDATE_ID
    print("🔄 [Cloud] Запущен фоновый polling Telegram...")
    while True:
        try:
            data = tg_api("getUpdates", {"offset": LAST_UPDATE_ID + 1, "timeout": 15}, timeout=20)
            for upd in data.get("result", []):
                LAST_UPDATE_ID = upd["update_id"]
                process_telegram_update(upd)
        except Exception as e:
            print(f"[Cloud] Polling pause: {e}")
            time.sleep(3)


@app.on_event("startup")
def on_startup():
    # Авто-регистрация Telegram Webhook на Render.com для мгновенного отклика 24/7
    if RENDER_EXTERNAL_URL:
        wh_url = f"{RENDER_EXTERNAL_URL}/telegram-webhook"
        try:
            res = tg_api("setWebhook", {"url": wh_url, "drop_pending_updates": False})
            print(f"✅ [Render Cloud] Telegram Webhook установлен: {wh_url} -> {res}")
        except Exception as e:
            print(f"⚠️ [Render Cloud] Ошибка setWebhook: {e}")
    else:
        t = threading.Thread(target=_background_polling_loop, daemon=True)
        t.start()


@app.get("/")
@app.get("/health")
def health():
    wr, brier, _ = model.compute_loss_and_metrics()
    return {
        "status": "online_24x7",
        "bot": f"@{BOT_USERNAME}",
        "mode": "webhook" if RENDER_EXTERNAL_URL else "polling",
        "boot_time": BOOT_TIME,
        "win_rate_pct": round(wr * 100, 2),
        "brier_score": brier,
        "subscribers": len(get_subscribers())
    }


@app.post("/telegram-webhook")
async def telegram_webhook(request: Request):
    update = await request.json()
    threading.Thread(target=process_telegram_update, args=(update,), daemon=True).start()
    return JSONResponse({"ok": True})


@app.get("/api/director/briefing")
def director_briefing():
    """Единая точка связи с Директором Тимом в Виртуальном Офисе (чтобы понимать, что делать дальше)"""
    rep = audit.run_comprehensive_audit()
    return {
        "service": f"Spikebot (@{BOT_USERNAME}) Cloud 24/7",
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "metrics": rep.get("summary", {}),
        "subscribers_count": len(get_subscribers()),
        "partners": [info.get("username") for _, info in get_partner_chat_ids()],
        "director_inbox": load_json(DIRECTOR_INBOX_FILE, [])[-20:],
        "co_testing_recent": load_json(CO_TESTING_LOG_FILE, [])[-10:]
    }
