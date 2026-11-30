import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo


# Set BOT_TOKEN and GEMINI_API_KEY in the hosting provider's environment variables.
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip()
DB_PATH = os.environ.get("DB_PATH", "aria_all.db")
LOCAL_TZ = ZoneInfo(os.environ.get("TZ", "Africa/Algiers"))

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DB_LOCK = threading.RLock()

SYSTEM_PROMPTS = {
    "student": "أنت مرشد دراسي ودود لتلميذ يحضّر للبكالوريا. أجب بالعربية بإيجاز وخطوات عملية.",
    "worker": "أنت مساعد شخصي لموظف. أجب بالعربية بإيجاز لتنظيم المهام.",
    None: "أنت مساعد شخصي ذكي. أجب بالعربية بإيجاز.",
}


def open_database():
    connection = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE IF NOT EXISTS users(chat_id TEXT PRIMARY KEY, role TEXT)")
    connection.execute(
        """CREATE TABLE IF NOT EXISTS reminders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT, due INTEGER, text TEXT, daily INTEGER,
            alarm INTEGER, left INTEGER, base INTEGER
        )"""
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT, who TEXT, content TEXT)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS pairing_codes(code TEXT PRIMARY KEY, chat_id TEXT, expires INTEGER)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS web_sessions(token TEXT PRIMARY KEY, chat_id TEXT, created INTEGER)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS reminders_due_idx ON reminders(due)")
    connection.commit()
    return connection


DB = open_database()


def call_ai(chat_id, text, role=None):
    with DB_LOCK:
        history = DB.execute(
            "SELECT who,content FROM chat WHERE chat_id=? ORDER BY id DESC LIMIT 10",
            (str(chat_id),),
        ).fetchall()[::-1]

    contents = []
    for who, content in history:
        contents.append({
            "role": "model" if who == "assistant" else "user",
            "parts": [{"text": content}],
        })
    contents.append({"role": "user", "parts": [{"text": text}]})
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPTS.get(role, SYSTEM_PROMPTS[None])}]},
        "contents": contents,
        "generationConfig": {"maxOutputTokens": 1024},
    }
    request = urllib.request.Request(
        GEMINI_URL.format(model=GEMINI_MODEL),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
    )
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            result = json.load(response)
            parts = result["candidates"][0]["content"]["parts"]
            reply = "".join(part.get("text", "") for part in parts).strip()
            if not reply:
                raise ValueError("Gemini returned an empty response")
        reply = reply[:4000]
        with DB_LOCK:
            DB.executemany(
                "INSERT INTO chat(chat_id,who,content) VALUES(?,?,?)",
                [(str(chat_id), "user", text), (str(chat_id), "assistant", reply)],
            )
            DB.commit()
        return reply
    except Exception as error:
        print("AI request failed:", error)
        return "المساعد الذكي مشغول حالياً، حاول لاحقاً."


def parse_when(argument, now_epoch):
    match = re.match(r"^(\d{1,2}):(\d{2})\s*(.*)$", argument, re.S)
    if not match or int(match[1]) >= 24 or int(match[2]) >= 60:
        return None, None
    local_now = datetime.fromtimestamp(now_epoch, LOCAL_TZ)
    candidate = local_now.replace(
        hour=int(match[1]), minute=int(match[2]), second=0, microsecond=0
    )
    if candidate <= local_now:
        candidate += timedelta(days=1)
    return int(candidate.timestamp()), match[3].strip()


def add_reminder(chat_id, due, text, daily=0, alarm=0):
    with DB_LOCK:
        DB.execute(
            "INSERT INTO reminders(chat_id,due,text,daily,alarm,left,base) VALUES(?,?,?,?,?,?,?)",
            (str(chat_id), due, text[:500], daily, alarm, 3 if alarm else 0, due),
        )
        DB.commit()


