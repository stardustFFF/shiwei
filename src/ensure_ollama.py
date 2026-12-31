"""确保本机 Ollama 服务可用：未运行则用便携版启动（仅进程内设置环境变量），并等待端口就绪。"""
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

from common import BASE, load_config

EXE = BASE / "ollama" / "ollama.exe"


def is_up(host):
    try:
        return requests.get(f"{host}/api/version", timeout=3).status_code == 200
    except Exception:
        return False


def main():
    host = load_config()["ollama"]["host"]
    try:
        import ai_assistant
        st = ai_assistant.load_settings()
        if st.get("provider") == "openai":
            print("[ollama] AI 接口为 OpenAI 兼容模式，跳过本机 Ollama 检查")
            return 0
        if (st.get("ollama") or {}).get("host"):
            host = st["ollama"]["host"]
    except Exception:
        pass
    if is_up(host):
        print(f"[ollama] already running at {host}")
        return 0
    if not EXE.exists():
        print(f"[ollama] 未检测到可用的 Ollama 服务（{host} 无响应），且未找到便携版 ollama.exe。"
              "请在「设置 → AI 模型」改用可用的 Ollama 地址或 OpenAI 兼容接口后重试。")
        return 1
    env = os.environ.copy()
    env.update({
        "OLLAMA_MODELS": str(BASE / "models"),
        "OLLAMA_HOST": host.replace("http://", ""),
        "OLLAMA_KEEP_ALIVE": "10m",
        "OLLAMA_CONTEXT_LENGTH": "8192",
    })
    log = open(BASE / "logs" / "ollama_serve.log", "a", encoding="utf-8")
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(EXE), "serve"], stdout=log, stderr=log, stdin=subprocess.DEVNULL, env=env,
                     creationflags=flags, cwd=str(BASE))
    for _ in range(40):
        time.sleep(1)
        if is_up(host):
            print(f"[ollama] started at {host}")
            return 0
    print("[ollama] start timeout")
    return 1


if __name__ == "__main__":
    sys.exit(main())
