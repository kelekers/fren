import json
import logging
import random
import re
from datetime import datetime, timezone, timedelta

from src.llm.router import LLMRouter
from src.memory.database import MemoryDB

logger = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))

MOODS = [
    "santai & cukup semangat",
    "agak mager dan ngantuk",
    "lagi lumayan fokus tapi gampang terdistraksi",
    "sedikit capek/demot sama kuliah tapi masih asik diajak ngobrol",
    "lagi good mood banget",
    "lagi gabut pengen cari makan enak atau nonton",
]

DAILY_AGENDAS = [
    "ada kelas pagi di kampus terus siangnya mau nugas di kafe sekitar DU",
    "lagi nyicil laporan praktikum & tubes TI sambil ngopi di kosan",
    "ada rapat kepanitiaan/himpunan sore nanti, paginya santai dulu",
    "hari ini jadwal agak kosong, rencana mau beres-beres kosan atau cari makan enak",
    "habis begadang ngerjain tugas semalam, hari ini niatnya mode hemat energi",
    "lagi persiapan kuis minggu ini, agak pusing tapi pengen jajan biar waras",
]

# Filter kata kunci cepat agar tidak memanggil LLM untuk setiap chat biasa
AGENDA_KEYWORDS = [
    "nanti", "ntar", "besok", "bsok", "lusa", "sore", "malem", "malam", "pagi",
    "siang", "jam ", "rapat", "kuis", "uts", "uas", "presentasi", "demo",
    "interview", "wawancara", "lomba", "deadline", "dl ", "otw", "mau ke", "pergi",
]

TRIGGER_EXTRACTOR_PROMPT = """
Kamu adalah sistem pendeteksi jadwal/agenda dari chat user.
Baca pesan user. Jika user menyebutkan rencana, agenda, atau kegiatan yang akan terjadi dalam 1 hingga 48 jam ke depan (seperti rapat, kuis, ujian, demo, interview, pergi, dll), keluarkan HANYA JSON valid:
{
  "has_event": true,
  "event_desc": "deskripsi singkat kegiatannya (misal: rapat himpunan / kuis pagi / demo tubes)",
  "delay_hours": 3.5
}
Aturan delay_hours: perkirakan berapa jam dari SEKARANG sampai kegiatan itu kemungkinan SELESAI agar Fren bisa menanyakan kelanjutannya (misal: "nanti sore rapat" saat sekarang siang -> delay_hours sekitar 4-5 jam; "besok pagi kuis" -> sekitar 14-18 jam). Minimal 1.0, maksimal 48.0.
Jika TIDAK ada rencana/agenda masa depan yang jelas, keluarkan:
{"has_event": false}
""".strip()


def get_or_create_daily_state(db: MemoryDB) -> dict:
    today = datetime.now(WIB).strftime("%Y-%m-%d")
    state = db.get_daily_state(today)
    if state:
        return state

    mood = random.choice(MOODS)
    battery = random.randint(25, 95)
    agenda = random.choice(DAILY_AGENDAS)
    db.save_daily_state(today, mood, battery, agenda)
    logger.info(f"Daily state baru dibuat ({today}): mood='{mood}', battery={battery}%")
    return {"date": today, "mood": mood, "social_battery": battery, "daily_agenda": agenda}


async def extract_future_trigger(llm_router: LLMRouter, db: MemoryDB, user_text: str):
    """Mendeteksi agenda masa depan dari chat user di background."""
    lower_text = user_text.lower()
    if not any(kw in lower_text for kw in AGENDA_KEYWORDS):
        return

    now = datetime.now(WIB)
    now_str = now.strftime("%A, %Y-%m-%d %H:%M WIB")

    raw, provider = await llm_router.generate_raw(
        system_prompt=TRIGGER_EXTRACTOR_PROMPT,
        user_message=f"Waktu sekarang: {now_str}\nPesan user: {user_text}",
        temperature=0.1,
        max_tokens=150,
    )

    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return

    try:
        data = json.loads(match.group(0))
        if not data.get("has_event"):
            return

        event_desc = str(data.get("event_desc", "")).strip()
        delay_hours = float(data.get("delay_hours", 3.0))
        delay_hours = max(1.0, min(48.0, delay_hours))

        if event_desc:
            trigger_time = (now + timedelta(hours=delay_hours)).isoformat()
            db.add_future_trigger(event_desc, trigger_time)
            logger.info(f"Future trigger tersimpan ({provider}): '{event_desc}' dalam {delay_hours} jam.")
    except Exception as e:
        logger.warning(f"Gagal memproses future trigger: {e}")
