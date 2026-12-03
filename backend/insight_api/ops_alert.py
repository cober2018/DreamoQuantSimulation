"""运维告警（ZS-152）：发到飞书群机器人。地址和签名密钥只从环境变量读，没配就只记 warning。

签名和中台 dqc/notify.py 一样（飞书官方算法）：sign = base64(HMAC-SHA256(key="{timestamp}\\n{secret}", msg=空))。
在后台线程里发，不拖慢触发它的请求；发不出去只记 warning，不影响业务。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import threading
import time
import urllib.request

logger = logging.getLogger(__name__)


def feishu_sign(secret: str, ts: str) -> str:
    return base64.b64encode(hmac.new(f"{ts}\n{secret}".encode("utf-8"), b"", digestmod=hashlib.sha256).digest()).decode()


class FeishuAlert:
    def __init__(self, url: str, secret: str, env: str) -> None:
        self.url, self.secret, self.env = url, secret, env

    def __call__(self, text: str) -> None:
        threading.Thread(target=self.send, args=(text,), daemon=True).start()

    def send(self, text: str) -> bool:
        text = f"【知数星耀 · {self.env}】{text}"
        if not self.url:
            logger.warning("ops alert not sent (INSIGHT_OPS_FEISHU_WEBHOOK_URL 未配置): %s", text)
            return False
        payload = {"msg_type": "text", "content": {"text": text}}
        if self.secret:
            ts = str(int(time.time()))
            payload.update(timestamp=ts, sign=feishu_sign(self.secret, ts))
        req = urllib.request.Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                body = json.loads(r.read().decode("utf-8") or "{}")
        except Exception as e:  # 网络、HTTP 错误、返回不是 JSON：都只记类型，不记地址
            logger.warning("ops alert failed: %s", type(e).__name__)
            return False
        if body.get("code", 0) != 0:   # 飞书业务错误（签名不对、关键词不符等）也是 200
            logger.warning("ops alert rejected by feishu: code=%s msg=%s", body.get("code"), str(body.get("msg"))[:100])
            return False
        return True
