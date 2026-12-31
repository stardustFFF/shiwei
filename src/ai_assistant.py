"""AI 助手后端：接口设置、文献问答（问当前文献 / 问全库）、课题共建。

由 serve_digest.py 调用，所有 LLM 请求由本机服务代理发出，手机端通过同一服务使用。
数据文件：
  data/settings.json   AI 接口配置（provider / ollama / openai / temperature / num_ctx）
  data/backups/        修改 config.json 前的自动备份
"""
import base64
import json
import os
import re
import threading
import time
from datetime import datetime

import requests

from common import BASE, DATA, load_config, ensure_db, ollama_chat, load_people
import fetch_pubmed

SETTINGS_FILE = DATA / "settings.json"
BACKUP_DIR = DATA / "backups"
CONFIG_FILE = BASE / "config.json"
_settings_lock = threading.Lock()
_topic_lock = threading.Lock()

def _topic_context():
    """从 config.json 读取主课题与补充课题，供系统提示词与课题方案生成使用。"""
    try:
        cfg = load_config()
        topics = [t for t in cfg.get("topics", []) if isinstance(t, dict)]
        primary = next((t for t in topics if t.get("role", "primary") == "primary"), topics[0] if topics else {})
        label = str(primary.get("label") or primary.get("name") or "当前主课题").strip()
        focus = str(primary.get("focus") or "").strip()
        others = [str(t.get("label") or t.get("name") or "").strip() for t in topics if t is not primary]
        others = [x for x in others if x]
        return label, focus, others
    except Exception:
        return "当前主课题", "", []


def system_base():
    """按当前课题配置生成系统提示词（分发版不再写死具体研究方向）。"""
    label, focus, others = _topic_context()
    extra = ("，并关注" + "、".join(others)) if others else ""
    focus_txt = f"主课题关注点：{focus}。" if focus else ""
    return (
        "你是「拾微 · 文献简报」的 AI 研究助理，服务对象是一位科研工作者，"
        f"其主课题为{label}{extra}。{focus_txt}"
        "回答要求：使用简体中文，结论先行但必须有实质深度；按问题需要组织为「结论 → 关键机制与证据 → 文献间比较/分歧 → "
        "局限与不确定性 → 可检验的下一步」中的相关部分，不要只给三两句结论。常规问题写 600–1000 字，"
        "比较/机制类问题写 1000–1600 字，给出具体机制、研究类型、样本/模型差异与证据强弱，避免空泛套话。"
        "只依据下面提供的文献材料作答，不得编造材料中没有的数据、样本量、统计结果或结论；"
        "材料未覆盖的内容要明确写“所给文献未提供”。"
        "引用材料中的观点或数据时，在句末用 [PMID:编号] 标注来源。涉及关键数字时提醒读者以原文为准。"
    )


SYSTEM_BASE = system_base()   # 兼容旧引用（启动时按当时配置生成一次）

DEEP_INSTRUCTION = (
    "【深度回答】本次要求更充分的推理：先把材料按证据强度分层（研究类型、样本与模型、是否直接支持问题），"
    "再逐篇比较结论的一致与矛盾之处，指出机制链条中缺失的环节，最后给出可检验的下一步实验或分析建议。"
    "回答 1200–2000 字，每个关键判断都标注 [PMID:编号]；材料不足时明确说明，不要靠常识补写。"
)

TRANSLATE_SYSTEM = (
    "你是一名专业的生物医学学术翻译。只输出译文本身：不要复述原文、不要解释、不要加标题、序号或引号，"
    "也不要写“译文：”之类的前缀。专业术语、基因/蛋白/药物名、统计符号、数字与单位要译准，"
    "必要时保留英文原词；不扩写、不删减、不添加原文没有的信息；中文译文用规范书面语，英文译文保持学术书面语。"
)


# ---------------------------------------------------------------- 非 AI 翻译引擎
# 阅读助手「翻译」除 AI 模型外，还可直接调用机器翻译 / 学术词典接口（不消耗 AI 额度，未配置 AI 也能用）：
#   microsoft  微软 Edge 翻译（免费端点，无需密钥）
#   cnki       CNKI 学术翻译（术语更贴合生物医学；需先取 token 并用 AES 加密词条）
#   mymemory   MyMemory 公共翻译接口（备用）
TRANS_ENGINES = {
    "ai": "AI 模型",
    "microsoft": "微软翻译",
    "cnki": "CNKI 学术翻译",
    "mymemory": "MyMemory",
}
_TRANS_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class _TranslatorError(RuntimeError):
    """可直接展示给用户的翻译失败原因（不再追加前缀）。"""


def _trans_chunks(text, limit=1200):
    """按段落 / 句子边界切分长文本，避免单次请求超过公共接口长度上限。"""
    text = str(text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"\n+", text):
        para = para.strip()
        if not para:
            continue
        for sent in re.split(r"(?<=[.!?。！？;；])\s*", para):
            sent = sent.strip()
            if not sent:
                continue
            if cur and len(cur) + len(sent) + 1 > limit:
                parts.append(cur)
                cur = sent
            else:
                cur = (cur + " " + sent).strip() if cur else sent
    if cur:
        parts.append(cur)
    out = []
    for p in parts:
        while len(p) > limit * 2:
            out.append(p[: limit * 2])
            p = p[limit * 2 :]
        if p:
            out.append(p)
    return out


def _trans_request(method, url, timeout=(8, 25), **kw):
    """先按系统/环境代理发请求；代理不可用时回退为直连再试一次。"""
    try:
        return requests.request(method, url, timeout=timeout, **kw)
    except requests.exceptions.ProxyError:
        sess = requests.Session()
        sess.trust_env = False
        return sess.request(method, url, timeout=timeout, **kw)


def _trans_microsoft(text, target):
    """微软 Edge 翻译免费端点：POST JSON 字符串数组，目标语 zh-Hans / en。"""
    to = "en" if target == "en" else "zh-Hans"
    url = "https://edge.microsoft.com/translate/translatetext?from=&to=%s&api-version=3.0" % to
    out = []
    for chunk in _trans_chunks(text):
        r = _trans_request("POST", url, headers={"User-Agent": _TRANS_UA, "Content-Type": "application/json"},
                           data=json.dumps([chunk], ensure_ascii=False).encode("utf-8"))
        if r.status_code != 200:
            raise RuntimeError("接口返回 HTTP %s" % r.status_code)
        try:
            data = r.json()
        except Exception:
            raise RuntimeError("返回内容无法解析")
        if not isinstance(data, list) or not data:
            raise RuntimeError("返回结构异常")
        tr = ((data[0].get("translations") or [{}])[0] or {}).get("text")
        if not tr:
            raise RuntimeError("没有返回译文")
        out.append(str(tr).strip())
    return "\n".join(x for x in out if x)


