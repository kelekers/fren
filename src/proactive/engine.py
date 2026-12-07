import asyncio
import logging
import random
import re
from datetime import datetime, timezone, timedelta
from telegram import Bot, ReactionTypeEmoji
from telegram.constants import ChatAction

from src.llm.router import LLMRouter
from src.llm.style_rag import StyleRAG
from src.memory.database import MemoryDB
from src.memory.rag import EpisodicRAG
from src.proactive.humanizer import (
    inject_smart_typo,
    is_closing_message,
    pick_reaction_emoji,
)
from src.proactive.state import get_or_create_daily_state, extract_future_trigger

logger = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))

HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN_ID = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]

ACTIVITIES = [
    "lagi santai rebahan sambil scroll HP",
    "baru selesai makan",
    "lagi ngerjain tugas di laptop",
    "lagi dengerin musik",
    "baru habis mandi",
    "lagi bengong liat cuaca Bandung di luar",
    "lagi ngemil",
]

TOPIC_SEEDS = [
    "cerita singkat soal kegiatanmu hari ini sesuai agenda harianmu",
    "bahas makanan atau minuman yang lagi kepikiran",
    "lempar pertanyaan random ringan tentang keseharian",
    "sambat dikit hal receh yang baru aja kepikiran",
    "tanya kabar atau gimana harinya sejauh ini",
]


def format_waktu_id(dt: datetime) -> str:
    hari = HARI_ID[dt.weekday()]
    bulan = BULAN_ID[dt.month]
    jenis_hari = "akhir pekan/weekend" if dt.weekday() >= 5 else "hari kerja/kuliah"
    return f"{hari}, {dt.day} {bulan} {dt.year} pukul {dt.strftime('%H:%M')} WIB ({jenis_hari})"


