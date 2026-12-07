import logging
from google import genai
from google.genai import types
from openai import AsyncOpenAI

from src import config
from src.llm.persona import SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class LLMRouter:
    def __init__(self):
        self.gemini_client = (
            genai.Client(api_key=config.GEMINI_API_KEY)
            if config.GEMINI_API_KEY and "your_" not in config.GEMINI_API_KEY
            else None
        )

        # Daftar provider OpenAI-compatible untuk fallback
        self.fallback_providers = []

        if config.NVIDIA_NIM_API_KEY and "your_" not in config.NVIDIA_NIM_API_KEY:
            self.fallback_providers.append({
                "name": "NVIDIA NIM",
                "client": AsyncOpenAI(
                    base_url="https://integrate.api.nvidia.com/v1",
                    api_key=config.NVIDIA_NIM_API_KEY,
                ),
                "model": config.NVIDIA_NIM_MODEL,
            })

        if config.GROQ_API_KEY and "your_" not in config.GROQ_API_KEY:
            self.fallback_providers.append({
                "name": "Groq",
                "client": AsyncOpenAI(
                    base_url="https://api.groq.com/openai/v1",
                    api_key=config.GROQ_API_KEY,
                ),
                "model": config.GROQ_MODEL,
            })

        if config.OPENROUTER_API_KEY and "your_" not in config.OPENROUTER_API_KEY:
            self.fallback_providers.append({
                "name": "OpenRouter",
                "client": AsyncOpenAI(
                    base_url="https://openrouter.ai/api/v1",
                    api_key=config.OPENROUTER_API_KEY,
                ),
                "model": config.OPENROUTER_MODEL,
            })

    async def generate_reply(self, user_message: str, history: list[dict] | None = None) -> tuple[str, str]:
        """
        Mengembalikan tuple (reply_text, provider_name).
        history berformat list of {"role": "user"|"assistant", "content": "..."}
        """
        history = history or []

        # 1. Coba Gemini (Utama)
        if self.gemini_client:
            try:
                contents = []
                for msg in history:
                    role = "model" if msg["role"] == "assistant" else "user"
                    contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))

                response = await self.gemini_client.aio.models.generate_content(
                    model=config.GEMINI_MODEL,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        temperature=0.85,
                        max_output_tokens=300,
                    ),
                )
                if response.text:
                    return response.text.strip(), f"Gemini ({config.GEMINI_MODEL})"
            except Exception as e:
                logger.warning(f"Gemini gagal, beralih ke fallback: {e}")

        # 2. Coba Fallback Chain (NVIDIA NIM -> Groq -> OpenRouter)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        for provider in self.fallback_providers:
            try:
                response = await provider["client"].chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                    temperature=0.85,
                    max_tokens=300,
                )
                reply = response.choices[0].message.content
                if reply:
                    return reply.strip(), f"{provider['name']} ({provider['model']})"
            except Exception as e:
                logger.warning(f"{provider['name']} gagal: {e}")

        return "eh bentar ya, sinyal di sini lagi agak ngadat nih", "None (All Failed)"