def _cnki_word(text):
    """CNKI 词条加密：AES-128-ECB + PKCS7Padding，再 base64 并把 / + 换成 _ -。"""
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    key = b"4e87183cfd3a45fe"
    padder = padding.PKCS7(128).padder()
    data = padder.update(text.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    raw = enc.update(data) + enc.finalize()
    return base64.b64encode(raw).decode("ascii").replace("/", "_").replace("+", "-")


def _trans_cnki(text, target):
    """CNKI 学术翻译：getToken → 加密词条 → literaltranslation。
    CNKI 对非浏览器连接经常直接断开（RemoteDisconnected），因此每次重试都新建连接并带完整浏览器头；
    要求人机验证或只回显原文时给出明确提示。"""
    hdr = {"User-Agent": _TRANS_UA, "Accept": "application/json, text/plain, */*",
           "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
           "Origin": "https://dict.cnki.net", "Referer": "https://dict.cnki.net/"}
    plain = requests.Session()
    plain.trust_env = False
    st = {"direct": False}

    def call(method, url, **kw):
        kw.setdefault("timeout", (6, 20))
        if not st["direct"]:
            try:
                return requests.request(method, url, **kw)
            except requests.exceptions.ProxyError:
                st["direct"] = True
        return plain.request(method, url, **kw)

    token, last_err = "", None
    for i in range(8):
        try:
            r = call("GET", "https://dict.cnki.net/fyzs-front-api/getToken", headers=hdr)
            j = r.json()
            if int(j.get("code") or 0) == 200 and j.get("data"):
                token = str(j["data"])
                break
            last_err = "获取令牌失败（%s）" % (j.get("msg") or j.get("code"))
        except Exception as e:  # noqa: BLE001
            last_err = e
        time.sleep(0.4 + i * 0.25)
    if not token:
        raise RuntimeError("无法连接 CNKI（%s）" % (str(last_err)[:160] or "未知错误"))
    out = []
    for chunk in _trans_chunks(text, 1000):
        word = _cnki_word(chunk)
        got, err2 = "", None
        for i in range(6):
            try:
                r = call("POST", "https://dict.cnki.net/fyzs-front-api/translate/literaltranslation",
                         headers=dict(hdr, **{"Content-Type": "application/json;charset=UTF-8", "Token": token}),
                         data=json.dumps({"words": word, "translateType": None}))
                j = r.json()
                if int(j.get("code") or 0) != 200:
                    err2 = "接口返回 %s %s" % (j.get("code"), j.get("msg") or "")
                else:
                    d = j.get("data") or {}
                    if d.get("isInputVerificationCode"):
                        raise _TranslatorError("CNKI 要求人机验证，暂时无法使用；可稍后重试或改用微软翻译 / AI 模型")
                    got = str(d.get("mResult") or "").strip()
                    err2 = None
                    break
            except _TranslatorError:
                raise
            except Exception as e:  # noqa: BLE001
                err2 = e
            time.sleep(0.4 + i * 0.25)
        if err2 is not None:
            raise RuntimeError("CNKI 请求失败（%s）" % str(err2)[:160])
        if not got or got.lower() == chunk.strip().lower():
            raise _TranslatorError("CNKI 没有找到合适的译法（短词或生僻词常原样回显）；可换用微软翻译或 AI 模型")
        out.append(got)
    return "\n".join(out)


def _trans_mymemory(text, target):
    """MyMemory 公共翻译接口：英文→中文单次上限约 500 字节，中文→英文按更短的块发送。"""
    lp = "zh-CN|en" if target == "en" else "en|zh-CN"
    out = []
    for chunk in _trans_chunks(text, 120 if target == "en" else 450):
        r = _trans_request("GET", "https://api.mymemory.translated.net/get",
                           params={"q": chunk, "langpair": lp}, headers={"User-Agent": _TRANS_UA})
        if r.status_code != 200:
            raise RuntimeError("接口返回 HTTP %s" % r.status_code)
        try:
            j = r.json()
        except Exception:
            raise RuntimeError("返回内容无法解析")
        tr = str((j.get("responseData") or {}).get("translatedText") or "").strip()
        up = tr.upper()
        if (not tr or str(j.get("responseStatus") or 200) != "200"
                or "MYMEMORY WARNING" in up or "QUERY LENGTH LIMIT" in up):
            raise RuntimeError("接口限流或没有返回译文")
        out.append(tr)
    return "\n".join(out)


def _non_ai_translate(engine, text, target):
    """调用非 AI 翻译引擎；target 为 'zh'（译成简体中文）或 'en'（译成英文）。"""
    if engine == "microsoft":
        return _trans_microsoft(text, target)
    if engine == "cnki":
        return _trans_cnki(text, target)
    if engine == "mymemory":
        return _trans_mymemory(text, target)
    raise _TranslatorError("不支持的翻译引擎：%s" % engine)


def _run_non_ai_translate(payload, engine, emit):
    """非 AI 翻译：事件格式与 chat_stream 一致（delta / done / error），供桥接与原生通道复用。"""
    label = TRANS_ENGINES.get(engine, engine)
    t0 = time.time()
    src = str(payload.get("text") or payload.get("question") or "").strip()[:8000]
    if not src:
        emit({"type": "error", "error": "没有可翻译的文字"})
        emit({"type": "done", "ok": False, "sources": [], "model": label, "elapsed": 0})
        return
    target = "en" if str(payload.get("target") or "").strip().lower() in ("en", "english") else "zh"
    try:
        out = _non_ai_translate(engine, src, target)
        emit({"type": "delta", "text": out})
        emit({"type": "done", "ok": True, "sources": [], "model": label,
              "elapsed": round(time.time() - t0, 1)})
    except _TranslatorError as e:
        emit({"type": "error", "error": str(e)})
        emit({"type": "done", "ok": False, "sources": [], "model": label,
              "elapsed": round(time.time() - t0, 1)})
    except Exception as e:  # noqa: BLE001
        emit({"type": "error", "error": "%s暂时不可用（%s）；可稍后重试，或在翻译框里切换为「AI 模型」。"
                                     % (label, str(e)[:160])})
        emit({"type": "done", "ok": False, "sources": [], "model": label,
              "elapsed": round(time.time() - t0, 1)})


def translate_text(payload):
    """同步翻译接口（报告页课题表单的「中英转换」用）：返回 {"ok": true, "text": 译文, ...}。

    复用阅读助手的翻译能力：engine 为 ai 时才走 AI 模型，engine 为空默认微软翻译（无需配置 AI）；
    其余非 AI 引擎（微软 / CNKI / MyMemory）直接调用公共接口。
    target 为空时按文本自动判断（中文多则译成英文，否则译成中文）。
    """
    p = payload if isinstance(payload, dict) else {}
    src = str(p.get("text") or "").strip()[:8000]
    if not src:
        return {"ok": False, "error": "没有可翻译的文字"}
    tgt_raw = str(p.get("target") or "").strip().lower()
    if tgt_raw in ("en", "english"):
        tgt = "en"
    elif tgt_raw in ("zh", "zh-cn", "zh-hans", "chinese", "中文"):
        tgt = "zh"
    else:
        cjk = len(re.findall(r"[\u3400-\u9fff\uf900-\ufaff]", src))
        lat = len(re.findall(r"[A-Za-z]", src))
        tgt = "en" if cjk >= lat else "zh"
    eng = str(p.get("engine") or "").strip().lower()
    if not eng or eng == "auto":
        eng = "microsoft"   # 默认不依赖 AI：未指定引擎时走微软翻译
    if eng not in ("ai", "llm"):
        label = TRANS_ENGINES.get(eng, eng)
        try:
            out = _non_ai_translate(eng, src, tgt)
        except _TranslatorError as e:
            return {"ok": False, "error": str(e)[:300], "engine": eng}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "engine": eng,
                    "error": "%s暂时不可用（%s）；可在「中英转换引擎」里改选其他翻译方式重试。"
                             % (label, str(e)[:160])}
        out = str(out or "").strip()
        if not out:
            return {"ok": False, "error": "%s没有返回译文" % label, "engine": eng}
        return {"ok": True, "text": out, "target": tgt, "engine": eng, "model": label}
    st = ai_status()
    if not st.get("ok"):
        return {"ok": False, "engine": "ai",
                "error": (st.get("detail") or "未配置可用的 AI 模型") +
                         "；可在「中英转换引擎」里改选「微软翻译」（无需配置 AI），或先配置 AI 模型"}
    settings = load_settings()
    tgt_cn = "英文" if tgt == "en" else "简体中文"
    sys_prompt = TRANSLATE_SYSTEM + "\n\n本次任务：把用户给出的文本翻译成" + tgt_cn + "。"
    try:
        out = _complete(settings, [{"role": "system", "content": sys_prompt},
                                    {"role": "user", "content": src}])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _friendly_error(e, settings), "engine": "ai"}
    out = str(out or "").strip()
    if not out:
        return {"ok": False, "error": "AI 模型没有返回译文", "engine": "ai"}
    return {"ok": True, "text": out, "target": tgt, "engine": "ai", "model": _provider_name(settings)}


# ---------------------------------------------------------------- 设置
def _default_settings():
    cfg = load_config()
    oc = cfg.get("ollama", {}) if isinstance(cfg.get("ollama"), dict) else {}
    return {
        # 独立版只提供在线模型（OpenAI 兼容接口），默认与唯一可选来源均为 openai
        "provider": "openai",
        "temperature": 0.3,
        "num_ctx": 16384,
        "ollama": {
            "host": oc.get("host") or "http://127.0.0.1:11434",
            "model": oc.get("model_chat") or "qwen3:14b",
            "think": bool(oc.get("think", False)),
        },
        "openai": {"base_url": "", "model": "", "api_key": ""},
    }


