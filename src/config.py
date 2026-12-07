import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_CHAT_ID = int(os.getenv("ALLOWED_CHAT_ID", "0"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
NVIDIA_NIM_API_KEY = os.getenv("NVIDIA_NIM_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")

# Model default (bisa di-override kapan saja lewat .env)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
NVIDIA_NIM_MODEL = os.getenv("NVIDIA_NIM_MODEL", "minimaxai/minimax-m3.1-flash")
GROQ_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")