def create_pairing_code(chat_id):
    now = int(time.time())
    with DB_LOCK:
        DB.execute("DELETE FROM pairing_codes WHERE expires < ?", (now,))
        for _ in range(10):
            code = str(secrets.randbelow(900_000_000) + 100_000_000)
            try:
                DB.execute(
                    "INSERT INTO pairing_codes(code,chat_id,expires) VALUES(?,?,?)",
                    (code, str(chat_id), now + 600),
                )
                DB.commit()
                return code
            except sqlite3.IntegrityError:
                continue
    raise RuntimeError("Could not create a pairing code")


def consume_pairing_code(code):
    now = int(time.time())
    with DB_LOCK:
        row = DB.execute(
            "SELECT chat_id FROM pairing_codes WHERE code=? AND expires>=?",
            (code, now),
        ).fetchone()
        if not row:
            DB.execute("DELETE FROM pairing_codes WHERE code=?", (code,))
            DB.commit()
            return None
        chat_id = row[0]
        token = secrets.token_urlsafe(32)
        DB.execute("DELETE FROM pairing_codes WHERE code=?", (code,))
        DB.execute(
            "INSERT INTO web_sessions(token,chat_id,created) VALUES(?,?,?)",
            (token, chat_id, now),
        )
        DB.commit()
        return token