def _merge_settings(raw):
    base = _default_settings()
    if not isinstance(raw, dict):
        return base
    # 独立版不支持本地模型：旧设置里若记录了 ollama，一律按 openai 处理，引导用户配置在线模型
    base["provider"] = "openai"
    try:
        base["temperature"] = max(0.0, min(1.5, float(raw.get("temperature", base["temperature"]))))
    except (TypeError, ValueError):
        pass
    try:
        base["num_ctx"] = max(2048, min(32768, int(raw.get("num_ctx", base["num_ctx"]))))
    except (TypeError, ValueError):
        pass
    for key in ("ollama", "openai"):
        if isinstance(raw.get(key), dict):
            for k, v in raw[key].items():
                if k in base[key]:
                    base[key][k] = v
    base["ollama"]["host"] = str(base["ollama"].get("host") or "").strip().rstrip("/") or _default_settings()["ollama"]["host"]
    base["ollama"]["model"] = str(base["ollama"].get("model") or "").strip() or _default_settings()["ollama"]["model"]
    base["ollama"]["think"] = bool(base["ollama"].get("think"))
    base["openai"]["base_url"] = str(base["openai"].get("base_url") or "").strip().rstrip("/")
    base["openai"]["model"] = str(base["openai"].get("model") or "").strip()
    base["openai"]["api_key"] = str(base["openai"].get("api_key") or "").strip()
    return base


# ---------------------------------------------------------------- API Key 加密（Windows DPAPI）
# settings.json 不再明文保存外部 API Key：写入磁盘前用 DPAPI（当前 Windows 用户）加密，
# 仅存 api_key_enc（"dpapi:base64"）；读取时在内存中解密。非 Windows 环境自动退回明文。
def _dpapi(data, protect=True):
    import base64  # noqa: F401  (调用方负责编码)
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    bl_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    bl_out = DATA_BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(bl_in), None, None, None, None, 0, ctypes.byref(bl_out))
    if not ok:
        raise OSError("DPAPI 调用失败")
    try:
        return ctypes.string_at(bl_out.pbData, bl_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(bl_out.pbData)


def _encrypt_secret(text):
    import base64
    if os.name != "nt" or not text:
        return ""
    return "dpapi:" + base64.b64encode(_dpapi(text.encode("utf-8"), protect=True)).decode("ascii")


def _decrypt_secret(token):
    import base64
    token = str(token or "")
    if not token:
        return ""
    if token.startswith("dpapi:"):
        if os.name != "nt":
            raise OSError("DPAPI 密文只能在原 Windows 用户下解密")
        return _dpapi(base64.b64decode(token[6:]), protect=False).decode("utf-8", errors="replace")
    return token  # 兼容旧版明文


def load_settings():
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    if isinstance(raw, dict) and isinstance(raw.get("openai"), dict):
        o = raw["openai"]
        if not str(o.get("api_key") or "").strip() and o.get("api_key_enc"):
            try:
                o["api_key"] = _decrypt_secret(o["api_key_enc"])
            except Exception:
                o["api_key"] = ""
    s = _merge_settings(raw)
    try:
        from common import machine_override
        host = str(machine_override().get("ollama_host") or "").strip()
        if host:
            s["ollama"]["host"] = host.rstrip("/")
    except Exception:
        pass
    return s


def public_settings():
    s = load_settings()
    key = s["openai"].get("api_key") or ""
    out = json.loads(json.dumps(s))
    out["openai"]["api_key"] = ""
    out["openai"]["has_key"] = bool(key)
    out["openai"]["key_hint"] = (key[:4] + "…" + key[-4:]) if len(key) >= 10 else ("已保存" if key else "")
    return out


def _ollama_up(host, model=""):
    """检查 Ollama 是否可达，以及（给出 model 时）是否已安装该模型。返回 (ok, detail)。"""
    try:
        r = requests.get(f"{host}/api/tags", timeout=2.5)
        if r.status_code != 200:
            return False, f"Ollama 返回 HTTP {r.status_code}"
        names = []
        try:
            names = [str(m.get("name") or m.get("model") or "") for m in (r.json().get("models") or [])]
        except Exception:
            pass
        if model and names:
            base = model.split(":")[0]
            if not any(n == model or n.startswith(model + ":") or n.split(":")[0] == base for n in names):
                return False, f"Ollama 未找到模型 {model}（已安装：{', '.join(names[:5]) or '无'}）"
        return True, f"本地 Ollama（{model or '默认模型'}）"
    except Exception:
        return False, "Ollama 未启动"


def ai_status():
    """当前 AI 接口是否可用：返回 {ok, detail, provider, model}。

    未配置 / 不可用时流水线仍可抓取文献并生成简报（自动跳过摘要步骤）。
    """
    try:
        s = load_settings()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"读取 AI 设置失败：{e}", "provider": "", "model": ""}
    if s.get("provider") == "openai":
        o = s.get("openai") or {}
        model = str(o.get("model") or "")
        missing = [label for key, label in (("base_url", "Base URL"), ("model", "模型名"), ("api_key", "API Key"))
                   if not str(o.get(key) or "").strip()]
        if missing:
            return {"ok": False, "detail": "未配置 AI 接口（缺少 " + "、".join(missing) + "）",
                    "provider": "openai", "model": model}
        return {"ok": True, "detail": f"OpenAI 兼容接口（{model}）", "provider": "openai", "model": model}
    ol = s.get("ollama") or {}
    host = str(ol.get("host") or "").strip().rstrip("/")
    model = str(ol.get("model") or "").strip()
    if host:
        up, detail = _ollama_up(host, model)
        if up:
            return {"ok": True, "detail": detail, "provider": "ollama", "model": model}
    # 本机便携版 Ollama：存在 ollama.exe 时由流水线的 ensure_ollama 步骤启动后再做摘要
    try:
        from urllib.parse import urlsplit
        h = (urlsplit(host).hostname or "").lower()
    except Exception:
        h = ""
    if host and h in ("127.0.0.1", "localhost", "::1") and (BASE / "ollama" / "ollama.exe").exists():
        return {"ok": True, "detail": f"本地便携版 Ollama（{model}，由流水线启动）",
                "provider": "ollama", "model": model}
    return {"ok": False,
            "detail": "未检测到可用的 AI 接口（本地 Ollama 未启动，且未配置 OpenAI 兼容接口）",
            "provider": "ollama", "model": model}


def ai_available():
    return bool(ai_status().get("ok"))


def _clean_setting_payload(payload, existing):
    """把前端提交的设置合并进已存设置；空 api_key 表示沿用已存的 key。"""
    p = payload if isinstance(payload, dict) else {}
    out = json.loads(json.dumps(existing))
    # 独立版只支持在线模型（OpenAI 兼容接口）
    out["provider"] = "openai"
    for key, field in (("temperature", float), ("num_ctx", int)):
        if p.get(key) not in (None, ""):
            try:
                out[key] = field(p[key])
            except (TypeError, ValueError):
                pass
    out["temperature"] = max(0.0, min(1.5, float(out["temperature"])))
    out["num_ctx"] = max(2048, min(32768, int(out["num_ctx"])))
    for sec in ("ollama", "openai"):
        if isinstance(p.get(sec), dict):
            for k in ("host", "model", "think", "base_url"):
                if k not in p[sec] or p[sec][k] is None:
                    continue
                if k == "think":
                    out[sec][k] = bool(p[sec][k])
                elif str(p[sec][k]).strip():
                    out[sec][k] = str(p[sec][k]).strip()
    # API Key：留空表示沿用已保存的 key；显式 clear_key 才清空
    if isinstance(p.get("openai"), dict):
        new_key = p["openai"].get("api_key")
        if isinstance(new_key, str) and new_key.strip():
            out["openai"]["api_key"] = new_key.strip()
    if p.get("clear_key"):
        out["openai"]["api_key"] = ""
    out["ollama"]["host"] = str(out["ollama"].get("host") or "").strip().rstrip("/")
    out["ollama"]["model"] = str(out["ollama"].get("model") or "").strip()
    out["ollama"]["think"] = bool(out["ollama"].get("think"))
    out["openai"]["base_url"] = str(out["openai"].get("base_url") or "").strip().rstrip("/")
    out["openai"]["model"] = str(out["openai"].get("model") or "").strip()
    out["openai"]["api_key"] = str(out["openai"].get("api_key") or "").strip()
    return _merge_settings(out)


