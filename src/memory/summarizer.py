import json
import logging
import re
from datetime import datetime, timezone, timedelta

from src.llm.router import LLMRouter
from src.memory.database import MemoryDB

logger = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=7))

SUMMARIZER_PROMPT = """
Kamu adalah sistem pencatat memori untuk AI companion bernama Fren.
Tugasmu: baca transkrip chat hari ini antara User dan Fren, lalu keluarkan HANYA JSON valid tanpa teks tambahan dengan format:
{
  "diary": "Ringkasan singkat 1 paragraf dari sudut pandang Fren tentang apa saja yang dibahas hari ini dan suasana hati user.",
  "new_facts": {
    "kunci_fakta": "nilai fakta permanen baru tentang user (nama, hobi, makanan favorit, jadwal penting, ketakutan, dll)"
  }
}
Jika tidak ada fakta permanen baru, isi "new_facts" dengan {}.
""".strip()


async def run_daily_summary(llm_router: LLMRouter, db: MemoryDB, date_str: str | None = None) -> str:
    target_date = date_str or datetime.now(WIB).strftime("%Y-%m-%d")
    messages = db.get_messages_by_date(target_date)

    if not messages:
        logger.info(f"Tidak ada pesan pada {target_date} untuk dirangkum.")
        return f"Belum ada obrolan pada tanggal {target_date}."

    transcript = "\n".join(
        f"{'User' if m['role'] == 'user' else 'Fren'}: {m['content']}" for m in messages
    )

    raw_response, provider = await llm_router.generate_raw(
        system_prompt=SUMMARIZER_PROMPT,
        user_message=f"Transkrip chat tanggal {target_date}:\n\n{transcript}",
    )

    # Ekstrak blok JSON jika model membungkusnya dengan ```json ... ```
    match = re.search(r"\{.*\}", raw_response, re.DOTALL)
    if not match:
        logger.error(f"Gagal parsing JSON summary dari {provider}: {raw_response}")
        return "Gagal membuat rangkuman (format JSON tidak valid)."

    try:
        data = json.loads(match.group(0))
        diary = data.get("diary", "").strip()
        new_facts = data.get("new_facts", {})

        if diary:
            db.save_daily_summary(target_date, diary)

        if isinstance(new_facts, dict):
            for k, v in new_facts.items():
                if k and v:
                    db.upsert_core_memory(str(k), str(v))

        logger.info(f"Daily summary {target_date} tersimpan via {provider}. Fakta baru: {len(new_facts)}")
        return f"Diary {target_date} tersimpan!\n\nRingkasan:\n{diary}\n\nFakta baru disimpan: {len(new_facts)}"
    except Exception as e:
        logger.error(f"Error saat menyimpan summary: {e}")
        return f"Terjadi error saat menyimpan rangkuman: {e}"
