import sys
import time

import requests

from common import load_config, ollama_chat


def main():
    cfg = load_config()
    oc = cfg["ollama"]
    host = oc["host"]
    try:
        tags = requests.get(f"{host}/api/tags", timeout=10).json()
    except Exception as e:
        print(f"[FAIL] Ollama 服务未响应 {host}: {e}")
        sys.exit(1)
    print("[models]", [m["name"] for m in tags.get("models", [])])
    model = sys.argv[1] if len(sys.argv) > 1 else oc["model_chat"]
    t0 = time.time()
    out = ollama_chat(
        [{"role": "user", "content": "用三句简体中文解释：什么是单细胞转录组测序？"}],
        model=model, temperature=0.3, num_ctx=4096, think=oc.get("think", False), host=host,
    )
    dt = time.time() - t0
    print(f"[model] {model}  耗时 {dt:.1f}s")
    print("[reply]", out.strip()[:300])
    ps = requests.get(f"{host}/api/ps", timeout=10).json()
    for m in ps.get("models", []):
        print(f"[ps] {m.get('name')} size={m.get('size', 0)/1024**3:.1f}GB vram={m.get('size_vram', 0)/1024**3:.1f}GB")


if __name__ == "__main__":
    main()