def save_settings(payload):
    with _settings_lock:
        cur = load_settings()
        new = _clean_setting_payload(payload, cur)
        errors = []
        if new["provider"] == "openai":
            if not re.match(r"^https?://", new["openai"]["base_url"]):
                errors.append("OpenAI 兼容接口的 Base URL 需以 http:// 或 https:// 开头")
            if not new["openai"]["model"]:
                errors.append("请填写 OpenAI 兼容接口的模型名")
        if errors:
            return {"ok": False, "error": "；".join(errors)}
        new["updated_at"] = datetime.now().isoformat(timespec="seconds")
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".json.tmp")
        # 落盘版本：密钥只写 DPAPI 密文（api_key_enc），不写明文 api_key
        disk = json.loads(json.dumps(new, ensure_ascii=False))
        key = str(disk.get("openai", {}).get("api_key") or "").strip()
        disk["openai"].pop("api_key", None)
        disk["openai"].pop("api_key_enc", None)
        if key:
            enc = _encrypt_secret(key)
            if enc:
                disk["openai"]["api_key_enc"] = enc
                disk["openai"]["key_enc"] = "dpapi"
            else:
                disk["openai"]["api_key"] = key
        tmp.write_text(json.dumps(disk, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
        return {"ok": True, "settings": public_settings()}


# ---------------------------------------------------------------- LLM 调用
def _provider_name(s):
    if s["provider"] == "openai":
        return s["openai"]["model"] or "openai"
    return s["ollama"]["model"] or "ollama"


def _friendly_error(exc, s):
    if isinstance(exc, requests.exceptions.ConnectionError):
        if s["provider"] == "ollama":
            return (f"无法连接本地 Ollama（{s['ollama']['host']}）：请确认 Ollama 已启动"
                    "（scripts\\start_ollama.bat，或已注册任务计划 LitAssistant-Ollama）。")
        return f"无法连接 AI 接口（{s['openai']['base_url']}）：请检查网络与 Base URL。"
    if isinstance(exc, requests.exceptions.Timeout):
        return "AI 接口响应超时：模型可能仍在加载或问题过长，请稍后重试。"
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        code = exc.response.status_code
        body = ""
        try:
            body = exc.response.text[:300]
        except Exception:
            pass
        if s["provider"] == "ollama" and code == 404:
            return f"Ollama 找不到模型「{s['ollama']['model']}」：请在设置里换成已安装的模型，或先 ollama pull。"
        if code in (401, 403):
            return "AI 接口鉴权失败（401/403）：请检查 API Key 是否正确、是否有该模型权限。"
        return f"AI 接口返回错误（HTTP {code}）：{body or exc}"
    return f"AI 请求失败：{exc}"


def test_connection(payload):
    with _settings_lock:
        cur = load_settings()
    s = _clean_setting_payload(payload or {}, cur)
    t0 = time.time()
    try:
        if s["provider"] == "ollama":
            host = s["ollama"]["host"]
            want = s["ollama"]["model"]
            r = requests.get(f"{host}/api/tags", timeout=6)
            r.raise_for_status()
            models = [m.get("name", "") for m in (r.json().get("models") or [])]
            found = any(m == want or m.split(":")[0] == want or want.split(":")[0] == m for m in models)
            ms = int((time.time() - t0) * 1000)
            if not models:
                return {"ok": False, "error": "本地模型服务已连接，但还没有安装任何模型，请先安装一个模型。", "latency_ms": ms}
            if not found:
                return {"ok": False, "error": f"本地模型服务已连接，但没有模型「{want}」。已安装：{'、'.join(models[:8])}",
                        "models": models[:12], "latency_ms": ms}
            return {"ok": True, "message": f"Ollama 连接正常，模型「{want}」可用（本机共 {len(models)} 个模型）。",
                    "models": models[:12], "latency_ms": ms}
        base = s["openai"]["base_url"]
        key = s["openai"]["api_key"]
        model = s["openai"]["model"]
        if not base or not model:
            return {"ok": False, "error": "请先填写接口地址（Base URL）与模型名。"}
        r = requests.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5, "stream": False},
            timeout=30,
        )
        ms = int((time.time() - t0) * 1000)
        if r.status_code != 200:
            try:
                detail = r.json().get("error", {}).get("message") or r.text[:200]
            except Exception:
                detail = r.text[:200]
            return {"ok": False, "error": f"接口返回 HTTP {r.status_code}：{detail}", "latency_ms": ms}
        return {"ok": True, "message": f"OpenAI 兼容接口连接正常，模型「{model}」可用。", "latency_ms": ms}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _friendly_error(e, s)}


def _stream_ollama(s, messages, emit, deep=False):
    host = s["ollama"]["host"]
    payload = {
        "model": s["ollama"]["model"],
        "messages": messages,
        "stream": True,
        "think": bool(s["ollama"].get("think", False)),
        "options": {"temperature": float(s["temperature"]), "num_ctx": int(s["num_ctx"])},
    }
    with requests.post(f"{host}/api/chat", json=payload, stream=True, timeout=(10, 900 if deep else 300)) as r:
        if r.status_code != 200:
            err = requests.HTTPError(response=r)
            raise err
        for raw in r.iter_lines(decode_unicode=False):
            if not raw:
                continue
            try:
                obj = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if obj.get("error"):
                raise RuntimeError(str(obj["error"])[:300])
            txt = (obj.get("message") or {}).get("content") or ""
            if txt:
                emit({"type": "delta", "text": txt})
            if obj.get("done"):
                break


def _stream_openai(s, messages, emit):
    base = s["openai"]["base_url"]
    payload = {"model": s["openai"]["model"], "messages": messages, "stream": True,
               "temperature": float(s["temperature"])}
    headers = {"Authorization": f"Bearer {s['openai']['api_key']}", "Content-Type": "application/json"}
    with requests.post(f"{base}/chat/completions", headers=headers, json=payload, stream=True, timeout=(15, 300)) as r:
        if r.status_code != 200:
            err = requests.HTTPError(response=r)
            raise err
        for raw in r.iter_lines(decode_unicode=False):
            if not raw:
                continue
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            if obj.get("error"):
                raise RuntimeError(str(obj["error"])[:300])
            choices = obj.get("choices") or []
            if not choices:
                continue
            delta = (choices[0].get("delta") or {}).get("content") or ""
            if delta:
                emit({"type": "delta", "text": delta})


def pipeline_chat(messages, temperature=0.1, num_ctx=8192, model_override=None):
    """周报流水线摘要用：按 data/settings.json 的接口设置调用模型（OpenAI 兼容或 Ollama）。"""
    s = load_settings()
    if s["provider"] == "openai":
        return _complete(dict(s, temperature=temperature), messages)
    model = model_override or s["ollama"]["model"]
    return ollama_chat(messages, model=model, temperature=temperature, num_ctx=num_ctx,
                       think=bool(s["ollama"].get("think", False)), host=s["ollama"]["host"], timeout=420)


