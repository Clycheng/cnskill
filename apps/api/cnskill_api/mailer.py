"""发验证码邮件。开发环境没有配置 SMTP 时，把验证码打到日志。"""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from .settings import Settings

log = logging.getLogger("cnskill.mail")


class Mailer(Protocol):
    def send_code(self, email: str, code: str) -> None: ...


class LogMailer:
    def send_code(self, email: str, code: str) -> None:
        log.warning("开发环境，没有发邮件。%s 的验证码：%s", email, code)


class SmtpMailer:
    def __init__(self, settings: Settings):
        self.s = settings

    def send_code(self, email: str, code: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = f"CNskill 登录验证码：{code}"
        msg["From"], msg["To"] = self.s.smtp_from, email
        msg.set_content(f"你的登录验证码是 {code}，10 分钟内有效。\n\n如果不是你本人在登录，忽略这封邮件即可。\n")
        ctx = ssl.create_default_context()
        if self.s.smtp_security == "ssl":
            conn = smtplib.SMTP_SSL(self.s.smtp_host, self.s.smtp_port, timeout=15, context=ctx)
        else:
            conn = smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=15)
        with conn:
            if self.s.smtp_security != "ssl":
                conn.starttls(context=ctx)
            if self.s.smtp_username:
                conn.login(self.s.smtp_username, self.s.smtp_password)
            conn.send_message(msg)


def build_mailer(settings: Settings) -> Mailer:
    return SmtpMailer(settings) if settings.smtp_host else LogMailer()
