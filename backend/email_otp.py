"""Email OTP helpers for FPADS registration."""
import hashlib
import hmac
import os
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path


class EmailConfigurationError(RuntimeError):
    """Raised when SMTP settings are missing or invalid."""


def generate_otp():
    return f"{secrets.randbelow(1_000_000):06d}"


def otp_digest(secret_key, faculty_id, email, code):
    message = f"{faculty_id}:{email.lower()}:{code}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _smtp_settings():
    settings = {}
    env_file = Path(__file__).with_name(".env")
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key.startswith("FPADS_SMTP_"):
                settings[key] = value.strip().strip('"').strip("'")

    for key, value in os.environ.items():
        if key.startswith("FPADS_SMTP_"):
            settings[key] = value
    return settings


def send_registration_otp(recipient, code, *, console_fallback=False):
    settings = _smtp_settings()
    host = settings.get("FPADS_SMTP_HOST", "").strip()
    username = settings.get("FPADS_SMTP_USER", "").strip()
    password = settings.get("FPADS_SMTP_PASSWORD", "")
    sender = settings.get("FPADS_SMTP_FROM", username).strip()
    try:
        port = int(settings.get("FPADS_SMTP_PORT", "587"))
    except ValueError as exc:
        raise EmailConfigurationError("FPADS_SMTP_PORT must be a number") from exc

    if not host or not username or not password or not sender:
        if console_fallback:
            print(f"FPADS DEVELOPMENT OTP: {code}", flush=True)
            return "console"
        raise EmailConfigurationError("SMTP settings are incomplete")

    message = EmailMessage()
    message["Subject"] = "FPADS registration verification code"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"Your FPADS registration verification code is {code}. "
        "It expires in 10 minutes. If you did not request this code, ignore this email."
    )

    if port == 465:
        with smtplib.SMTP_SSL(
            host, port, timeout=15, context=ssl.create_default_context()
        ) as server:
            server.login(username, password)
            server.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            server.login(username, password)
            server.send_message(message)
    return "email"