def _complete(s, messages):
    """非流式补全（课题方案生成用）。"""
    if s["provider"] == "openai":
        headers = {"Authorization": f"Bearer {s['openai']['api_key']}", "Content-Type": "application/json"}
        r = requests.post(
            f"{s['openai']['base_url']}/chat/completions", headers=headers,
            json={"model": s["openai"]["model"], "messages": messages, "temperature": float(s["temperature"]), "stream": False},
            timeout=300,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    return ollama_chat(messages, model=s["ollama"]["model"], temperature=float(s["temperature"]),
                       num_ctx=int(s["num_ctx"]), think=bool(s["ollama"].get("think", False)),
                       host=s["ollama"]["host"], timeout=420)


# ---------------------------------------------------------------- 文献检索与上下文
def _topic_labels():
    try:
        cfg = load_config()
    except Exception:  # noqa: BLE001
        return {}, {}
    labels = {t.get("name"): (t.get("label") or t.get("name")) for t in cfg.get("topics", [])}
    return cfg, labels


def _article_row(pmid):
    con = ensure_db()
    row = con.execute(
        "SELECT pmid,doi,title,abstract,journal,pub_date,summary_json,relevance,impact_factor,jcr_quartile,"
        "cas_zone,cas_top,tier,topic,authors_json,affiliations_json FROM articles WHERE pmid=?",
        (str(pmid),),
    ).fetchone()
    if not row:
        return None
    keys = ("pmid", "doi", "title", "abstract", "journal", "pub_date", "summary_json", "relevance",
            "impact_factor", "jcr_quartile", "cas_zone", "cas_top", "tier", "topic", "authors_json", "affiliations_json")
    return dict(zip(keys, row))


def _fmt_metrics(r):
    iff = r.get("impact_factor")
    if not iff:
        return "指标未收录"
    return f"IF {iff:g}，JCR {r.get('jcr_quartile') or '?'}，中科院 {r.get('cas_zone') or '?'} 区"


def _fmt_summary(raw):
    try:
        d = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        d = None
    if not isinstance(d, dict):
        return ""
    parts = []
    one = d.get("one_liner")
    if one:
        parts.append(f"一句话：{one}")
    for k, lab in (("question", "研究问题"), ("methods", "方法")):
        if d.get(k):
            parts.append(f"{lab}：{d[k]}")
    fnd = d.get("findings")
    if isinstance(fnd, list) and fnd:
        parts.append("主要发现：" + "；".join(str(x) for x in fnd[:3]))
    elif isinstance(fnd, str) and fnd.strip():
        parts.append("主要发现：" + fnd.strip())
    if d.get("limitations") and str(d.get("limitations")).strip() != "未提及":
        parts.append(f"局限：{d['limitations']}")
    return "；".join(parts)


def _fmt_article(r, labels, abstract_limit=700, full=False):
    lines = []
    tp = labels.get(r.get("topic"), r.get("topic") or "")
    tier = {"main": "主要解读", "supplement": "补充阅读", "excluded": "未列入简报"}.get(r.get("tier"), r.get("tier") or "")
    rel = r.get("relevance")
    head = (f"PMID: {r['pmid']} | 期刊: {r.get('journal') or '?'}（{_fmt_metrics(r)}）| 发表日期: {r.get('pub_date') or '?'}"
            f" | 所属课题: {tp} | 收录档: {tier}")
    if rel is not None:
        head += f" | AI 相关性: {rel:g}/5"
    lines.append(head)
    lines.append("标题: " + (r.get("title") or "").strip())
    authors, affs = load_people(r.get("authors_json"), r.get("affiliations_json"))
    if authors:
        names = [a["name"] for a in authors]
        shown = names if full else names[:3]
        a_txt = "、".join(shown) + ("" if full or len(names) <= 3 else f" 等 {len(names)} 位")
        aff_txt = "；".join(affs[:2]) if full else (affs[0] if affs else "")
        lines.append("作者与单位: " + a_txt + ("｜" + aff_txt if aff_txt else ""))
    summ = _fmt_summary(r.get("summary_json"))
    if summ:
        lines.append("AI 结构化摘要: " + summ)
    ab = (r.get("abstract") or "").strip()
    if ab:
        limit = abstract_limit
        lines.append("PubMed 原文摘要: " + (ab if len(ab) <= limit else ab[:limit] + "…（后略）"))
    else:
        lines.append("PubMed 原文摘要: （库中无摘要）")
    return "\n".join(lines)


_STOP_WORDS = [
    "请问", "请帮我", "帮我", "麻烦", "一下", "这批文献", "这些文献", "文献中", "文献里", "文献", "里面", "其中",
    "关于", "有关", "之间", "有什么", "有哪些", "是什么", "什么", "怎么样", "怎么", "如何", "哪些", "是否",
    "可以", "能不能", "能否", "我们", "你们", "他们", "这个", "那个", "这批", "这批文章", "文章", "论文",
    "关系", "作用", "影响", "联系", "区别", "比较", "总结", "概括", "综述", "介绍", "说明", "说说", "讲讲",
    "吗", "呢", "的", "了", "和", "与", "及", "或", "在", "是", "有", "对", "把", "被", "从", "到", "为", "以", "中", "里", "上", "下", "、", "，", "。", "？", "?", "：", ":",
]


def _tokens(text):
    t = str(text or "").lower()
    for w in sorted(_STOP_WORDS, key=len, reverse=True):
        t = t.replace(w, " ")
    toks = []
    for w in re.findall(r"[a-z0-9][a-z0-9\-]{1,}", t):
        toks.append(w)
    for run in re.findall(r"[\u4e00-\u9fff]+", t):
        if len(run) == 1:
            toks.append(run)
        else:
            for i in range(len(run) - 1):
                toks.append(run[i:i + 2])
    seen, out = set(), []
    for x in toks:
        if x not in seen and x not in _STOP_WORDS:
            seen.add(x)
            out.append(x)
    return out[:24]


def retrieve(question, k=6):
    """按关键词加权的轻量检索：返回最相关的 k 篇文献行。"""
    con = ensure_db()
    rows = con.execute(
        "SELECT pmid,doi,title,abstract,journal,pub_date,summary_json,relevance,impact_factor,jcr_quartile,"
        "cas_zone,cas_top,tier,topic,authors_json,affiliations_json FROM articles "
        "WHERE abstract IS NOT NULL AND length(abstract) > 50"
    ).fetchall()
    keys = ("pmid", "doi", "title", "abstract", "journal", "pub_date", "summary_json", "relevance",
            "impact_factor", "jcr_quartile", "cas_zone", "cas_top", "tier", "topic", "authors_json", "affiliations_json")
    arts = [dict(zip(keys, r)) for r in rows]
    toks = _tokens(question)
    scored = []
    for r in arts:
        title = (r.get("title") or "").lower()
        journal = (r.get("journal") or "").lower()
        summ = (r.get("summary_json") or "").lower()
        abstract = (r.get("abstract") or "").lower()
        authors = (r.get("authors_json") or "").lower()
        sc = 0.0
        for tk in toks:
            if tk in title:
                sc += 6.0
            if tk in summ:
                sc += 3.0
            if tk in abstract:
                sc += 1.5
            if tk in journal:
                sc += 1.0
            if tk in authors:
                sc += 0.5
        sc += float(r.get("relevance") or 0) * 0.15
        scored.append((sc, r))
    picked = [r for sc, r in sorted(scored, key=lambda x: (-x[0], -float(x[1].get("relevance") or 0), x[1].get("pmid") or ""))
              if sc > 0.15][:k]
    if len(picked) < k:
        chosen = {r["pmid"] for r in picked}
        by_date = sorted(arts, key=lambda r: (r.get("pub_date") or ""), reverse=True)
        extra = sorted(by_date, key=lambda r: -float(r.get("relevance") or 0))
        for r in extra:
            if r["pmid"] not in chosen:
                picked.append(r)
                chosen.add(r["pmid"])
            if len(picked) >= k:
                break
    return picked


def _norm_history(hist, budget=6000):
    """保留最近若干轮对话，按总字符预算截断，避免长对话挤掉文献材料。"""
    out = []
    if not isinstance(hist, list):
        return out
    used = 0
    for m in reversed(hist[-8:]):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = str(m.get("content") or "").strip()[:2500]
        if role not in ("user", "assistant") or not content:
            continue
        if used + len(content) > budget:
            break
        out.append({"role": role, "content": content})
        used += len(content)
    return list(reversed(out))


def build_chat(payload):
    """返回 (messages, sources, error)。"""
    settings = load_settings()
    raw_mode = str(payload.get("mode") or "").strip().lower()
    if raw_mode == "translate":
        # 阅读助手「翻译」：只译选中片段，不带入文献原文/摘要/标注，避免上下文干扰与额外 token
        src = str(payload.get("text") or payload.get("question") or "").strip()[:8000]
        if not src:
            return None, None, "没有可翻译的文字"
        target = "英文" if str(payload.get("target") or "").strip().lower() in ("en", "english") else "简体中文"
        sys = TRANSLATE_SYSTEM + "\n\n本次任务：把用户给出的文本翻译成" + target + "。"
        return [{"role": "system", "content": sys}, {"role": "user", "content": src}], [], None
    mode = "reader" if raw_mode == "reader" else "library"
    question = str(payload.get("question") or "").strip()[:4000]
    if not question:
        return None, None, "问题不能为空"
    deep = bool(payload.get("deep"))
    fulltext_txt = str(payload.get("fulltext") or "")[:16000]
    note_list = payload.get("notes") if isinstance(payload.get("notes"), list) else []
    history = _norm_history(payload.get("history"), budget=8000 if deep else 6000)
    cfg, labels = _topic_labels()
    if mode == "reader":
        pmid = str(payload.get("pmid") or "").strip()
        r = _article_row(pmid)
        if not r:
            return None, None, f"库中没有 PMID {pmid} 这篇文献"
        ctx = "【用户正在阅读的文献】\n" + _fmt_article(r, labels, abstract_limit=4000 if deep else 2400, full=True)
        sys = (system_base() + (DEEP_INSTRUCTION if deep else "") + "\n\n请围绕下面这一篇文献回答用户的问题（可多轮追问）；"
               "问题超出这篇文献的信息时，明确写“这篇文献未提供”，不要编造，也不要引入未经材料支持的文献内容。\n\n" + ctx)
        if fulltext_txt:
            sys += "\n\n【界面内原文正文（节选，来自用户正在读的页面）】\n" + fulltext_txt
        if note_list:
            lines = []
            for n in note_list[:30]:
                if not isinstance(n, dict):
                    continue
                q = str(n.get("quote") or "").strip()[:600]
                note = str(n.get("note") or "").strip()[:600]
                if q or note:
                    lines.append("- 标注原文：" + (q or "（无原文片段）") + ("｜笔记：" + note if note else ""))
            if lines:
                sys += "\n\n【用户在这篇文献上做的标注】\n" + "\n".join(lines)
            sys += "\n回答可结合原文正文与标注；超出这些材料的内容要明确说明，不要补写。"
        sources = [{"pmid": r["pmid"], "title": r.get("title") or "", "journal": r.get("journal") or ""}]
        return [{"role": "system", "content": sys}] + history + [{"role": "user", "content": question}], sources, None

    picked = retrieve(question, k=10 if deep else 8)
    con = ensure_db()
    total = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    blocks = [f"【材料 {i + 1}】\n" + _fmt_article(r, labels, abstract_limit=1400 if deep else 900)
              for i, r in enumerate(picked)]
    ctx = "\n\n".join(blocks) if blocks else "（库中暂无带摘要的文献）"
    sys = ((system_base() + (DEEP_INSTRUCTION if deep else "")) + "\n\n以下是从本地文献库（共 " + str(total) + " 篇）中按问题关键词挑选的最相关 "
           + str(len(picked)) + " 篇文献。请综合这些材料回答；引用时用 [PMID:编号] 标注。材料不足以回答时直说。\n\n" + ctx)
    sources = [{"pmid": r["pmid"], "title": r.get("title") or "", "journal": r.get("journal") or ""} for r in picked]
    return [{"role": "system", "content": sys}] + history + [{"role": "user", "content": question}], sources, None


def chat_stream(payload, emit):
    """流式对话：emit({"type": "delta"|"error"|"done", ...})。"""
    payload = payload or {}
    if str(payload.get("mode") or "").strip().lower() == "translate":
        # 非 AI 翻译路径：微软翻译 / CNKI / MyMemory，直接返回译文，不读取也不依赖 AI 模型设置
        engine = str(payload.get("engine") or "").strip().lower()
        if not engine or engine == "auto":
            engine = "microsoft"   # 默认不依赖 AI：未指定引擎时走微软翻译
        if engine not in ("ai", "llm"):
            _run_non_ai_translate(payload, engine, emit)
            return
    deep = bool(payload.get("deep"))
    settings = load_settings()
    if deep:
        settings = dict(settings)
        settings["num_ctx"] = max(int(settings.get("num_ctx") or 0), 16384)
        if settings.get("provider") == "ollama":
            settings["ollama"] = dict(settings.get("ollama") or {})
            settings["ollama"]["think"] = True   # qwen3 混合模型：深度模式启用推理
    model = _provider_name(settings)
    t0 = time.time()
    try:
        messages, sources, err = build_chat(payload)
        if err:
            emit({"type": "error", "error": err})
            emit({"type": "done", "ok": False, "sources": [], "model": model, "elapsed": 0})
            return
        try:
            if settings["provider"] == "openai":
                _stream_openai(settings, messages, emit)
            else:
                _stream_ollama(settings, messages, emit, deep=deep)
            emit({"type": "done", "ok": True, "sources": sources, "model": model,
                  "elapsed": round(time.time() - t0, 1)})
        except Exception as e:  # noqa: BLE001
            emit({"type": "error", "error": _friendly_error(e, settings)})
            emit({"type": "done", "ok": False, "sources": sources, "model": model,
                  "elapsed": round(time.time() - t0, 1)})
    except Exception as e:  # noqa: BLE001
        emit({"type": "error", "error": f"服务内部错误：{e}"})
        emit({"type": "done", "ok": False, "sources": [], "model": model, "elapsed": round(time.time() - t0, 1)})


# ---------------------------------------------------------------- 课题共建
def _parse_json(text):
    t = str(text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, flags=re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None


SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{2,39}$")


def _slug(s):
    s = re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")
    s = re.sub(r"_+", "_", s)
    if not s or not s[0].isalpha():
        s = ("topic_" + s) if s else "new_topic"
    return s[:40]


def _clamp_int(v, lo, hi, default):
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


PROPOSAL_PROMPT = """请为下面的“文献追踪课题”设计一套可直接写入配置的方案。只输出一个 JSON 对象，不要 markdown 代码块、不要解释文字。

JSON 字段：
{
  "name": "英文小写下划线标识，如 meningeal_lymphatics_aging",
  "label": "中文显示名，4-10 个字",
  "focus": "关注点，用于给文献打相关性分：写清研究对象、机制关键词与边界，80-160 字",
  "query": "PubMed 检索式（英文单行）：用 [tiab]/[ti]/[Mesh]/[ta]/[pt] 等字段标签，AND/OR/NOT 与括号；必须包含主题词、衰老相关词，并按需排除综述快讯、勘误、评论等",
  "pubmed_reldate_days": 14,
  "max_results": 40,
  "section_tag": "章节短标签，2-8 个字",
  "section_note": "章节导语，一句话说明这个方向为什么值得看、与主课题的关系，40-80 字",
  "rationale": "选题理由，2-3 句，说明与主课题（{PRIMARY}）的关系与可迁移价值",
  "query_note": "检索式设计说明：覆盖了哪些核心词、排除了什么，1-2 句"
}

要求：
1. 该课题是主课题的补充（role 固定为 secondary），不要与已有课题重复；若想法与已有课题接近，要调整角度形成差异。
2. 检索式要平衡查全与查准：核心词用 OR 展开同义词，用 AND 连接不同概念组；排除项用 NOT 并加括号；避免过于宽泛导致命中几百篇。
3. 回看天数默认 14（范围 7-60），每组最多条数默认 40（范围 5-80）。
4. 全部内容使用简体中文（检索式与 name 除外）。

已有课题：
{EXISTING}

用户想法：
{IDEA}
"""


def _existing_topics_brief(cfg):
    out = []
    for t in cfg.get("topics", []):
        out.append(f"- {t.get('name')}（{t.get('label')}，{t.get('role', 'secondary')}）：{str(t.get('focus') or '')[:80]}")
    return "\n".join(out)


def propose_topic(payload):
    idea = str((payload or {}).get("idea") or "").strip()[:2000]
    if len(idea) < 2:
        return {"ok": False, "error": "请先描述你的课题想法（例如关注的方向、机制或应用场景）。"}
    # 未配置 / 不可用的 AI 模型：立即返回可操作的提示（不要等请求超时）；
    # 新增课题本身不依赖 AI，可改用手动填写并直接保存（action=manual 供前端引导）。
    st = ai_status()
    if not st.get("ok"):
        detail = str(st.get("detail") or "").strip()
        return {"ok": False, "action": "manual",
                "error": "未配置可用的 AI 模型" + ("（" + detail + "）" if detail else "") +
                         "。可点「＋ 新增课题」手动填写并直接保存，不需要 AI。"}
    settings = load_settings()
    cfg, _ = _topic_labels()
    messages = [
        {"role": "system", "content": "你是生物医学文献检索与课题设计专家，熟悉 PubMed 字段标签与 MeSH，输出必须是严格 JSON。"},
        {"role": "user", "content": PROPOSAL_PROMPT.replace("{EXISTING}", _existing_topics_brief(cfg)).replace("{IDEA}", idea).replace("{PRIMARY}", _topic_context()[0])},
    ]
    try:
        raw = _complete(settings, messages)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _friendly_error(e, settings)}
    data = _parse_json(raw)
    if not isinstance(data, dict):
        messages.append({"role": "assistant", "content": raw or ""})
        messages.append({"role": "user", "content": "上次输出不是合法 JSON。请只输出一个 JSON 对象，不要任何其他文字。"})
        try:
            raw2 = _complete(settings, messages)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": _friendly_error(e, settings)}
        data = _parse_json(raw2)
    if not isinstance(data, dict):
        return {"ok": False, "error": "模型返回的方案格式不对，请重试，或换个说法再描述一次。"}

    existing_names = {t.get("name") for t in cfg.get("topics", [])}
    name = _slug(data.get("name") or data.get("label") or idea[:20])
    base_name, n = name, 2
    while name in existing_names:
        name = f"{base_name}_{n}"
        n += 1
    label = str(data.get("label") or "").strip()[:24] or idea[:10]
    query = str(data.get("query") or "")
    query = re.sub(r"```[a-z]*", "", query, flags=re.I).replace("```", "")
    query = re.sub(r"\s+", " ", query).strip()
    proposal = {
        "name": name,
        "role": "secondary",
        "label": label,
        "focus": str(data.get("focus") or "").strip()[:500],
        "query": query,
        "pubmed_reldate_days": _clamp_int(data.get("pubmed_reldate_days"), 7, 60, 14),
        "max_results": _clamp_int(data.get("max_results"), 5, 80, 40),
        "section_tag": str(data.get("section_tag") or label)[:20],
        "section_note": str(data.get("section_note") or "").strip()[:200],
        "rationale": str(data.get("rationale") or "").strip()[:600],
        "query_note": str(data.get("query_note") or "").strip()[:400],
    }
    warnings = _query_warnings(query)
    if not proposal["focus"]:
        warnings.append("关注点为空：相关性评分可能不准，建议补充。")
    return {"ok": True, "proposal": proposal, "warnings": warnings, "model": _provider_name(settings)}


def _query_warnings(query):
    """只提示会导致 PubMed 无法解析的语法问题。
    字段标签 / AND 组合等启发式不再展示给用户：普通用户不手写检索式，
    检索式由表单里的「主要内容 + 选项」自动生成（或由 AI 生成），
    是否搜到 / 搜得太多改为在 test_topic_query 里用命中数量给出可操作的建议。
    """
    w = []
    if query.count("(") != query.count(")"):
        w.append("检索式里的括号没有成对，PubMed 可能无法识别。")
    if query.count('"') % 2 != 0:
        w.append("检索式里的英文双引号没有成对。")
    return w


_QSPEC_DOC_TYPES = ("any", "review", "article", "clinical", "rct")


def _clean_query_spec(spec):
    """保存表单里「主要内容 + 选项」的原始选择（用于下次编辑时回填表单）；
    只保留白名单字段，避免把任意内容写进 config.json。"""
    if not isinstance(spec, dict):
        return None
    out = {}
    for k in ("keywords", "extra"):
        v = re.sub(r"\s+", " ", str(spec.get(k) or "")).strip()[:600]
        if v:
            out[k] = v
    for k in ("english_only", "exclude_misc", "free_fulltext", "mesh"):
        out[k] = bool(spec.get(k))
    dt = str(spec.get("doc_type") or "any").strip().lower()[:12]
    out["doc_type"] = dt if dt in _QSPEC_DOC_TYPES else "any"
    return out if (out.get("keywords") or out.get("extra")) else None


def _esearch_count(term, retmax, reldate):
    params = {"db": "pubmed", "term": term, "retmax": retmax, "sort": "pub_date", "retmode": "json",
              "tool": "LitAssistant"}
    if reldate:
        params["reldate"] = reldate
        params["datetype"] = "edat"
    last = None
    for attempt in range(4):
        r = requests.get(f"{fetch_pubmed.EUTILS}/esearch.fcgi", params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(2 + 2 * attempt)
            last = r
            continue
        r.raise_for_status()
        res = r.json().get("esearchresult", {})
        try:
            count = int(res.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        return count, res.get("idlist") or []
    if last is not None:
        last.raise_for_status()
    return 0, []


def test_topic_query(payload):
    p = payload or {}
    query = re.sub(r"\s+", " ", str(p.get("query") or "")).strip()
    if len(query) < 3:
        return {"ok": False, "error": "检索关键词为空"}
    if len(query) > 4000:
        return {"ok": False, "error": "检索关键词过长（上限 4000 字符）"}
    days = _clamp_int(p.get("days"), 1, 365, 14)
    try:
        count, ids = _esearch_count(query, 5, days)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"PubMed 检索失败：{e}"}
    items = []
    if ids:
        try:
            arts = fetch_pubmed.efetch(ids)
            cfg, labels = _topic_labels()
            filters = cfg.get("filters", {})
            memo = {}
            for a in arts[:5]:
                tier = reason = ""
                try:
                    m, tier, reason = fetch_pubmed.enrich(a, filters, memo)
                except Exception:  # noqa: BLE001
                    m = None
                items.append({
                    "pmid": a.get("pmid"), "title": a.get("title"), "journal": a.get("journal"),
                    "pub_date": a.get("pub_date"), "doi": a.get("doi"),
                    "impact_factor": (m or {}).get("impact_factor"), "jcr_quartile": (m or {}).get("jcr_quartile"),
                    "cas_zone": (m or {}).get("cas_zone"), "tier": tier, "tier_reason": reason,
                })
        except Exception as e:  # noqa: BLE001
            warns = _query_warnings(query) + [f"命中 {count} 篇，但读取前 5 篇详情失败：{e}"]
            return {"ok": True, "count": count, "days": days, "items": [], "warnings": warns}
    warnings = _query_warnings(query)
    if count == 0:
        warnings.append(f"近 {days} 天没有搜到文献：可以把「回看天数」调大（如 30 或 60 天），"
                        "或在「主要内容 / 限定词」里补充同义词、换一种英文写法后再试；仍可直接保存。")
    elif count > 150:
        warnings.append(f"近 {days} 天共搜到 {count} 篇，数量偏多：可以在「限定词」里加一个更具体的词，"
                        "或把「文献类型」限定为综述 / 原创研究。")
    return {"ok": True, "count": count, "days": days, "items": items, "warnings": warnings}


def list_topics():
    """列出 config.json 里所有课题（供课题助手编辑 / 删除）。"""
    try:
        with _topic_lock:
            cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"读取课题设置失败：{e}"}
    out = []
    for i, t in enumerate(cfg.get("topics", []) or []):
        role = t.get("role") or ("primary" if i == 0 else "secondary")
        out.append({
            "name": t.get("name") or "",
            "label": t.get("label") or t.get("name") or "",
            "role": role,
            "is_primary": role == "primary",
            "focus": t.get("focus") or "",
            "query": t.get("query") or "",
            "pubmed_reldate_days": _clamp_int(t.get("pubmed_reldate_days"), 7, 60, 14),
            "max_results": _clamp_int(t.get("max_results"), 5, 80, 40),
            "section_tag": t.get("section_tag") or "",
            "section_note": t.get("section_note") or "",
            "query_spec": t.get("query_spec") if isinstance(t.get("query_spec"), dict) else None,
        })
    return {"ok": True, "topics": out}


def _mirror_guard():
    """云同步副本（笔记本）上不允许改课题：config.json 由主电脑快照单向覆盖。"""
    try:
        import cloud_sync
        if cloud_sync.is_mirror():
            return {"ok": False, "error": "当前是云同步副本（笔记本）：课题方案请在主电脑上修改，改动会自动同步到本机"}
    except Exception:
        pass
    return None


def _save_topics_raw(raw, cfg, topics):
    """写回 config.json（先把原内容备份到 data/backups），返回备份路径。"""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    backup = BACKUP_DIR / f"config_{ts}.json"
    n = 1
    while backup.exists():
        backup = BACKUP_DIR / f"config_{ts}_{n}.json"
        n += 1
    backup.write_text(raw, encoding="utf-8")
    cfg["topics"] = topics
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_FILE)
    return str(backup)


