"""OpenAI-compatible chat. Works with DeepSeek, Qwen, and anything else
that speaks the same /chat/completions protocol. The key stays on this machine.
"""

from __future__ import annotations

import httpx

from .prompt import SYSTEM_PROMPT


class AIError(RuntimeError):
    pass


class AI:
    def __init__(self, config):
        self.config = config

    def ready(self) -> bool:
        data = self.config.data
        return bool((data.get("ai_base_url") or "").strip() and data.get("ai_key") and (data.get("ai_model") or "").strip())

    def _endpoint(self) -> tuple[str, str, str]:
        base = (self.config.data.get("ai_base_url") or "").strip().rstrip("/")
        key = self.config.data.get("ai_key") or ""
        model = (self.config.data.get("ai_model") or "").strip()
        if not base or not key or not model:
            raise AIError("请先在设置页填写 AI 地址、密钥和模型")
        if base.endswith("/chat/completions"):
            url = base
        elif base.endswith("/v1"):
            url = base + "/chat/completions"
        else:
            url = base + "/v1/chat/completions"
        return url, key, model

    def complete(self, messages: list[dict], temperature: float = 0.2, json_mode: bool = False,
                 timeout: float = 90) -> str:
        url, key, model = self._endpoint()
        body = {"model": model, "messages": messages, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        try:
            response = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=timeout)
            if json_mode and response.status_code in (400, 422):
                body.pop("response_format")
                response = httpx.post(url, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
            return payload["choices"][0]["message"]["content"]
        except Exception as exc:
            text = str(exc)
            if key and key in text:
                text = text.replace(key, "****")
            raise AIError(f"AI 请求失败：{text}") from None

    def summary(self, prompt: dict) -> str:
        return self.complete([
            {"role": "system", "content": prompt["system"]},
            {"role": "user", "content": prompt["user"]},
        ])

    def plan(self, prompt: dict) -> str:
        return self.complete([
            {"role": "system", "content": prompt["system"]},
            {"role": "user", "content": prompt["user"]},
        ], temperature=0.2, json_mode=True, timeout=240)

    def brief(self, context: str) -> str:
        return self.complete([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": (
                "下面是用户正在监控的股票。为每只股票写一行：代码、现在的行情、更贴的策略、要注意什么。"
                "最后用 2 句话总结今天整体要关注的事。只用给出的数字。\n\n" + context
            )},
        ])

    def chat(self, prompt: dict, history: list[dict], question: str) -> str:
        messages = [
            {"role": "system", "content": prompt["system"] + "\n\n用户会就下面这只股票提问。回答时不必使用固定格式，但规则照样遵守。\n\n" + prompt["user"].split("【请按这个顺序思考")[0]},
        ]
        for item in history[-8:]:
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:4000]})
        messages.append({"role": "user", "content": question[:4000]})
        return self.complete(messages, temperature=0.3)
