import asyncio
import logging
import re
from google import genai
from google.genai import types
from openai import AsyncOpenAI

from src import config
from src.llm.persona import SYSTEM_PROMPT

logger = logging.getLogger(__name__)


def clean_model_output(text: str) -> str:
    """Bersihkan tag penalaran internal jika ada model open-weight yang membocorkannya."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"<\|channel>thought.*?<channel\|>", "", cleaned, flags=re.DOTALL)
    return cleaned.strip()


class LLMRouter:
    def __init__(self):
        self.groq_client = (
            AsyncOpenAI(
                base_url="https://api.groq.com/openai/v1",
                api_key=config.GROQ_API_KEY,
                timeout=10.0,
                max_retries=0,
            )
            if config.GROQ_API_KEY and "your_" not in config.GROQ_API_KEY
            else None
        )

        self.nvidia_client = (
            AsyncOpenAI(
                base_url="https://integrate.api.nvidia.com/v1",
                api_key=config.NVIDIA_NIM_API_KEY,
                timeout=15.0,
                max_retries=0,
            )
            if config.NVIDIA_NIM_API_KEY and "your_" not in config.NVIDIA_NIM_API_KEY
            else None
        )

        self.gemini_client = (
            genai.Client(api_key=config.GEMINI_API_KEY)
            if config.GEMINI_API_KEY and "your_" not in config.GEMINI_API_KEY
            else None
        )

        self.openrouter_client = (
            AsyncOpenAI(
                base_url="https://openrouter.ai/api/v1",
                api_key=config.OPENROUTER_API_KEY,
                timeout=12.0,
                max_retries=0,
            )
            if config.OPENROUTER_API_KEY and "your_" not in config.OPENROUTER_API_KEY
            else None
        )

    async def _try_openai(
        self,
        name: str,
        client: AsyncOpenAI | None,
        model_name: str,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> tuple[str, str] | None:
        if not client or not model_name:
            return None
        try:
            kwargs = {
                "model": model_name,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if "gpt-oss" in model_name.lower():
                kwargs["extra_body"] = {"reasoning_effort": "low"}

            response = await asyncio.wait_for(
                client.chat.completions.create(**kwargs),
                timeout=timeout,
            )
            reply = response.choices[0].message.content
            if reply:
                cleaned = clean_model_output(reply)
                if cleaned:
                    return cleaned, f"{name} ({model_name})"
        except asyncio.TimeoutError:
            logger.warning(f"{name} ({model_name}) timeout (> {timeout}s), lanjut...")
        except Exception as e:
            logger.warning(f"{name} ({model_name}) gagal: {e}")
        return None

    async def _try_gemini(
        self,
        model_name: str,
        system_prompt: str,
        history: list[dict],
        user_message: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[str, str] | None:
        if not self.gemini_client or not model_name:
            return None
        try:
            contents = []
            for msg in history:
                role = "model" if msg["role"] == "assistant" else "user"
                contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))

            response = await asyncio.wait_for(
                self.gemini_client.aio.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                        max_output_tokens=max_tokens,
                    ),
                ),
                timeout=12.0,
            )
            if response.text:
                cleaned = clean_model_output(response.text)
                if cleaned:
                    return cleaned, f"Google ({model_name})"
        except asyncio.TimeoutError:
            logger.warning(f"Google ({model_name}) timeout (> 12s), lanjut...")
        except Exception as e:
            logger.warning(f"Google ({model_name}) gagal: {e}")
        return None

    async def generate_reply(
        self,
        user_message: str,
        history: list[dict] | None = None,
        memory_context: str = "",
    ) -> tuple[str, str]:
        """Jalur Chat Utama: NVIDIA NIM (Gemma 4 31B) -> Groq (GPT-OSS 120B) -> NIM Nemotron -> Google -> OpenRouter."""
        history = history or []
        full_system_prompt = SYSTEM_PROMPT
        if memory_context:
            full_system_prompt += f"\n\n---\n{memory_context}"

        messages = [{"role": "system", "content": full_system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        # 1. NVIDIA NIM (Gemma 4 31B — Bahasa Indonesia paling luwes & tanpa batas RPD)
        res = await self._try_openai(
            "NVIDIA NIM", self.nvidia_client, config.NVIDIA_CHAT_MODEL, messages, 0.85, 1024, 15.0
        )
        if res:
            return res

        # 2. Groq (GPT-OSS 120B — cadangan super cepat)
        res = await self._try_openai(
            "Groq", self.groq_client, config.GROQ_MODEL, messages, 0.85, 1024, 10.0
        )
        if res:
            return res

        # 3. NVIDIA NIM (Nemotron Lightning)
        res = await self._try_openai(
            "NVIDIA NIM", self.nvidia_client, config.NVIDIA_NIM_MODEL, messages, 0.85, 1024, 15.0
        )
        if res:
            return res

        # 4. Google AI Studio (Cadangan hemat kuota)
        for g_model in [config.GOOGLE_GEMMA_MODEL, config.GEMINI_MODEL]:
            res = await self._try_gemini(
                g_model, full_system_prompt, history, user_message, 0.85, 1024
            )
            if res:
                return res

        # 5. OpenRouter (Cadangan terakhir)
        for or_model in [config.OPENROUTER_MODEL, config.OPENROUTER_FALLBACK_MODEL]:
            res = await self._try_openai(
                "OpenRouter", self.openrouter_client, or_model, messages, 0.85, 1024, 12.0
            )
            if res:
                return res

        return "eh bentar ya, sinyal di sini lagi agak ngadat nih", "None (All Failed)"

    async def generate_raw(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> tuple[str, str]:
        """Jalur Background (Diary & Future Triggers): Groq 20B -> NVIDIA NIM -> OpenRouter."""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ]

        res = await self._try_openai(
            "Groq-Fast", self.groq_client, config.GROQ_FAST_MODEL, messages, temperature, max_tokens, 8.0
        )
        if res:
            return res

        res = await self._try_openai(
            "NVIDIA NIM", self.nvidia_client, config.NVIDIA_NIM_MODEL, messages, temperature, max_tokens, 15.0
        )
        if res:
            return res

        res = await self._try_openai(
            "OpenRouter", self.openrouter_client, config.OPENROUTER_FALLBACK_MODEL, messages, temperature, max_tokens, 12.0
        )
        if res:
            return res

        return "", "None (All Failed)"