def delete_topic(payload):
    """从 config.json 删除一个课题（主课题也可删除，但至少保留一个课题）；删除前自动备份。
    删除的是主课题时，自动把剩余列表中的第一个课题提升为主课题。"""
    blocked = _mirror_guard()
    if blocked:
        return blocked
    name = str((payload or {}).get("name") or "").strip()
    if not name:
        return {"ok": False, "error": "缺少要删除的课题"}
    with _topic_lock:
        try:
            raw = CONFIG_FILE.read_text(encoding="utf-8")
            cfg = json.loads(raw)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"读取课题设置失败：{e}"}
        topics = cfg.get("topics", []) or []
        idx = next((i for i, t in enumerate(topics) if t.get("name") == name), None)
        if idx is None:
            return {"ok": False, "error": "课题不存在（可能已被删除），请刷新列表"}
        if len(topics) <= 1:
            return {"ok": False, "error": "至少需要保留一个课题：请先新增一个课题，再删除当前这个"}
        role = topics[idx].get("role") or ("primary" if idx == 0 else "secondary")
        removed = topics.pop(idx)
        new_primary = None
        has_primary = any((t.get("role") or ("primary" if i == 0 else "secondary")) == "primary"
                          for i, t in enumerate(topics))
        if role == "primary" or not has_primary:
            topics[0]["role"] = "primary"
            for t in topics[1:]:
                if (t.get("role") or "") == "primary":
                    t["role"] = "secondary"
            new_primary = {"name": topics[0].get("name"),
                           "label": topics[0].get("label") or topics[0].get("name")}
        backup = _save_topics_raw(raw, cfg, topics)
        if new_primary:
            msg = f"已删除主课题「{removed.get('label') or name}」；「{new_primary['label']}」已自动设为主课题（原有设置已备份）。"
        else:
            msg = "已删除该课题（原有设置已备份）；之后的文献收集不再包含它。"
        return {"ok": True, "name": name, "label": removed.get("label") or name,
                "topics_count": len(topics), "new_primary": new_primary, "backup": backup, "message": msg}