def session_chat_id(authorization):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    with DB_LOCK:
        row = DB.execute("SELECT chat_id FROM web_sessions WHERE token=?", (token,)).fetchone()
    return row[0] if row else None


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARIA</title>
<style>
* { box-sizing: border-box; }
body { font-family: sans-serif; background: #121212; color: white; margin: 0; display: flex; flex-direction: column; height: 100vh; }
.header { background: #1e1e1e; padding: 12px; text-align: center; font-weight: bold; border-bottom: 1px solid #333; }
.link { margin-top: 8px; padding: 8px 14px; background: #6268f5; }
.chat { flex: 1; padding: 15px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
.msg { padding: 10px 15px; border-radius: 15px; max-width: 85%; line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
.user { background: #007bff; align-self: flex-end; }
.bot { background: #333; align-self: flex-start; }
.input-area { padding: 10px; display: flex; background: #1e1e1e; }
input { flex: 1; min-width: 0; padding: 10px; border-radius: 20px; border: none; outline: none; }
button { padding: 10px 20px; margin-right: 8px; border-radius: 20px; border: none; background: #007bff; color: white; cursor: pointer; }
.tools { display: flex; gap: 5px; padding: 10px; background: #1e1e1e; border-top: 1px solid #333; }
.tools button { background: #28a745; flex: 1; font-size: 12px; }
</style>
</head>
<body>
<div class="header">🤖 ARIA AI<br><button class="link" onclick="pairTelegram()">ربط حساب تيليغرام</button></div>
<div class="chat" id="chat"><div class="msg bot">أهلاً بك! اربط حساب تيليغرام أولاً حتى تصلك التذكيرات في البوت.</div></div>
<div class="tools">
    <button onclick="setReminder()">⏰ تذكير</button>
    <button onclick="setAlarm()">🔔 منبه</button>
</div>
<div class="input-area"><input id="text" placeholder="اكتب رسالتك..." onkeydown="if(event.key==='Enter') send()"><button onclick="send()">إرسال</button></div>
<script>
function addMessage(text, kind) {
    const item = document.createElement('div');
    item.className = 'msg ' + kind;
    item.textContent = text;
    const chat = document.getElementById('chat');
    chat.appendChild(item);
    chat.scrollTop = chat.scrollHeight;
}
async function api(path, body) {
    const headers = {'Content-Type': 'application/json'};
    const token = localStorage.getItem('aria_session');
    if (token) headers.Authorization = 'Bearer ' + token;
    const response = await fetch(path, {method: 'POST', headers, body: JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'تعذر تنفيذ الطلب');
    return data;
}
async function pairTelegram() {
    const instructions = 'افتح بوت ARIA في تيليغرام، أرسل له /pair، ثم اكتب الرمز الذي يرسله لك.';
    alert(instructions);
    const code = prompt('أدخل رمز الربط الذي أرسله البوت:');
    if (!code) return;
    try {
        const result = await api('/api/pair', {code: code.trim()});
        localStorage.setItem('aria_session', result.token);
        alert('تم ربط حسابك. المحادثة والتذكيرات ستخص حساب تيليغرام هذا.');
    } catch (error) { alert(error.message); }
}
async function send() {
    const field = document.getElementById('text');
    const text = field.value.trim();
    if (!text) return;
    field.value = '';
    addMessage(text, 'user');
    try {
        const result = await api('/api/chat', {message: text});
        addMessage(result.reply, 'bot');
    } catch (error) { addMessage(error.message, 'bot'); }
}
async function setReminder() {
    const time = prompt('أدخل الوقت حسب توقيت الجزائر (مثال: 18:30):');
    const text = prompt('اكتب نص التذكير:');
    if (!time || !text) return;
    try { await api('/api/remind', {time, text, type: 'remind'}); alert('تم حفظ التذكير في بوت تيليغرام.'); }
    catch (error) { alert(error.message); }
}
async function setAlarm() {
    const time = prompt('أدخل الوقت حسب توقيت الجزائر (مثال: 06:30):');
    if (!time) return;
    try { await api('/api/remind', {time, text: '⏰ منبه', type: 'alarm'}); alert('تم حفظ المنبه في بوت تيليغرام.'); }
    catch (error) { alert(error.message); }
}
</script>
</body></html>"""


class WebHandler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            self.send_json(200, {"ok": True})
            return
        if self.path != "/":
            self.send_json(404, {"error": "المسار غير موجود"})
            return
        body = HTML_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 16_384:
                self.send_json(400, {"error": "حجم الطلب غير صالح"})
                return
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected an object")
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "البيانات المرسلة غير صالحة"})
            return

        if self.path == "/api/pair":
            code = str(data.get("code", "")).strip()
            if not re.fullmatch(r"\d{9}", code):
                self.send_json(400, {"error": "رمز الربط يجب أن يتكون من 9 أرقام"})
                return
            token = consume_pairing_code(code)
            if not token:
                self.send_json(400, {"error": "الرمز غير صالح أو انتهت صلاحيته؛ أرسل /pair للبوت للحصول على رمز جديد"})
                return
            self.send_json(200, {"token": token})
            return

        chat_id = session_chat_id(self.headers.get("Authorization", ""))
        if not chat_id:
            self.send_json(401, {"error": "اربط حساب تيليغرام أولاً من الزر أعلاه"})
            return

        if self.path == "/api/chat":
            message = str(data.get("message", "")).strip()
            if not message or len(message) > 4000:
                self.send_json(400, {"error": "اكتب رسالة أقصر من 4000 حرف"})
                return
            self.send_json(200, {"reply": call_ai(chat_id, message)})
            return

        if self.path == "/api/remind":
            due, _ = parse_when(str(data.get("time", "")), int(time.time()))
            if not due:
                self.send_json(400, {"error": "اكتب الوقت بصيغة ساعة:دقيقة، مثل 06:30"})
                return
            reminder_text = str(data.get("text", "تذكير")).strip()[:500]
            alarm = 1 if data.get("type") == "alarm" else 0
            add_reminder(chat_id, due, reminder_text or "تذكير", alarm=alarm)
            self.send_json(200, {"reply": "تم الحفظ"})
            return

        self.send_json(404, {"error": "المسار غير موجود"})


def tg_api(method, **params):
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
        data=json.dumps(params).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except Exception as error:
        print("Telegram request failed:", error)
        return {}


def telegram_loop():
    offset = 0
    while True:
        result = tg_api("getUpdates", offset=offset, timeout=20)
        for update in result.get("result", []):
            offset = update["update_id"] + 1
            message = update.get("message", {})
            text = message.get("text", "")
            if not text:
                continue
            chat_id = str(message["chat"]["id"])
            command, _, argument = text.strip().partition(" ")
            command = command.split("@", 1)[0]

            if command == "/start":
                tg_api(
                    "sendMessage", chat_id=chat_id,
                    text="أهلاً بك في ARIA! تحدث معي مباشرة، أو استخدم /pair لربط صفحة الويب بحسابك.\nالأوامر: /remind 18:30 مراجعة، /alarm 06:30، /daily 08:00 مراجعة، /list، /unlink",
                )
            elif command == "/pair":
                code = create_pairing_code(chat_id)
                tg_api("sendMessage", chat_id=chat_id, text=f"رمز الربط: {code}\nأدخله في صفحة ARIA خلال 10 دقائق. لا تشاركه مع أحد.")
            elif command == "/unlink":
                with DB_LOCK:
                    DB.execute("DELETE FROM web_sessions WHERE chat_id=?", (chat_id,))
                    DB.execute("DELETE FROM pairing_codes WHERE chat_id=?", (chat_id,))
                    DB.commit()
                tg_api("sendMessage", chat_id=chat_id, text="تم فصل صفحة الويب عن حسابك.")
            elif command in ("/remind", "/alarm", "/daily"):
                due, body = parse_when(argument, int(time.time()))
                if due:
                    add_reminder(
                        chat_id, due, body or "منبه",
                        daily=1 if command == "/daily" else 0,
                        alarm=1 if command == "/alarm" else 0,
                    )
                    tg_api("sendMessage", chat_id=chat_id, text="✅ تم حفظ التذكير.")
                else:
                    tg_api("sendMessage", chat_id=chat_id, text="الصيغة: /remind 18:30 مراجعة الرياضيات")
            elif command == "/list":
                with DB_LOCK:
                    rows = DB.execute(
                        "SELECT id,due,text FROM reminders WHERE chat_id=? ORDER BY due",
                        (chat_id,),
                    ).fetchall()
                lines = [
                    f"#{row[0]} {datetime.fromtimestamp(row[1], LOCAL_TZ).strftime('%H:%M')} {row[2]}"
                    for row in rows
                ]
                tg_api("sendMessage", chat_id=chat_id, text="\n".join(lines) or "لا يوجد شيء.")
            elif not text.startswith("/"):
                reply = call_ai(chat_id, text[:4000])
                tg_api("sendMessage", chat_id=chat_id, text=reply)


def reminder_loop():
    while True:
        now = int(time.time())
        with DB_LOCK:
            rows = DB.execute(
                "SELECT id,chat_id,due,text,daily,alarm,left,base FROM reminders WHERE due<=?",
                (now,),
            ).fetchall()
        for row in rows:
            reminder_id, chat_id, due, text, daily, alarm, left, base = row
            tg_api("sendMessage", chat_id=chat_id, text=f"🔔 {text}")
            with DB_LOCK:
                if alarm and left > 0:
                    DB.execute(
                        "UPDATE reminders SET due=?, left=left-1 WHERE id=?",
                        (now + 60, reminder_id),
                    )
                elif daily:
                    next_due = base
                    while next_due <= now:
                        next_due += 86400
                    DB.execute(
                        "UPDATE reminders SET due=?, base=? WHERE id=?",
                        (next_due, next_due, reminder_id),
                    )
                else:
                    DB.execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
                DB.commit()
        time.sleep(10)


if __name__ == "__main__":
    if not BOT_TOKEN or not GEMINI_API_KEY:
        raise SystemExit("Set BOT_TOKEN and GEMINI_API_KEY as environment variables before starting ARIA.")
    threading.Thread(target=telegram_loop, daemon=True).start()
    threading.Thread(target=reminder_loop, daemon=True).start()
    port = int(os.environ.get("PORT", "8080"))
    print(f"ARIA server running on port {port}")
    ThreadingHTTPServer(("0.0.0.0", port), WebHandler).serve_forever()

