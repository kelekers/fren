import asyncio
import logging
from google import genai
from google.genai import types
from openai import AsyncOpenAI

from src import config
from src.llm.persona import SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class LLMRouter:
    def __init__(self):
        self.primary_providers = []
        self.last_resort_providers = []

        # 1. Groq (Utama - super cepat, langsung 429 jika kuota habis)
        if config.GROQ_API_KEY and "your_" not in config.GROQ_API_KEY:
            self.primary_providers.append({
                "name": "Groq",
                "client": AsyncOpenAI(
                    base_url="https://api.groq.com/openai/v1",
                    api_key=config.GROQ_API_KEY,
                    timeout=8.0,
                    max_retries=0,
                ),
                "model": config.GROQ_MODEL,
                "timeout": 8.0,
            })

        # 2. NVIDIA NIM (Cadangan 1 - timeout 15s agar tahan antrean server)
        if config.NVIDIA_NIM_API_KEY and "your_" not in config.NVIDIA_NIM_API_KEY:
            self.primary_providers.append({
                "name": "NVIDIA NIM",
                "client": AsyncOpenAI(
                    base_url="https://integrate.api.nvidia.com/v1",
                    api_key=config.NVIDIA_NIM_API_KEY,
                    timeout=15.0,
                    max_retries=0,
                ),
                "model": config.NVIDIA_NIM_MODEL,
                "timeout": 15.0,
            })

        # 3. Gemini (Cadangan 2)
        self.gemini_client = (
            genai.Client(api_key=config.GEMINI_API_KEY)
            if config.GEMINI_API_KEY and "your_" not in config.GEMINI_API_KEY
            else None
        )

        # 4. OpenRouter (Cadangan terakhir)
        if config.OPENROUTER_API_KEY and "your_" not in config.OPENROUTER_API_KEY:
            self.last_resort_providers.append({
                "name": "OpenRouter",
                "client": AsyncOpenAI(
                    base_url="https://openrouter.ai/api/v1",
                    api_key=config.OPENROUTER_API_KEY,
                    timeout=12.0,
                    max_retries=0,
                ),
                "model": config.OPENROUTER_MODEL,
                "timeout": 12.0,
            })

    async def generate_reply(
        self,
        user_message: str,
        history: list[dict] | None = None,
        memory_context: str = "",
    ) -> tuple[str, str]:
        history = history or []
        full_system_prompt = SYSTEM_PROMPT
        if memory_context:
            full_system_prompt += f"\n\n---\n{memory_context}"

        return await self._call_llms(
            system_prompt=full_system_prompt,
            history=history,
            user_message=user_message,
            temperature=0.85,
            max_tokens=300,
        )

    async def generate_raw(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        max_tokens: int = 500,
    ) -> tuple[str, str]:
        return await self._call_llms(
            system_prompt=system_prompt,
            history=[],
            user_message=user_message,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    async def _try_openai_provider(
        self,
        provider: dict,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
    ) -> tuple[str, str] | None:
        timeout = provider.get("timeout", 10.0)
        try:
            response = await asyncio.wait_for(
                provider["client"].chat.completions.create(
                    model=provider["model"],
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                ),
                timeout=timeout,
            )
            reply = response.choices[0].message.content
            if reply:
                return reply.strip(), f"{provider['name']} ({provider['model']})"
        except asyncio.TimeoutError:
            logger.warning(f"{provider['name']} timeout (> {timeout}s), lanjut...")
        except Exception as e:
            logger.warning(f"{provider['name']} gagal: {e}")
        return None

    async def _call_llms(
        self,
        system_prompt: str,
        history: list[dict],
        user_message: str,
        temperature: float,
        max_tokens: int,
    ) -> tuple[str, str]:
        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        # 1. Coba Groq -> NVIDIA NIM
        for provider in self.primary_providers:
            result = await self._try_openai_provider(provider, messages, temperature, max_tokens)
            if result:
                return result

        # 2. Coba Gemini
        if self.gemini_client:
            try:
                contents = []
                for msg in history:
                    role = "model" if msg["role"] == "assistant" else "user"
                    contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))
                contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))

                response = await asyncio.wait_for(
                    self.gemini_client.aio.models.generate_content(
                        model=config.GEMINI_MODEL,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=system_prompt,
                            temperature=temperature,
                            max_output_tokens=max_tokens,
                        ),
                    ),
                    timeout=10.0,
                )
                if response.text:
                    return response.text.strip(), f"Gemini ({config.GEMINI_MODEL})"
            except asyncio.TimeoutError:
                logger.warning("Gemini timeout (> 10.0s), lanjut...")
            except Exception as e:
                logger.warning(f"Gemini gagal: {e}")

        # 3. Coba OpenRouter
        for provider in self.last_resort_providers:
            result = await self._try_openai_provider(provider, messages, temperature, max_tokens)
            if result:
                return result

        return "eh bentar ya, sinyal di sini lagi agak ngadat nih", "None (All Failed)"
