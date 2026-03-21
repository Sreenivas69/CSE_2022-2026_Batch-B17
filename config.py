import os

# Basic configuration using environment variables with safe defaults for local runs.
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key")
DATABASE_PATH = os.environ.get("DATABASE_PATH", "app.db")

# AES-GCM encryption key for proctoring video chunks (32 bytes hex or base64).
ENCRYPTION_KEY = os.environ.get("ENCRYPTION_KEY", "0" * 64)

# SMTP settings for sending test links (Gmail).
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "your-email@gmail.com")
SMTP_PASS = os.environ.get("SMTP_PASS", "your-app-password")
MAIL_FROM = os.environ.get("MAIL_FROM", "your-email@gmail.com")

# AI Configuration
# IMPORTANT: Set your OpenAI API key here to use GPT models
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "your-openai-api-key")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")  # Options: gpt-4o-mini, gpt-3.5-turbo, gpt-4, gpt-4-turbo-preview

HF_TOKEN = os.environ.get("HF_TOKEN", "your-huggingface-token")
HF_MODEL = os.environ.get("HF_MODEL", "microsoft/Phi-3-mini-4k-instruct")

AI_PROVIDER = os.environ.get("AI_PROVIDER", "huggingface")
if not AI_PROVIDER or AI_PROVIDER != "huggingface":
    AI_PROVIDER = "huggingface"



