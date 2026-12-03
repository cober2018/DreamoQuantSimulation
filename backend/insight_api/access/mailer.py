"""注册验证码邮件。SMTP 账号只从环境变量读取，代码和仓库里不写任何凭据。"""
from __future__ import annotations

import re
import smtplib
import ssl
from email.message import EmailMessage


class MailError(RuntimeError):
    def __init__(self, reason: str, smtp_code=None) -> None:
        super().__init__(reason)
        self.smtp_code = smtp_code   # 运维告警里只报这个应答码（ZS-152）


def _redact(reply) -> str:
    """SMTP 应答文字进日志前把邮箱地址打码（ZS-152）。"""
    text = reply.decode("utf-8", "replace") if isinstance(reply, bytes) else str(reply)
    return re.sub(r"[\w.+-]+@[\w.-]+", "<addr>", text)[:200]


class SmtpMailer:
    def __init__(self, host: str, port: int, user: str, password: str, sender: str) -> None:
        self.host, self.port, self.user, self.password, self.sender = host, port, user, password, sender

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, to, subject
        msg.set_content(body)
        try:
            with smtplib.SMTP_SSL(self.host, self.port, context=ssl.create_default_context(), timeout=10) as s:
                s.login(self.user, self.password)
                s.send_message(msg)
        except smtplib.SMTPResponseException as e:  # 带应答码，比如 535 认证失败（ZS-152）
            raise MailError(f"SMTP {e.smtp_code} {_redact(e.smtp_error)}", e.smtp_code) from e
        except (smtplib.SMTPException, OSError) as e:  # 连不上、超时、收件人被拒等：只记类型，不带地址
            raise MailError(type(e).__name__) from e
