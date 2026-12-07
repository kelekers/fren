import asyncio
import hashlib
import json
import logging
from pathlib import Path

from src import config
from src.memory.rag import EpisodicRAG, cosine_similarity

logger = logging.getLogger(__name__)
BANK_PATH = Path("src/llm/style_bank.json")
CACHE_PATH = Path("data/style_embeddings.json")


class StyleRAG:
    def __init__(self, episodic_rag: EpisodicRAG):
        self.rag = episodic_rag
        self.items: list[dict] = []
        self._loaded = False

    def _bank_hash(self, raw_bytes: bytes) -> str:
        return hashlib.sha256(raw_bytes).hexdigest()[:16]

    async def _ensure_loaded(self):
        if self._loaded:
            return
        if not BANK_PATH.exists():
            self._loaded = True
            return

        raw_bytes = BANK_PATH.read_bytes()
        current_hash = self._bank_hash(raw_bytes)
        bank_data = json.loads(raw_bytes.decode("utf-8-sig"))

        # Cek cache embedding agar tidak perlu memanggil API ulang tiap restart
        if CACHE_PATH.exists():
            try:
                cached = json.loads(CACHE_PATH.read_text(encoding="utf-8-sig"))
                if cached.get("hash") == current_hash and cached.get("items"):
                    self.items = cached["items"]
                    self._loaded = True
                    logger.info(f"Style-RAG dimuat dari cache ({len(self.items)} contoh).")
                    return
            except Exception as e:
                logger.warning(f"Cache Style-RAG tidak valid, buat ulang: {e}")

        if not self.rag.nvidia_client:
            self._loaded = True
            return

        # Batch embedding semua contoh dalam 1 request
        texts = [item["user"] for item in bank_data]
        try:
            res = await asyncio.wait_for(
                self.rag.nvidia_client.embeddings.create(
                    model=config.NVIDIA_EMBED_MODEL,
                    input=texts,
                    extra_body={"input_type": "passage", "truncate": "END"},
                ),
                timeout=20.0,
            )
            embedded_items = []
            for item, emb in zip(bank_data, res.data):
                embedded_items.append({
                    "user": item["user"],
                    "fren": item["fren"],
                    "embedding": emb.embedding,
                })

            self.items = embedded_items
            CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            CACHE_PATH.write_text(
                json.dumps({"hash": current_hash, "items": embedded_items}),
                encoding="utf-8",
            )
            self._loaded = True
            logger.info(f"Style-RAG berhasil di-embed dan disimpan ke cache ({len(self.items)} contoh).")
        except Exception as e:
            logger.warning(f"Gagal membuat embedding Style-RAG: {e}")

    async def retrieve_examples(self, user_text: str, top_k: int = 3) -> str:
        await self._ensure_loaded()
        if not self.items:
            return ""

        query_vec = await self.rag.get_embedding(user_text, input_type="query")
        if not query_vec:
            return ""

        scored = []
        for item in self.items:
            score = cosine_similarity(query_vec, item["embedding"])
            scored.append((score, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        top_items = [item for _, item in scored[:top_k]]

        lines = ["Referensi Gaya Bicara (tiru nada & ritmenya saja, JANGAN salin topiknya):"]
        for ex in top_items:
            lines.append(f"User: {ex['user']}\nFren: {ex['fren']}")
        return "\n\n".join(lines)

