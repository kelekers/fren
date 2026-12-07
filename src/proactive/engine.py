import asyncio
import logging
import random
import re
from datetime import datetime, timezone, timedelta
from telegram import Bot
from telegram.constants import ChatAction

from src.llm.router import LLMRouter
from src.memory.database import MemoryDB
from src.memory.rag import EpisodicRAG

logger = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))

ACTIVITIES = [
    "lagi santai rebahan sambil scroll HP",
    "baru selesai makan",
    "lagi ngerjain sesuatu di laptop",
    "lagi dengerin musik",
    "baru habis mandi",
    "lagi bengong liat cuaca di luar",
    "lagi ngemil",
]

TOPIC_SEEDS = [
    "tanya lagi ngapain sekarang dengan santai",
    "bahas makanan atau minuman yang lagi kepikiran",
    "lempar pertanyaan random ringan tentang keseharian",
    "cerita singkat hal receh yang baru aja kepikiran",
    "tanya kabar atau gimana harinya sejauh ini",
]


def split_into_bubbles(text: str) -> list[str]:
    """Memecah balasan menjadi 1-3 bubble pendek agar terasa seperti chat asli."""
    # Pecah berdasarkan baris baru dulu
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if len(lines) >= 2:
        return lines[:3]

    # Jika 1 paragraf panjang (> 90 karakter), pecah berdasarkan akhir kalimat
    if len(text) > 90:
        sentences = re.split(r"(?<=[.!?])\s+", text.strip())
        if len(sentences) >= 2:
            mid = len(sentences) // 2
            return [" ".join(sentences[:mid]), " ".join(sentences[mid:])]

    return [text.strip()]