def set_primary_topic(payload):
    """把任意课题设为主课题（决定简报核心与优先级）；原主课题自动改为补充课题并排到后面。"""
    blocked = _mirror_guard()
    if blocked:
        return blocked
    name = str((payload or {}).get("name") or "").strip()
    if not name:
        return {"ok": False, "error": "缺少要设为主课题的课题"}
    with _topic_lock:
        try:
            raw = CONFIG_FILE.read_text(encoding="utf-8")
            cfg = json.loads(raw)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"读取课题设置失败：{e}"}
        topics = cfg.get("topics", []) or []
        idx = next((i for i, t in enumerate(topics) if t.get("name") == name), None)
        if idx is None:
            return {"ok": False, "error": "课题不存在（可能已被删除），请刷新列表"}

        def _role(i, t):
            return t.get("role") or ("primary" if i == 0 else "secondary")

        cur_idx = next((i for i, t in enumerate(topics) if _role(i, t) == "primary"), 0)
        if cur_idx == idx:
            return {"ok": True, "name": name, "label": topics[idx].get("label") or name,
                    "changed": False, "topics_count": len(topics),
                    "message": "该课题已经是主课题"}
        old_primary = {"name": topics[cur_idx].get("name"),
                       "label": topics[cur_idx].get("label") or topics[cur_idx].get("name")}
        for i, t in enumerate(topics):
            t["role"] = "primary" if i == idx else "secondary"
        target = topics.pop(idx)
        topics.insert(0, target)  # 主课题固定排在最前，保证简报与抓取优先级
        backup = _save_topics_raw(raw, cfg, topics)
        new_label = target.get("label") or name
        return {"ok": True, "name": name, "label": new_label, "changed": True,
                "previous_primary": old_primary, "topics_count": len(topics), "backup": backup,
                "message": f"已将「{new_label}」设为主课题；原主课题「{old_primary['label']}」改为补充课题。"}


