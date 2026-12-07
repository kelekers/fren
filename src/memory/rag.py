import asyncio
import logging
import math
from openai import AsyncOpenAI

from src import config
from src.memory.database import MemoryDB

logger = logging.getLogger(__name__)
EMBED_TIMEOUT = 15.0


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class EpisodicRAG:
    def __init__(self, db: MemoryDB):
        self.db = db
        self.nvidia_client = (
            AsyncOpenAI(
                base_url="https://integrate.api.nvidia.com/v1",
                api_key=config.NVIDIA_NIM_API_KEY,
                timeout=EMBED_TIMEOUT,
                max_retries=1,
            )
            if config.NVIDIA_NIM_API_KEY and "your_" not in config.NVIDIA_NIM_API_KEY
            else None
        )

    async def get_embedding(self, text: str, input_type: str = "passage") -> list[float] | None:
        if not self.nvidia_client:
            return None

        try:
            res = await asyncio.wait_for(
                self.nvidia_client.embeddings.create(
                    model=config.NVIDIA_EMBED_MODEL,
                    input=[text],
                    extra_body={"input_type": input_type, "truncate": "END"},
                ),
                timeout=EMBED_TIMEOUT,
            )
            return res.data[0].embedding
        except asyncio.TimeoutError:
            logger.warning(f"NVIDIA NIM embedding timeout (> {EMBED_TIMEOUT}s).")
        except Exception as e:
            logger.warning(f"NVIDIA NIM embedding gagal: {e}")

        return None

    async def store_exchange(self, user_text: str, assistant_text: str):
        """Simpan pasangan obrolan sebagai memori episodik di background."""
        combined = f"User: {user_text} | Fren: {assistant_text}"
        vec = await self.get_embedding(combined, input_type="passage")
        if vec:
            self.db.add_episodic_memory(combined, vec)
            logger.info("Memori episodik baru tersimpan.")

    async def retrieve_relevant(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.22,
        skip_latest: int = 15,
        include_score: bool = False,
    ) -> list[str]:
        candidates = self.db.get_episodic_memories(skip_latest=skip_latest)
        if not candidates:
            return []

        query_vec = await self.get_embedding(query, input_type="query")
        if not query_vec:
            return []

        scored = []
        for item in candidates:
            score = cosine_similarity(query_vec, item["embedding"])
            if score >= min_score:
                label = f"[{item['created_at']} | skor: {score:.2f}] {item['text']}" if include_score else f"[{item['created_at']}] {item['text']}"
                scored.append((score, label))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [text for _, text in scored[:top_k]]