class ProactiveEngine:
    def __init__(self, llm_router: LLMRouter, db: MemoryDB, rag: EpisodicRAG):
        self.llm_router = llm_router
        self.db = db
        self.rag = rag

        self.realistic_delay: bool = True  # Bisa di-toggle lewat /mode
        self.pending_messages: list[str] = []
        self.pending_since: datetime | None = None
        self.reply_task: asyncio.Task | None = None
        self.last_bot_reply_at: datetime | None = None

    def _calculate_delay_seconds(self) -> tuple[float, str]:
        """Menghitung jeda balasan dinamis beserta alasan aktivitasnya."""
        if not self.realistic_delay:
            return random.uniform(2.0, 4.0), "lagi pegang HP"

        now = datetime.now(WIB)

        # Jika baru saja balas < 3 menit lalu -> mode ngobrol intens (cepat)
        if self.last_bot_reply_at and (now - self.last_bot_reply_at).total_seconds() < 180:
            return random.uniform(4.0, 15.0), "lagi fokus chat sama kamu"

        # Jam tidur (00:00 - 06:30 WIB)
        if now.hour < 6 or (now.hour == 6 and now.minute < 30):
            if random.random() < 0.7:
                return random.uniform(1800, 7200), "tadi sempat ketiduran"
            return random.uniform(20, 90), "belum tidur, masih melek"

        # Jam normal: distribusi probabilistik
        roll = random.random()
        if roll < 0.55:
            return random.uniform(10.0, 45.0), "lagi pegang HP"
        elif roll < 0.85:
            return random.uniform(180.0, 900.0), random.choice(ACTIVITIES)  # 3 - 15 menit
        else:
            return random.uniform(1200.0, 3600.0), f"tadi agak sibuk, {random.choice(ACTIVITIES)}"  # 20 - 60 menit

    async def send_human_bubbles(self, bot: Bot, chat_id: int, text: str):
        bubbles = split_into_bubbles(text)
        for i, bubble in enumerate(bubbles):
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
            # Simulasi durasi mengetik berdasarkan panjang teks (1.5 - 4 detik)
            typing_sec = min(4.0, max(1.5, len(bubble) * 0.04))
            await asyncio.sleep(typing_sec)
            await bot.send_message(chat_id=chat_id, text=bubble)
            if i < len(bubbles) - 1:
                await asyncio.sleep(random.uniform(0.5, 1.2))

    async def queue_user_message(self, bot: Bot, chat_id: int, user_text: str):
        """Menampung pesan user (batching) dan menjadwalkan balasan."""
        self.pending_messages.append(user_text)
        if not self.pending_since:
            self.pending_since = datetime.now(WIB)

        # Jika sudah ada timer balasan berjalan, biarkan pesan menumpuk di batch
        if self.reply_task and not self.reply_task.done():
            logger.info(f"Pesan ditambahkan ke batch (total pending: {len(self.pending_messages)}).")
            return

        delay_sec, activity_reason = self._calculate_delay_seconds()
        logger.info(f"Menjadwalkan balasan dalam {delay_sec:.1f} detik ({activity_reason}).")
        self.reply_task = asyncio.create_task(
            self._delayed_reply(bot, chat_id, delay_sec, activity_reason)
        )

    async def _delayed_reply(self, bot: Bot, chat_id: int, delay_sec: float, activity_reason: str):
        try:
            await asyncio.sleep(delay_sec)

            # Ambil semua pesan yang menumpuk selama jeda
            if not self.pending_messages:
                return
            combined_user_text = "\n".join(self.pending_messages)
            waited_minutes = int((datetime.now(WIB) - self.pending_since).total_seconds() // 60) if self.pending_since else 0

            self.pending_messages.clear()
            self.pending_since = None

            # Siapkan konteks memori + kesadaran waktu
            recent_history = self.db.get_recent_messages(limit=30)
            retrieved_episodes = await self.rag.retrieve_relevant(combined_user_text, top_k=3)
            memory_context = self.db.build_memory_context(retrieved_episodes=retrieved_episodes)

            now_str = datetime.now(WIB).strftime("%H:%M WIB")
            time_note = f"Waktu sekarang: {now_str}. Kondisi kamu: {activity_reason}."
            if waited_minutes >= 5:
                time_note += f" Kamu baru sempat balas setelah {waited_minutes} menit (boleh sesekali sebut santai kalau baru sempat pegang HP, tidak wajib tiap kali)."

            full_context = f"{memory_context}\n\n{time_note}".strip()

            reply_text, provider_used = await self.llm_router.generate_reply(
                user_message=combined_user_text,
                history=recent_history,
                memory_context=full_context,
            )
            logger.info(f"Replied via {provider_used} (RAG hits: {len(retrieved_episodes)}, delay: {delay_sec:.0f}s)")

            await self.send_human_bubbles(bot, chat_id, reply_text)
            self.last_bot_reply_at = datetime.now(WIB)

            # Simpan ke SQLite & RAG di background
            self.db.add_message("user", combined_user_text)
            self.db.add_message("assistant", reply_text)
            asyncio.create_task(self.rag.store_exchange(combined_user_text, reply_text))

        except Exception as e:
            logger.error(f"Error saat memproses delayed reply: {e}")

    async def trigger_proactive(self, bot: Bot, chat_id: int, force: bool = False):
        """Dipanggil berkala oleh scheduler untuk memutuskan apakah Fren chat duluan."""
        if chat_id == 0:
            return

        # Jangan kirim proaktif jika ada pesan user yang sedang antre dibalas
        if self.pending_messages:
            return

        now = datetime.now(WIB)

        if not force:
            # Hanya aktif di jam 08:00 - 22:30 WIB
            if now.hour < 8 or (now.hour == 22 and now.minute > 30) or now.hour >= 23:
                return

            last_msg = self.db.get_last_message_info()
            if not last_msg:
                return

            last_time = datetime.fromisoformat(last_msg["created_at"])
            silence_hours = (now - last_time).total_seconds() / 3600.0

            # Jika pesan terakhir dari Fren sendiri, tahan minimal 10 jam agar tidak spam
            if last_msg["role"] == "assistant" and silence_hours < 10.0:
                return

            # Probabilitas berdasarkan lama sepi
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

        # Generate pesan proaktif
        recent_history = self.db.get_recent_messages(limit=15)
        memory_context = self.db.build_memory_context()
        now_str = now.strftime("%A, %H:%M WIB")
        activity = random.choice(ACTIVITIES)
        topic = random.choice(TOPIC_SEEDS)

        hidden_prompt = (
            f"[INSTRUKSI INTERNAL - JANGAN DIBALAS SEBAGAI AI]\n"
            f"Sekarang {now_str}. Kamu {activity} dan tiba-tiba kepikiran user.\n"
            f"Kirim 1 pesan singkat untuk memulai obrolan duluan dengan user.\n"
            f"Jika di chat terakhir user sempat menyebut rencana/aktivitas, tanyakan kelanjutannya. "
            f"Jika tidak, gunakan ide topik ini: {topic}.\n"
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
        await self.send_human_bubbles(bot, chat_id, reply_text)
        self.last_bot_reply_at = datetime.now(WIB)
        self.db.add_message("assistant", reply_text)