def update_primary_topic(payload):
    """首次向导 / 设置中心：只修改主课题的显示名与关注点（其余字段保留）。"""
    blocked = _mirror_guard()
    if blocked:
        return blocked
    p = payload or {}
    label = str(p.get("label") or "").strip()[:24]
    focus = str(p.get("focus") or "").strip()[:500]
    if len(label) < 2:
        return {"ok": False, "error": "主课题显示名至少 2 个字"}
    if len(focus) < 5:
        return {"ok": False, "error": "请填写主课题关注点（至少 5 个字）"}
    with _topic_lock:
        try:
            raw = CONFIG_FILE.read_text(encoding="utf-8")
            cfg = json.loads(raw)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"读取课题设置失败：{e}"}
        topics = cfg.get("topics", []) or []
        if not topics:
            return {"ok": False, "error": "还没有任何课题"}
        idx = next((i for i, t in enumerate(topics)
                    if (t.get("role") or ("primary" if i == 0 else "secondary")) == "primary"), 0)
        topics[idx]["label"] = label
        topics[idx]["focus"] = focus
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        (BACKUP_DIR / f"config_{ts}.json").write_text(raw, encoding="utf-8")
        cfg["topics"] = topics
        tmp = CONFIG_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
        return {"ok": True, "name": topics[idx].get("name"), "label": label}


def save_topic(payload):
    """新增课题；payload 带 orig_name 时改为编辑该已有课题（主课题不允许改英文标识）。"""
    blocked = _mirror_guard()
    if blocked:
        return blocked
    p = payload or {}
    orig = str(p.get("orig_name") or "").strip()
    name = str(p.get("name") or "").strip()
    label = str(p.get("label") or "").strip()[:24]
    focus = str(p.get("focus") or "").strip()[:500]
    query = re.sub(r"\s+", " ", str(p.get("query") or "")).strip()
    tag = str(p.get("section_tag") or "").strip()[:20]
    note = str(p.get("section_note") or "").strip()[:200]
    days = _clamp_int(p.get("pubmed_reldate_days"), 7, 60, 14)
    max_results = _clamp_int(p.get("max_results"), 5, 80, 40)
    spec = _clean_query_spec(p.get("query_spec"))
    errs = []
    if not SLUG_RE.match(name):
        errs.append("名称需为 3-40 位英文小写字母、数字或下划线，且以字母开头")
    if len(label) < 2:
        errs.append("显示标签至少 2 个字")
    if len(query) < 10:
        errs.append("PubMed 检索式为空或过短")
    if len(focus) < 5:
        errs.append("请填写关注点（用于相关性评分）")
    if errs:
        return {"ok": False, "error": "；".join(errs)}
    with _topic_lock:
        raw = CONFIG_FILE.read_text(encoding="utf-8")
        cfg = json.loads(raw)
        topics = cfg.get("topics", []) or []
        idx = None
        if orig:
            idx = next((i for i, t in enumerate(topics) if t.get("name") == orig), None)
            if idx is None:
                return {"ok": False, "error": f"要修改的课题「{orig}」不存在（可能已被删除），请刷新课题列表"}
        others = [t for i, t in enumerate(topics) if i != idx]
        if any(t.get("name") == name for t in others):
            return {"ok": False, "error": f"课题代号「{name}」已存在，请换一个"}
        if any((t.get("label") or "").strip() == label for t in others):
            return {"ok": False, "error": f"显示名称「{label}」与已有课题重复，请稍作修改"}
        if idx is not None:
            old = topics[idx]
            old_role = old.get("role") or ("primary" if idx == 0 else "secondary")
            if old_role == "primary" and name != old.get("name"):
                return {"ok": False, "error": "主课题的课题代号不可修改，其余内容可以修改"}
            topic = dict(old)
            topic.update({
                "name": name, "role": old_role, "label": label, "section_tag": tag,
                "focus": focus, "query": query, "pubmed_reldate_days": days,
                "max_results": max_results, "section_note": note,
            })
            if spec:
                topic["query_spec"] = spec
            else:
                topic.pop("query_spec", None)
            topics[idx] = topic
            action = "updated"
        else:
            topic = {
                "name": name,
                "role": "secondary",
                "label": label,
                "section_tag": tag or label,
                "focus": focus,
                "query": query,
                "pubmed_reldate_days": days,
                "max_results": max_results,
                "section_note": note or "自建补充课题：作为机制类比与方法借鉴。",
            }
            if spec:
                topic["query_spec"] = spec
            topics.append(topic)
            action = "created"
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        backup = BACKUP_DIR / f"config_{ts}.json"
        backup.write_text(raw, encoding="utf-8")
        cfg["topics"] = topics
        tmp = CONFIG_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
        return {"ok": True, "action": action, "updated": action == "updated",
                "name": name, "label": label, "topics_count": len(topics),
                "backup": str(backup),
                "message": ("已更新课题（原有设置已备份）。" if action == "updated"
                            else "已保存课题（原有设置已备份）。") +
                           "之后的文献收集会自动使用；想立即生效，点「立即收集文献并刷新简报」。"}