def split_into_bubbles(text: str, battery: int = 60) -> list[str]:
    """Pecah balasan secara natural (1-4 bubble tergantung isi & social battery)."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]

    # Tentukan batas bubble dinamis
    if battery < 40:
        max_b = random.choice([1, 2])
    elif battery > 75:
        max_b = random.choice([2, 3, 4])
    else:
        max_b = random.choice([1, 2, 3])

    if len(lines) >= 2:
        if max_b == 1 and len(" ".join(lines)) < 85:
            return [" ".join(lines)]
        return lines[:max_b]

    single = text.strip()
    if max_b >= 2 and len(single) > 95:
        sentences = re.split(r"(?<=[.!?])\s+", single)
        if len(sentences) >= 2:
            mid = len(sentences) // 2
            return [" ".join(sentences[:mid]), " ".join(sentences[mid:])][:max_b]

    return [single]


class ProactiveEngine:
    def __init__(self, llm_router: LLMRouter, db: MemoryDB, rag: EpisodicRAG):
        self.llm_router = llm_router
        self.db = db
        self.rag = rag
        self.style_rag = StyleRAG(rag)

        self.realistic_delay: bool = True
        self.pending_messages: list[str] = []
        self.last_user_message_id: int | None = None
        self.pending_since: datetime | None = None
        self.reply_task: asyncio.Task | None = None
        self.last_bot_reply_at: datetime | None = None

    def _build_state_note(self) -> tuple[str, int]:
        state = get_or_create_daily_state(self.db)
        battery = state["social_battery"]
        if battery < 40:
            energy_hint = "Social battery kamu lagi rendah, balas singkat saja (1-2 baris pendek)."
        elif battery > 75:
            energy_hint = "Social battery kamu lagi tinggi, kamu lagi semangat dan ekspresif."
        else:
            energy_hint = "Social battery kamu normal, santai aja (1-2 baris pendek sudah cukup kalau topiknya ringan)."

        note = (
            f"Kondisi internal kamu hari ini:\n"
            f"- Mood: {state['mood']}\n"
            f"- Social Battery: {battery}% ({energy_hint})\n"
            f"- Agenda harianmu: {state['daily_agenda']}"
        )
        return note, battery

    def _calculate_delay_seconds(self) -> tuple[float, str]:
        if not self.realistic_delay:
            return random.uniform(2.0, 4.0), "lagi pegang HP"

        now = datetime.now(WIB)

        if self.last_bot_reply_at and (now - self.last_bot_reply_at).total_seconds() < 180:
            return random.uniform(4.0, 15.0), "lagi fokus chat sama kamu"

        if now.hour < 6 or (now.hour == 6 and now.minute < 30):
            if random.random() < 0.7:
                return random.uniform(1800, 7200), "tadi sempat ketiduran"
            return random.uniform(20, 90), "belum tidur, masih melek"

        roll = random.random()
        if roll < 0.55:
            return random.uniform(10.0, 45.0), "lagi pegang HP"
        elif roll < 0.85:
            return random.uniform(180.0, 900.0), random.choice(ACTIVITIES)
        else:
            return random.uniform(1200.0, 3600.0), f"tadi agak sibuk, {random.choice(ACTIVITIES)}"

    async def _react_to_message(self, bot: Bot, chat_id: int, message_id: int | None, emoji: str):
        if not message_id:
            return
        try:
            await bot.set_message_reaction(
                chat_id=chat_id,
                message_id=message_id,
                reaction=[ReactionTypeEmoji(emoji)],
            )
            logger.info(f"Reaksi {emoji} dikirim ke pesan #{message_id}")
        except Exception as e:
            logger.warning(f"Gagal mengirim reaksi emoji: {e}")

    async def send_human_bubbles(self, bot: Bot, chat_id: int, text: str, battery: int = 60):
        bubbles = split_into_bubbles(text, battery=battery)
        bubbles = inject_smart_typo(bubbles, chance=0.07)

        for i, bubble in enumerate(bubbles):
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            typing_sec = min(3.8, max(1.2, len(bubble) * 0.04))
            await asyncio.sleep(typing_sec)
            await bot.send_message(chat_id=chat_id, text=bubble)
            if i < len(bubbles) - 1:
                await asyncio.sleep(random.uniform(0.4, 1.1))

    async def queue_user_message(self, bot: Bot, chat_id: int, user_text: str, message_id: int | None = None):
        self.pending_messages.append(user_text)
        if message_id:
            self.last_user_message_id = message_id
        if not self.pending_since:
            self.pending_since = datetime.now(WIB)

        if self.reply_task and not self.reply_task.done():
            logger.info(f"Pesan ditambahkan ke batch (total pending: {len(self.pending_messages)}).")
            return

        delay_sec, activity_reason = self._calculate_delay_seconds()
        logger.info(f"Menjadwalkan balasan dalam {delay_sec:.1f} detik ({activity_reason}).")
        self.reply_task = asyncio.create_task(
            self._delayed_reply(bot, chat_id, delay_sec, activity_reason)
        )

    def reschedule_fast_if_pending(self, bot: Bot, chat_id: int):
        if not self.realistic_delay and self.pending_messages and self.reply_task and not self.reply_task.done():
            self.reply_task.cancel()
            logger.info("Timer lama dibatalkan karena pindah ke mode CEPAT, menjadwalkan ulang 2 detik...")
            self.reply_task = asyncio.create_task(
                self._delayed_reply(bot, chat_id, 2.0, "lagi pegang HP")
            )

    def reset_runtime_state(self):
        if self.reply_task and not self.reply_task.done():
            self.reply_task.cancel()
        self.pending_messages.clear()
        self.pending_since = None
        self.last_user_message_id = None
        self.last_bot_reply_at = None

    async def _delayed_reply(self, bot: Bot, chat_id: int, delay_sec: float, activity_reason: str):
        try:
            await asyncio.sleep(delay_sec)

            if not self.pending_messages:
                return
            combined_user_text = "\n".join(self.pending_messages)
            target_msg_id = self.last_user_message_id
            waited_minutes = int((datetime.now(WIB) - self.pending_since).total_seconds() // 60) if self.pending_since else 0

            self.pending_messages.clear()
            self.pending_since = None

            reaction = pick_reaction_emoji(combined_user_text)
            if reaction:
                if is_closing_message(combined_user_text) and random.random() < 0.35:
                    await self._react_to_message(bot, chat_id, target_msg_id, reaction)
                    self.db.add_message("user", combined_user_text)
                    self.last_bot_reply_at = datetime.now(WIB)
                    return
                if random.random() < 0.25:
                    await self._react_to_message(bot, chat_id, target_msg_id, reaction)

            recent_history = self.db.get_recent_messages(limit=30)

            retrieved_episodes, style_block = await asyncio.gather(
                self.rag.retrieve_relevant(combined_user_text, top_k=3),
                self.style_rag.retrieve_examples(combined_user_text, top_k=3, pool_size=8),
            )

            memory_context = self.db.build_memory_context(retrieved_episodes=retrieved_episodes)
            now_str = format_waktu_id(datetime.now(WIB))
            state_note, battery = self._build_state_note()
            time_note = f"Waktu sekarang: {now_str}. Aktivitas barusan: {activity_reason}."
            if waited_minutes >= 5:
                time_note += f" Kamu baru sempat balas setelah {waited_minutes} menit (boleh sesekali sebut santai kalau baru buka HP, tidak wajib tiap kali)."

            parts = [p for p in [memory_context, state_note, time_note, style_block] if p]
            full_context = "\n\n".join(parts)

            reply_text, provider_used = await self.llm_router.generate_reply(
                user_message=combined_user_text,
                history=recent_history,
                memory_context=full_context,
            )
            logger.info(f"Replied via {provider_used} (RAG hits: {len(retrieved_episodes)}, delay: {delay_sec:.0f}s)")

            await self.send_human_bubbles(bot, chat_id, reply_text, battery=battery)
            self.last_bot_reply_at = datetime.now(WIB)

            self.db.add_message("user", combined_user_text)
            self.db.add_message("assistant", reply_text)

            asyncio.create_task(self.rag.store_exchange(combined_user_text, reply_text))
            asyncio.create_task(extract_future_trigger(self.llm_router, self.db, combined_user_text))

        except Exception as e:
            logger.error(f"Error saat memproses delayed reply: {e}")

    async def check_future_triggers(self, bot: Bot, chat_id: int):
        if chat_id == 0 or self.pending_messages:
            return

        now_iso = datetime.now(WIB).isoformat()
        due_list = self.db.get_due_triggers(now_iso)
        if not due_list:
            return

        for item in due_list:
            self.db.mark_trigger_done(item["id"])
            event_desc = item["event_desc"]

            recent_history = self.db.get_recent_messages(limit=15)
            state_note, battery = self._build_state_note()
            memory_context = f"{self.db.build_memory_context()}\n\n{state_note}".strip()

            hidden_prompt = (
                f"[INSTRUKSI INTERNAL - JANGAN DIBALAS SEBAGAI AI]\n"
                f"Sebelumnya user sempat bilang ada agenda: '{event_desc}'. Sekarang kemungkinan kegiatannya sudah selesai.\n"
                f"Kirim 1 pesan singkat dan santai untuk menanyakan gimana kelanjutan/hasilnya tadi.\n"
                f"Tulis langsung pesan chat-nya dengan gaya khas kamu."
            )

            reply_text, provider_used = await self.llm_router.generate_reply(
                user_message=hidden_prompt,
                history=recent_history,
                memory_context=memory_context,
            )

            if provider_used.startswith("None"):
                continue

            logger.info(f"Future trigger '{event_desc}' terkirim via {provider_used}")
            await self.send_human_bubbles(bot, chat_id, reply_text, battery=battery)
            self.last_bot_reply_at = datetime.now(WIB)
            self.db.add_message("assistant", reply_text)
            break

    async def trigger_proactive(self, bot: Bot, chat_id: int, force: bool = False):
        if chat_id == 0 or self.pending_messages:
            return

        now = datetime.now(WIB)

        if not force:
            if now.hour < 8 or (now.hour == 22 and now.minute > 30) or now.hour >= 23:
                return

            last_msg = self.db.get_last_message_info()
            if not last_msg:
                return

            last_time = datetime.fromisoformat(last_msg["created_at"])
            silence_hours = (now - last_time).total_seconds() / 3600.0

            if last_msg["role"] == "assistant" and silence_hours < 10.0:
                return

            if silence_hours < 3.0:
                return
            elif silence_hours < 8.0:
                chance = 0.25
            elif silence_hours < 24.0:
                chance = 0.45
            else:
                chance = 0.20

            if random.random() > chance:
                logger.info(f"Heartbeat skip (sepi {silence_hours:.1f} jam, tidak kena probabilitas).")
                return

        recent_history = self.db.get_recent_messages(limit=15)
        state_note, battery = self._build_state_note()
        memory_context = f"{self.db.build_memory_context()}\n\n{state_note}".strip()
        now_str = format_waktu_id(now)
        activity = random.choice(ACTIVITIES)
        topic = random.choice(TOPIC_SEEDS)

        hidden_prompt = (
            f"[INSTRUKSI INTERNAL - JANGAN DIBALAS SEBAGAI AI]\n"
            f"Sekarang {now_str}. Kamu {activity} dan tiba-tiba kepikiran user.\n"
            f"Kirim 1 pesan singkat untuk memulai obrolan duluan dengan user.\n"
            f"Gunakan ide topik ini: {topic}.\n"
            f"Tulis langsung pesan chat-nya dengan gaya santai khas kamu."
        )

        reply_text, provider_used = await self.llm_router.generate_reply(
            user_message=hidden_prompt,
            history=recent_history,
            memory_context=memory_context,
        )

        if provider_used.startswith("None"):
            return

        logger.info(f"Proactive message terkirim via {provider_used}")
        await self.send_human_bubbles(bot, chat_id, reply_text, battery=battery)
        self.last_bot_reply_at = datetime.now(WIB)
        self.db.add_message("assistant", reply_text)
