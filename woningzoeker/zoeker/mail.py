"""Mail versturen via SMTP, of zonder SMTP als .eml-bestand klaarzetten."""
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from . import config


def geldig(adres):
    return bool(len(adres) <= 254 and re.fullmatch(
        r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}", adres))


def verstuur(naar, onderwerp, tekst, html, afmeld_url=None):
    m = EmailMessage()
    m["From"], m["To"] = config.MAIL_VAN, naar
    m["Subject"] = re.sub(r"\s+", " ", onderwerp)[:150]
    m["Date"], m["Message-ID"] = formatdate(), make_msgid(domain=config.MAIL_VAN.split("@")[-1].strip("> "))
    if afmeld_url:
        m["List-Unsubscribe"] = f"<{afmeld_url}>"
        m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    m.set_content(tekst)
    m.add_alternative(html, subtype="html")

    if not config.SMTP_HOST:
        uit = config.VAR / "uitgaand"
        uit.mkdir(parents=True, exist_ok=True)
        (uit / f"{time.time_ns()}.eml").write_bytes(bytes(m))
        return
    ctx = ssl.create_default_context()
    if config.SMTP_PORT == 465:
        s = smtplib.SMTP_SSL(config.SMTP_HOST, 465, timeout=30, context=ctx)
    else:
        s = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
    with s:
        if config.SMTP_PORT not in (25, 465):
            s.starttls(context=ctx)
        if config.SMTP_USER:
            s.login(config.SMTP_USER, config.SMTP_PASS)
        s.send_message(m)
