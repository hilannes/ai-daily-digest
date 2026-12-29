"""OpenAI 兼容接口。密钥只从环境变量读取，不写入文件，也不打印。"""
import json
import os
import urllib.request


def settings():
    names = ("AI_DAILY_API_KEY", "AI_DAILY_BASE_URL", "AI_DAILY_MODEL")
    values = [os.environ.get(name, "").strip() for name in names]
    missing = [name for name, value in zip(names, values) if not value]
    if missing:
        raise RuntimeError(f"缺少环境变量 {'、'.join(missing)}。没有密钥时请用 prepare、draft、build 三步。")
    return values


def parse_json(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("模型没有返回 JSON")
    return json.loads(text[start : end + 1])


def ask(prompt, timeout=300, opener=urllib.request.urlopen):
    key, base, model = settings()
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}]}).encode()
    request = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with opener(request, timeout=timeout) as response:
        reply = json.loads(response.read())
    return parse_json(reply["choices"][0]["message"]["content"])
