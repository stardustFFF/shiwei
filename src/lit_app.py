"""LitAssistant 统一桌面程序（Edge 应用模式 + CDP 桥接）。

不再依赖 pywebview / WebView2 控件：用系统 Edge 的 --app 模式打开独立窗口，
保证主界面与出版商原网页都能稳定渲染（顶层页面，不受 X-Frame-Options 限制）；
通过 CDP 注入桥接脚本与批注浮层，所有数据接口复用本机 8766 服务。

用法：
    LitAssistant.exe                 启动主窗口（文献简报）
    LitAssistant.exe --service       启动本地 8766 服务
    LitAssistant.exe --reset-profile 备份并重建 Edge 配置后启动
    LitAssistant.exe --reset-data    清空当前数据目录里的课题配置与用户数据后退出（安装器/卸载器调用）
"""
import ctypes
import json
import os
import secrets
from ctypes import wintypes
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests
import websocket

_env_base = (os.environ.get("LITASSISTANT_BASE") or "").strip()
if getattr(sys, "frozen", False):
    BASE = Path(_env_base) if _env_base else None
else:
    BASE = Path(_env_base) if _env_base else Path(__file__).resolve().parent.parent

# product 模块与 lit_app 同在 src 目录：源码运行先把它所在目录放进 sys.path 再解析数据根
_src_dir = Path(__file__).resolve().parent
if str(_src_dir) not in sys.path:
    sys.path.insert(0, str(_src_dir))
import product  # noqa: E402

if not BASE:
    BASE = product.resolve_data_root()
BASE = Path(BASE)
os.environ["LITASSISTANT_BASE"] = str(BASE)
if (BASE / "src").is_dir() and str(BASE / "src") not in sys.path:
    sys.path.insert(0, str(BASE / "src"))

import fulltext  # noqa: E402
from inject_panel import INJECT_JS  # noqa: E402

SERVICE = "http://127.0.0.1:8766"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]
PROFILE = BASE / "data" / "edge-profile"
FIXED_PORTS = [(48774, 48775), (18776, 18777), (39661, 39662)]
CDP_PORT = 0
BRIDGE_PORT = 0
RUNNING = True
_token = ""
BRIDGE_TOKEN = secrets.token_hex(16)
EMBED_STATE = {}          # pmid -> {"hwnd":..., "stop":[False], "last":...}
EMBED_HWNDS = {}          # 兼容别名：pmid -> hwnd
EMBED_TARGET = {}         # pmid -> 内嵌原网页的 CDP 页面目标 id（用于后退/前进/刷新，导航后不变）
STANDALONE_TARGET = {}    # pmid -> 独立窗口的 CDP 页面目标 id（独立窗口内浮层读 PDF 选区用）
EMBED_RECT = None         # 前端 ResizeObserver 推送的 #ftEmbed 目标矩形
_embed_wake = threading.Event()
EMBED_WRITES = [0]
_OPEN_SEQ = {}            # pmid -> 当前打开序号，避免并发打开时旧线程回写状态
_CDP_SESSION = {}
_CDP_LOCK = threading.Lock()
_CDP_ID = [0]


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _port_free(port):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _pick_ports():
    for cdp, bridge in FIXED_PORTS:
        if _port_free(cdp) and _port_free(bridge):
            return cdp, bridge
    return _free_port(), _free_port()


def _already_running():
    if os.environ.get("LITASSISTANT_FORCE_START") == "1":
        return False   # 切换数据根后的自我重启：跳过「已有实例」判断
    ports = [bridge for _cdp, bridge in FIXED_PORTS]
    try:
        info = json.loads((BASE / "data" / "bridge_info.json").read_text(encoding="utf-8"))
        if info.get("bridge"):
            ports.append(info["bridge"])
    except Exception:
        pass
    for port in ports:
        try:
            r = requests.get("http://127.0.0.1:%d/health" % port, timeout=1.5).json()
            if r.get("ok"):
                return True
        except Exception:
            continue
    return False


def _close_old_windows():
    """关闭旧版本遗留的本程序窗口（随机端口），避免指向已失效桥接的孤儿页。"""
    try:
        info = json.loads((BASE / "data" / "bridge_info.json").read_text(encoding="utf-8"))
        old_cdp = info.get("cdp")
        if not old_cdp or old_cdp == CDP_PORT:
            return
        ts = requests.get("http://127.0.0.1:%d/json/list" % old_cdp, timeout=2).json()
        v = requests.get("http://127.0.0.1:%d/json/version" % old_cdp, timeout=2).json()
        bws = v.get("webSocketDebuggerUrl")
        if not bws:
            return
        for tg in ts:
            u = tg.get("url") or ""
            if tg.get("type") == "page" and any(
                    k in u for k in ("litdesk=1", "digest_", "read.html", "pubmed.ncbi", "wiley")):
                _cdp_call(bws, "Target.closeTarget", {"targetId": tg.get("id")}, timeout=2)
    except Exception:
        pass


def _edge():
    for p in EDGE_CANDIDATES:
        if Path(p).exists():
            return p
    return ""


def _headers():
    global _token
    if not _token:
        try:
            _token = (requests.get(SERVICE + "/api/token", timeout=5).json() or {}).get("token", "")
        except Exception:
            _token = ""
    return {"X-Lit-Token": _token} if _token else {}


def _service_alive(timeout=1.0):
    try:
        r = requests.get(SERVICE + "/api/ping", timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


def _svc_log(msg):
    """服务拉起诊断日志（data/service_spawn.log）；仅用于排查冷启动拉不起 --service 的情况。"""
    try:
        with open(BASE / "data" / "service_spawn.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _service_inproc():
    """兜底：在当前进程内以守护线程托管 8766 服务，保证界面 / 标注 / 阅读助手可用。"""
    try:
        import serve_digest
        return bool(serve_digest.start_background("0.0.0.0", 8766))
    except Exception:
        _svc_log("inproc error: " + traceback.format_exc()[-400:])
        return False


def ensure_service():
    if _service_alive():
        return True
    env = dict(os.environ)
    env["LITASSISTANT_BASE"] = str(BASE)
    cmd = ([sys.executable, "--service"] if getattr(sys, "frozen", False)
           else [sys.executable, str(BASE / "src" / "serve_digest.py")])
    p = None
    flags = 0
    for nm in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= int(getattr(subprocess, nm, 0) or 0)
    try:
        p = subprocess.Popen(cmd, cwd=str(BASE), env=env,
                             stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=flags)
        _svc_log("spawn pid=%s cmd=%r" % (p.pid, cmd))
    except Exception as e:
        _svc_log("spawn error: %r" % (e,))
        p = None
    for _ in range(14):          # 最多约 11 秒
        time.sleep(0.3)
        if _service_alive(0.8):
            _svc_log("service alive (child)")
            return True
        if p is not None and p.poll() is not None:
            _svc_log("child exited rc=%s" % p.returncode)
            break
    # 独立子进程拉不起来（或启动即退出）：改为当前进程内托管
    if _service_inproc():
        for _ in range(12):
            time.sleep(0.3)
            if _service_alive(0.8):
                _svc_log("service alive (inproc)")
                return True
    _svc_log("service unavailable")
    return False


def latest_digest():
    files = sorted((BASE / "reports").glob("digest_*.html"))
    return files[-1] if files else None


def _reset_profile():
    if not PROFILE.exists():
        return
    bak = BASE / "data" / ("edge-profile.bak-" + time.strftime("%Y%m%d-%H%M%S"))
    try:
        PROFILE.rename(bak)
    except Exception as e:
        print("[lit] 重置配置失败：%s" % e, file=sys.stderr)


def _fatal(msg):
    try:
        p = BASE / "data" / "desktop_error.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass
    try:
        ctypes.windll.user32.MessageBoxW(0, msg[:800], "拾微 启动失败", 0x10)
    except Exception:
        pass


_U32 = ctypes.windll.user32
_GDI = ctypes.windll.gdi32
try:
    _DWM = ctypes.windll.dwmapi
    _DWM.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    _DWM.DwmSetWindowAttribute.restype = ctypes.c_long
except Exception:
    _DWM = None
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_NONE = 1
GWL_STYLE = -16
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
SWP_NOACTIVATE = 0x0010
SWP_DEFERERASE = 0x2000
_LRES = ctypes.c_ssize_t
_U32.GetWindowLongPtrW.restype = _LRES
_U32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_U32.SetWindowLongPtrW.restype = _LRES
_U32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, _LRES]
_U32.SetWindowRgn.restype = ctypes.c_int
_U32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
_GDI.CreateRectRgn.restype = wintypes.HRGN
_GDI.CreateRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
_EMBED_STRIP = {}   # pmid -> 网页视口上方 Edge 自绘标题条高度（物理像素），由内嵌页 innerHeight 实测
EMBED_CLIP = [False]  # DWM 关闭背板后区域裁剪是否生效（Win11）；生效时前端可收起让位条带


def _enum_windows(need_cls=None, need_text=None):
    out = []
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, lp):
        if not _U32.IsWindowVisible(hwnd):
            return True
        if need_cls is not None:
            cls = ctypes.create_unicode_buffer(128)
            _U32.GetClassNameW(hwnd, cls, 128)
            if cls.value != need_cls:
                return True
        if need_text is not None:
            n = _U32.GetWindowTextLengthW(hwnd)
            if not n:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            _U32.GetWindowTextW(hwnd, buf, n + 1)
            if need_text not in buf.value:
                return True
        out.append(hwnd)
        return True

    _U32.EnumWindows(CB(cb), 0)
    return out


def _edge_hwnds():
    return set(_enum_windows(need_cls="Chrome_WidgetWin_1"))


def _main_hwnd():
    """主窗口（文献简报）句柄：Edge 自绘标题条里仍带「文献简报」字样。"""
    try:
        for h in _enum_windows(need_cls="Chrome_WidgetWin_1", need_text="文献简报"):
            return h
    except Exception:
        pass
    return 0


def _embed_chrome_init(hwnd, main_hwnd=0):
    """把 Edge 自绘窗口改成无边框附属窗口：去 WS_CAPTION/WS_THICKFRAME（不可单独拖动/缩放）、
    设 WS_EX_TOOLWINDOW（不进任务栏与 Alt+Tab）、清 TOPMOST，并把主窗口设为 owner
    （随主窗口置顶与最小化）。页面视口上方的浏览器自绘标题条由窗口区域裁剪隐藏。
    """
    try:
        h = wintypes.HWND(hwnd)
        style = _U32.GetWindowLongPtrW(h, GWL_STYLE) or 0
        nstyle = style & ~(WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        _U32.SetWindowLongPtrW(h, GWL_STYLE, nstyle)
        ex = _U32.GetWindowLongPtrW(h, GWL_EXSTYLE) or 0
        nex = (ex | WS_EX_TOOLWINDOW) & ~(WS_EX_APPWINDOW | WS_EX_TOPMOST)
        _U32.SetWindowLongPtrW(h, GWL_EXSTYLE, nex)
        if main_hwnd and _U32.IsWindow(wintypes.HWND(main_hwnd)):
            _U32.SetWindowLongPtrW(h, GWLP_HWNDPARENT, int(main_hwnd))
        _U32.SetWindowPos(h, None, 0, 0, 0, 0,
                          SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except Exception:
        pass
    # 关闭 DWM 系统背板后，Chromium 不再绘制自绘标题条/边框底色，SetWindowRgn 的裁剪才真正生效：
    # 原本压在 #ftEmbed 上方的 30px 标题条与四周 7px 边框色带消失（露出下面的 .ft-strip 与主界面）
    if _DWM is not None:
        try:
            v = ctypes.c_uint(DWMSBT_NONE)
            hr = _DWM.DwmSetWindowAttribute(wintypes.HWND(hwnd), DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(v), 4)
            if hr == 0:
                EMBED_CLIP[0] = True
        except Exception:
            pass


def _main_viewport_origin(d):
    """主窗口网页视口的屏幕原点（物理像素）：由主窗客户区原点 + 浏览器自绘标题条高度得到，
    标题条高度 = 客户区高度 - 前端上报的 innerHeight*dpr（自动适配 DPI 缩放）。"""
    mh = _main_hwnd()
    if mh:
        pt = wintypes.POINT(0, 0)
        _U32.ClientToScreen(wintypes.HWND(mh), ctypes.byref(pt))
        cr = wintypes.RECT()
        _U32.GetClientRect(wintypes.HWND(mh), ctypes.byref(cr))
        try:
            scale = float(d.get("dpr", 1) or 1)
            iw = float(d.get("iw") or 0)
            ih = float(d.get("ih") or 0)
        except Exception:
            scale, iw, ih = 1.0, 0.0, 0.0
        offx = max(0, int(round((cr.right - iw * scale) / 2.0))) if iw > 0 else 0
        offy = max(0, int(round(cr.bottom - ih * scale))) if ih > 0 else 0
        return (pt.x + offx, pt.y + offy)
    try:
        scale = float(d.get("dpr", 1) or 1)
        return (int(round(float(d.get("sx", 0)) * scale)), int(round(float(d.get("sy", 0)) * scale)))
    except Exception:
        return (0, 0)


def _embed_target_rect(d):
    """前端上报的 #ftEmbed 视口矩形 -> 内嵌页视口应占的屏幕物理矩形 (x, y, w, h)。"""
    scale = float(d.get("dpr", 1) or 1)
    vx, vy = _main_viewport_origin(d)
    tx = vx + int(round(float(d.get("left", 0)) * scale))
    ty = vy + int(round(float(d.get("top", 0)) * scale))
    tw = max(240, int(round(float(d.get("width", 0)) * scale)))
    th = max(240, int(round(float(d.get("height", 0)) * scale)))
    return tx, ty, tw, th


def _log(msg):
    try:
        p = BASE / "logs" / "desktop.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except Exception:
        pass


def _restart_log(msg):
    """切换数据根/自我重启的专用诊断日志，固定写到 %APPDATA%/Shiwei/restart.log（不随数据根变化）。"""
    try:
        d = Path(os.environ.get("APPDATA") or str(Path.home())) / "Shiwei"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "restart.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except Exception:
        pass


def _dispatch_embed_closed(pmid, attempts=8):
    """通知主页面内嵌窗已关闭：用独立短连接重试，避免复用长会话在页面繁忙/超时后失效导致通知丢失。"""
    expr = "window.dispatchEvent(new CustomEvent('litEmbedClosed',{detail:'%s'}));true" % pmid
    for _ in range(attempts):
        main = next((x for x in _cdp_targets()
                     if x.get("type") == "page" and "litdesk=1" in (x.get("url") or "")
                     and x.get("webSocketDebuggerUrl")), None)
        if main:
            ws = None
            try:
                ws = websocket.create_connection(main["webSocketDebuggerUrl"], timeout=3)
                ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                    "params": {"expression": expr, "returnByValue": True}}))
                end = time.time() + 3
                while time.time() < end:
                    m = json.loads(ws.recv())
                    if m.get("id") == 1:
                        val = ((m.get("result") or {}).get("result") or {}).get("value")
                        if val:
                            _log("embed_closed notify ok pid=%s" % pmid)
                            return True
                        break
            except Exception:
                pass
            finally:
                try:
                    if ws is not None:
                        ws.close()
                except Exception:
                    pass
        time.sleep(0.5)
    _log("embed_closed notify FAILED pid=%s" % pmid)
    return False


def _notify_embed_closed(pmid):
    """内嵌窗口被关闭/崩溃时通知主界面切回正文，避免一直停在占位提示。"""
    _dispatch_embed_closed(pmid)


def _embed_sync(pmid, hwnd, stop):
    """事件驱动地把原网页窗口以「无边框附属窗口」的方式贴合到 #ftEmbed：
    - 主窗口为 owner、WS_EX_TOOLWINDOW、去标题栏外框 -> 不进任务栏/Alt+Tab，随主窗口移动与最小化，不可独立拖动缩放；
    - 窗口保持顶层窗口身份（不做 SetParent），避免 Chromium 将子窗口判为 visibilityState=hidden 导致验证框无法点击；
    - 用 SetWindowRgn 裁掉视口上方 Edge 自绘的标题条，并把网页视口（而不是窗口外框）精确对齐 #ftEmbed。
    静止且已对齐时 0 次 Win32 写操作；主窗口最小化时不做任何几何写入。
    """
    last = None
    last_region = None
    while not stop[0]:
        _embed_wake.wait(timeout=1.5)
        _embed_wake.clear()
        if stop[0]:
            break
        if not _U32.IsWindow(hwnd):
            # 窗口被用户关闭或崩溃：由本线程负责清理并通知主界面（guard 此时已看不到该 pid）
            if EMBED_HWNDS.get(pmid) == hwnd:
                EMBED_STATE.pop(pmid, None)
                EMBED_HWNDS.pop(pmid, None)
                EMBED_TARGET.pop(pmid, None)
            _EMBED_STRIP.pop(pmid, None)
            _notify_embed_closed(pmid)
            return
        d = EMBED_RECT
        if not isinstance(d, dict) or d.get("hidden"):
            if last is not None:
                _U32.ShowWindow(wintypes.HWND(hwnd), 0)
                last = None
            continue
        mh = _main_hwnd()
        if mh and (_U32.IsIconic(wintypes.HWND(mh)) or not _U32.IsWindowVisible(wintypes.HWND(mh))):
            # 主窗口最小化/隐藏：owner 关系会自动跟随，此时若再写几何会把窗口弹回来
            continue
        if _U32.IsIconic(wintypes.HWND(hwnd)):
            continue
        # Edge 在导航/挑战页后可能重置窗口样式或 owner，检测到就重新套用无边框附属窗样式
        try:
            st = _U32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_STYLE) or 0
            ex = _U32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWL_EXSTYLE) or 0
            par = _U32.GetWindowLongPtrW(wintypes.HWND(hwnd), GWLP_HWNDPARENT) or 0
            if (st & WS_CAPTION) or (ex & WS_EX_TOPMOST) or (ex & WS_EX_APPWINDOW) or \
                    not (ex & WS_EX_TOOLWINDOW) or (mh and par != int(mh)):
                _embed_chrome_init(hwnd, mh)
        except Exception:
            pass
        if not _U32.IsWindowVisible(wintypes.HWND(hwnd)):
            _U32.ShowWindow(wintypes.HWND(hwnd), 5)
        try:
            scale = float(d.get("dpr", 1) or 1)
            tx, ty, tw, th = _embed_target_rect(d)
        except Exception:
            continue
        # 量取当前窗口的「隐形边距 + 视口上方自绘标题条」偏移，按网页视口对齐目标矩形
        wr, cr, pt = wintypes.RECT(), wintypes.RECT(), wintypes.POINT(0, 0)
        _U32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr))
        _U32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(cr))
        _U32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
        ox = pt.x - wr.left
        oyt = pt.y - wr.top
        rw = max(0, (wr.right - wr.left) - ox - cr.right)
        rb = max(0, (wr.bottom - wr.top) - oyt - cr.bottom)
        strip = _EMBED_STRIP.get(pmid)
        if strip is None:
            strip = int(round(30 * scale))
        oy = oyt + strip
        x, y = tx - ox, ty - oy
        w, h = tw + ox + rw, th + oy + rb
        cur = (wr.left, wr.top, wr.right - wr.left, wr.bottom - wr.top)
        want = (x, y, w, h)
        region = (ox, oy, ox + tw, oy + th)
        if want == last and cur == want and region == last_region:
            continue
        if cur != want:
            _U32.SetWindowPos(wintypes.HWND(hwnd), None, x, y, w, h,
                              SWP_NOZORDER | SWP_NOACTIVATE | SWP_DEFERERASE)
            EMBED_WRITES[0] += 1
        if region != last_region and tw > 0 and th > 0:
            rgn = _GDI.CreateRectRgn(region[0], region[1], region[2], region[3])
            if rgn:
                _U32.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
                last_region = region
        last = want
    # 只清理属于自己的映射：关闭旧会话后立刻重开同一 pmid 时，旧线程不能把新窗口/新目标清掉
    if EMBED_HWNDS.get(pmid) == hwnd:
        EMBED_STATE.pop(pmid, None)
        EMBED_HWNDS.pop(pmid, None)
    _EMBED_STRIP.pop(pmid, None)


def close_embedded(pmid):
    pid = str(pmid or "").strip()
    st = EMBED_STATE.pop(pid, None)
    hwnd = EMBED_HWNDS.pop(pid, None)
    _EMBED_STRIP.pop(pid, None)
    EMBED_TARGET.pop(pid, None)
    if st:
        st["stop"][0] = True
    _embed_wake.set()
    if hwnd and _U32.IsWindow(hwnd):
        _U32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)
    return {"ok": True}


def _is_main_page(tg):
    u = tg.get("url") or ""
    return ("litdesk=1" in u) or ("/reports/digest_" in u) or u.endswith("/read.html") or \
        (u.startswith("file:") and "pmid=" in u)


def _embed_target_for(pmid):
    """定位 pmid 对应内嵌原网页的 CDP 页面目标（同一目标 Tab 导航后 id 不变）。"""
    pid = str(pmid or "").strip()
    pages = [x for x in _cdp_targets() if x.get("type") == "page" and x.get("webSocketDebuggerUrl")]
    tid = EMBED_TARGET.get(pid)
    if tid:
        for x in pages:
            if x.get("id") == tid:
                return x
        EMBED_TARGET.pop(pid, None)
    # 兜底：目标 id 丢失时，用内嵌窗口标题匹配未归属其它 pmid 的非主界面页面
    other_ids = {t for p, t in EMBED_TARGET.items() if p != pid}
    cands = [x for x in pages if x.get("id") not in other_ids and not _is_main_page(x)]
    hwnd = EMBED_HWNDS.get(pid)
    if cands and hwnd and _U32.IsWindow(hwnd):
        try:
            buf = ctypes.create_unicode_buffer(512)
            _U32.GetWindowTextW(wintypes.HWND(hwnd), buf, 512)
            win_title = (buf.value or "").strip()
            if win_title:
                hit = [x for x in cands if (x.get("title") or "").strip() == win_title]
                if len(hit) == 1:
                    EMBED_TARGET[pid] = hit[0]["id"]
                    return hit[0]
        except Exception:
            pass
    return None


def embed_nav(pmid, action):
    """内嵌原网页导航：back / forward / reload。直接经 CDP 操作内嵌页面目标，不关闭重开窗口。"""
    act = str(action or "").strip().lower()
    if act not in ("back", "forward", "reload"):
        return {"ok": False, "error": "不支持的导航操作"}
    tg = _embed_target_for(pmid)
    if not tg:
        return {"ok": False, "error": "内嵌原网页尚未就绪，请稍候再试"}
    ws_url = tg["webSocketDebuggerUrl"]
    if act == "reload":
        _cdp_call(ws_url, "Page.enable", {}, 4)
        r = _cdp_call(ws_url, "Page.reload", {"ignoreCache": False}, 8)
        if r is None or "error" in (r or {}):
            return {"ok": False, "error": "刷新失败，请重试"}
        return {"ok": True, "action": act}
    h = _cdp_call(ws_url, "Page.getNavigationHistory", {}, 5) or {}
    res = h.get("result") or {}
    entries = res.get("entries") or []
    idx = res.get("currentIndex")
    if not entries or not isinstance(idx, int):
        # 取不到历史记录时退回页面内 History API
        r = _cdp_eval(ws_url, "history.%s(), true" % act, 4)
        ok = r is not None and "error" not in (r or {})
        if ok:
            return {"ok": True, "action": act}
        return {"ok": False, "error": "无法%s" % ("后退" if act == "back" else "前进")}
    if act == "back":
        if idx <= 0:
            return {"ok": False, "error": "已经是最早的一页"}
        ni = idx - 1
    else:
        if idx >= len(entries) - 1:
            return {"ok": False, "error": "已经是最新的一页"}
        ni = idx + 1
    eid = entries[ni].get("id")
    r = _cdp_call(ws_url, "Page.navigateToHistoryEntry", {"entryId": eid}, 8)
    if r is None or "error" in (r or {}):
        return {"ok": False, "error": "导航失败，请重试"}
    return {"ok": True, "action": act, "index": ni, "length": len(entries)}


def _cdp_targets():
    try:
        return requests.get("http://127.0.0.1:%d/json/list" % CDP_PORT, timeout=3).json()
    except Exception:
        return []


def _cdp_call(ws_url, method, params=None, timeout=6):
    """复用每目标一条常驻 CDP WebSocket，避免反复 attach/detach 抖动。"""
    if not ws_url:
        return None
    with _CDP_LOCK:
        ws = _CDP_SESSION.get(ws_url)
        if ws is None:
            try:
                ws = websocket.create_connection(ws_url, timeout=timeout)
            except Exception:
                return None
            _CDP_SESSION[ws_url] = ws
        _CDP_ID[0] += 1
        mid = _CDP_ID[0]
        try:
            ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            end = time.time() + timeout
            while time.time() < end:
                try:
                    m = json.loads(ws.recv())
                except websocket.WebSocketTimeoutException:
                    break
                except Exception:
                    _CDP_SESSION.pop(ws_url, None)
                    try:
                        ws.close()
                    except Exception:
                        pass
                    return None
                if m.get("id") == mid:
                    return m
        except Exception:
            _CDP_SESSION.pop(ws_url, None)
            try:
                ws.close()
            except Exception:
                pass
        return None


def _cdp_eval(ws_url, expr, timeout=6):
    return _cdp_call(ws_url, "Runtime.evaluate",
                     {"expression": expr, "returnByValue": True}, timeout)


def _cdp_add_script(ws_url, source, timeout=6):
    # 实测 Edge：不先 Page.enable，addScriptToEvaluateOnNewDocument 返回成功但新文档不执行
    _cdp_call(ws_url, "Page.enable", {}, timeout)
    return _cdp_call(ws_url, "Page.addScriptToEvaluateOnNewDocument",
                     {"source": source}, timeout)


def _close_target(tid):
    try:
        v = requests.get("http://127.0.0.1:%d/json/version" % CDP_PORT, timeout=3).json()
        _cdp_call(v.get("webSocketDebuggerUrl"), "Target.closeTarget",
                  {"targetId": tid}, timeout=3)
    except Exception:
        pass


EMBED_NAV_JS = r"""
(function(){
  if (window.__litEmbedNavGuard) return;
  window.__litEmbedNavGuard = true;
  if (!window.__litEmbedded) return;
  function toUrl(u){
    try { return new URL(String(u), location.href).href; } catch(e){ return String(u || ''); }
  }
  function go(u){
    var s = String(u || '').trim();
    if (!s) return false;
    if (s.charAt(0) === '#') {
      try { location.hash = s.slice(1); } catch(e) {}
      return true;
    }
    if (/^javascript:/i.test(s)) return false;
    try { location.href = toUrl(s); } catch(e) { try { location.assign(s); } catch(e2) {} }
    return true;
  }
  /* 内嵌阅读窗内所有“新窗口/新标签”操作都改为当前内嵌页跳转，避免跑到助手之外 */
  try {
    window.open = function(url, name, features){
      if (url) go(url);
      return window;
    };
  } catch(e) {}
  function isNewTarget(t){
    t = String(t || '').toLowerCase();
    return t === '_blank' || t === '_new' || t === 'blank' || t === 'new';
  }
  function linkOf(node){
    try {
      if (!node) return null;
      if (node.closest) return node.closest('a[href], area[href]');
    } catch(e) {}
    return null;
  }
  document.addEventListener('click', function(ev){
    if (ev.defaultPrevented) return;
    if (ev.button !== undefined && ev.button !== 0) return;
    var a = linkOf(ev.target);
    if (!a) return;
    var href = a.getAttribute('href') || '';
    if (!href) return;
    var target = a.getAttribute('target') || '';
    var blank = isNewTarget(target);
    var mod = ev.ctrlKey || ev.metaKey || ev.shiftKey;
    if (!blank && !mod) return;
    if (a.hasAttribute('download')) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (blank && !mod && href.charAt(0) === '#') {
      try { location.hash = href.slice(1); } catch(e) {}
      return;
    }
    if (blank && !mod && /^javascript:/i.test(href)) {
      try { (0, eval)(decodeURIComponent(href.replace(/^javascript:/i, ''))); } catch(e) {}
      return;
    }
    go(a.href || href);
  }, true);
  document.addEventListener('auxclick', function(ev){
    if (ev.button !== 1) return;
    var a = linkOf(ev.target);
    if (!a) return;
    var href = a.getAttribute('href') || '';
    if (!href || href.charAt(0) === '#' || /^javascript:/i.test(href)) return;
    ev.preventDefault();
    ev.stopPropagation();
    go(a.href || href);
  }, true);
  document.addEventListener('submit', function(ev){
    var f = ev.target;
    try {
      if (f && f.getAttribute && isNewTarget(f.getAttribute('target'))) f.setAttribute('target', '_self');
      var s = ev.submitter;
      if (s && s.getAttribute && isNewTarget(s.getAttribute('formtarget'))) s.setAttribute('formtarget', '_self');
    } catch(e) {}
  }, true);
  /* 带 formtarget="_blank" 的提交按钮 / 图片按钮：点击时去掉该属性，保持同窗提交 */
  function fixFormTarget(ev){
    try {
      var el = ev.target;
      if (!el || !el.closest) return;
      var b = el.closest('[formtarget]');
      if (b && isNewTarget(b.getAttribute('formtarget'))) b.removeAttribute('formtarget');
    } catch(e) {}
  }
  document.addEventListener('click', fixFormTarget, true);
  document.addEventListener('auxclick', fixFormTarget, true);
  function fixBase(){
    try {
      var bs = document.querySelectorAll('base[target]');
      for (var i = 0; i < bs.length; i++) {
        if (isNewTarget(bs[i].getAttribute('target'))) bs[i].setAttribute('target', '_self');
      }
    } catch(e) {}
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fixBase);
  else fixBase();
  setTimeout(fixBase, 1500);
})();
"""

def bridge_js(embedded=True, native=False):
    root = "http://127.0.0.1:%d" % BRIDGE_PORT
    js = r"""
window.__litDesk = true;
window.__litEmbedded = __EMB__;
/* 原生通道（仅出版商 / 独立窗口开启）：页面不直接 fetch 127.0.0.1，改把请求放进 outbox，
   由桌面端经 CDP 轮询取走并代为访问本机服务，结果经 __litDeliver 回传。
   原因：出版商页面常带 CSP(connect-src 'self') 或受浏览器本地网络访问策略限制，
   页面内 fetch 本机端口会被直接拦掉（TypeError: Failed to fetch）且没有任何提示。 */
window.__litNativeOn = __NATIVE__;
var LIT_TOKEN = '__TOKEN__';
function bf(u,o){o=o||{};o.headers=Object.assign({},o.headers||{},{'X-Lit-Token':LIT_TOKEN});return fetch(u,o)}
function rj(r){return r.json()}
window.__litOutbox = window.__litOutbox || [];
window.__litInbox = window.__litInbox || {};
var __litSeq = 0;
window.__litDeliver = function(id, json){
  var box = window.__litInbox || (window.__litInbox = {});
  try { box[id] = JSON.parse(json); } catch (e) { box[id] = {ok:false, error:'bad payload'} }
};
function nat(method, params){
  return new Promise(function(resolve, reject){
    var id = 'q' + (++__litSeq) + '-' + Date.now().toString(36);
    (window.__litOutbox || (window.__litOutbox = [])).push({id: id, m: method, p: params || {}});
    var t0 = Date.now();
    (function poll(){
      var ib = window.__litInbox;
      if (ib && Object.prototype.hasOwnProperty.call(ib, id)) { var res = ib[id]; delete ib[id]; resolve(res); return }
      if (Date.now() - t0 > 900000) { reject(new Error('native timeout')); return }
      setTimeout(poll, 110);
    })();
  });
}
try{Notification.requestPermission=function(){return Promise.resolve('denied')}}catch(e){}
window.__litApi = {
  open_original: function(p){ return window.__litNativeOn ? nat('open', {type:'orig', pmid:String(p)}) : bf('__ROOT__/open?type=orig&pmid='+encodeURIComponent(p)).then(rj) },
  open_reader: function(p){ return window.__litNativeOn ? nat('open', {type:'reader', pmid:String(p)}) : bf('__ROOT__/open?type=reader&pmid='+encodeURIComponent(p)).then(rj) },
  open_extracted: function(p){ return window.__litNativeOn ? nat('close', {pmid:String(p)}) : bf('__ROOT__/close?pmid='+encodeURIComponent(p)).then(rj) },
  open_pubmed: function(p){ return window.__litNativeOn ? nat('open', {type:'pubmed', pmid:String(p)}) : bf('__ROOT__/open?type=pubmed&pmid='+encodeURIComponent(p)).then(rj) },
  open_standalone: function(p){ return window.__litNativeOn ? nat('open', {type:'orig_standalone', pmid:String(p)}) : bf('__ROOT__/open?type=orig_standalone&pmid='+encodeURIComponent(p)).then(rj) },
  close_embedded: function(p){ return window.__litNativeOn ? nat('close', {pmid:String(p)}) : bf('__ROOT__/close?pmid='+encodeURIComponent(p)).then(rj) },
  embed_nav: function(p,a){ return window.__litNativeOn ? nat('embed_nav', {pmid:String(p), action:a}) : bf('__ROOT__/embed/nav',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pmid:p,action:a})}).then(rj) },
  embed_state: function(){ return window.__litNativeOn ? nat('embed_state', {}) : bf('__ROOT__/embed/state').then(rj) },
  report_embed_rect: function(d){ return window.__litNativeOn ? nat('report_embed_rect', d||{}) : bf('__ROOT__/embed/rect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d||{})}).then(rj) },
  meta: function(p){ return window.__litNativeOn ? nat('meta', {pmid:String(p)}) : bf('__ROOT__/api/meta?pmid='+encodeURIComponent(p)).then(rj) },
  reader_page: function(p, op, id){
    return window.__litNativeOn
      ? nat('reader_page', {pmid:String(p), op:String(op||''), id:String(id||'')})
      : bf('__ROOT__/api/reader/page?pmid='+encodeURIComponent(p)+'&op='+encodeURIComponent(op||'')+(id?('&id='+encodeURIComponent(id)):''), {cache:'no-store'}).then(rj);
  },
  get_notes: function(p){ return window.__litNativeOn ? nat('reading_get', {pmid:String(p)}) : bf('__ROOT__/api/reading?pmid='+encodeURIComponent(p)).then(rj) },
  save_notes: function(p, notes){
    var body = typeof notes === 'string' ? JSON.parse(notes) : notes;
    return window.__litNativeOn ? nat('reading_save', {pmid:String(p), notes:body})
      : bf('__ROOT__/api/reading', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({notes:body})}).then(rj)
  },
  ask: function(p, question, text, notes, opts){
    var ns = typeof notes === 'string' ? JSON.parse(notes) : (notes||[]);
    var payload = {mode:'reader', pmid:String(p), question:question, history:[],
      fulltext:String(text||'').slice(0,16000), notes:ns.slice(0,30)};
    /* 可选扩展：阅读助手「翻译」用 {mode:'translate', text:选中文本, target:'zh'|'en'}；
       后端 chat_stream/build_chat 按 payload.mode 分流，其余调用（问 AI）不受影响 */
    if (opts && typeof opts === 'object') {
      if (opts.mode) payload.mode = String(opts.mode);
      if (opts.text != null) payload.text = String(opts.text).slice(0, 8000);
      if (opts.target) payload.target = String(opts.target).slice(0, 8);
      if (opts.engine) payload.engine = String(opts.engine).slice(0, 16);
    }
    return window.__litNativeOn ? nat('ai_chat', payload)
      : bf('__ROOT__/api/ai/chat', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(payload)}).then(rj)
  },
  push_zotero: function(p){
    var payload = {pmids:[String(p)]};
    return window.__litNativeOn ? nat('zotero_push', payload)
      : bf('__ROOT__/api/zotero/push', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify(payload)}).then(rj)
  }
};
window.dispatchEvent(new Event('pywebviewready'));
"""
    return (js.replace("__EMB__", "true" if embedded else "false")
              .replace("__NATIVE__", "true" if native else "false")
              .replace("__TOKEN__", BRIDGE_TOKEN)
              .replace("__ROOT__", root))


_NATIVE_STARTED = set()
_NATIVE_AI_METHODS = ("ai_chat", "zotero_push")


def _native_deliver(tid, qid, res):
    """把原生通道的处理结果回传给页面：调用页面里的 __litDeliver(id, json)。"""
    try:
        cur = next((x for x in _cdp_targets() if x.get("id") == tid), None)
        if not cur or not cur.get("webSocketDebuggerUrl"):
            return
        payload = json.dumps(res, ensure_ascii=True)
        expr = "window.__litDeliver && window.__litDeliver(%s, %s)" % (
            json.dumps(str(qid)), json.dumps(payload))
        _cdp_eval(cur["webSocketDebuggerUrl"], expr, timeout=4)
    except Exception:
        pass


def _native_ai(params):
    r = requests.post(SERVICE + "/api/ai/chat", json=params, headers=_headers(),
                      stream=True, timeout=(10, 300))
    answer = ""
    for line in r.iter_lines(decode_unicode=True):
        if not line or not line.startswith("data:"):
            continue
        try:
            o = json.loads(line[5:].strip())
        except Exception:
            continue
        if o.get("type") == "delta":
            answer += o.get("text") or ""
        elif o.get("type") == "error":
            return {"ok": False, "error": o.get("error") or "生成失败"}
    r.close()
    return {"ok": True, "answer": answer or "（没有返回内容）"}


def _native_dispatch(method, params, tid=None):
    """原生通道方法分派：直接复用本机 8766 服务或 lit_app 自身函数（等价 Bridge 的同名路由）。"""
    global EMBED_RECT
    p = params if isinstance(params, dict) else {}
    pmid = str(p.get("pmid") or "").strip()
    if method == "open":
        return open_window(str(p.get("type") or "orig"), pmid)
    if method == "close":
        return close_embedded(pmid)
    if method == "embed_nav":
        return embed_nav(pmid, p.get("action"))
    if method == "embed_state":
        items = [{"pmid": k} for k, h in list(EMBED_HWNDS.items()) if _U32.IsWindow(h)]
        return {"ok": True, "items": items}
    if method == "report_embed_rect":
        EMBED_RECT = p if isinstance(p, dict) else None
        _embed_wake.set()
        return {"ok": True, "clip": EMBED_CLIP[0]}
    if method == "meta":
        return {"ok": True, **fulltext.article_meta(pmid)}
    if method == "reading_get":
        r = requests.get(SERVICE + "/api/reading", params={"pmid": pmid},
                         headers=_headers(), timeout=15)
        return r.json()
    if method == "reading_save":
        notes = p.get("notes")
        if isinstance(notes, str):
            notes = json.loads(notes)
        if not pmid:
            notes0 = notes if isinstance(notes, list) else []
            pmid = str((notes0[0] or {}).get("pmid") or "") if notes0 else ""
        body = {"notes": notes}
        r = requests.post(SERVICE + "/api/reading", json=body, headers=_headers(), timeout=20)
        return r.json()
    if method == "zotero_push":
        pmids = p.get("pmids") or ([pmid] if pmid else [])
        r = requests.post(SERVICE + "/api/zotero/push", json={"pmids": pmids},
                          headers=_headers(), timeout=60)
        return r.json()
    if method == "reader_page":
        return reader_page_op(pmid, str(p.get("op") or ""), str(p.get("id") or ""),
                              target_id=tid or "")
    if method == "ai_chat":
        return _native_ai(p)
    return {"ok": False, "error": "unknown method"}


def _native_handle(tid, qid, method, params):
    try:
        res = _native_dispatch(method, params, tid)
    except Exception as e:
        res = {"ok": False, "error": str(e)[:200]}
    _native_deliver(tid, qid, res)


def _native_loop(tid):
    """轮询页面 outbox（经 CDP 读取，不走页面网络）：取走页面上的标注/AI/文献操作请求并回传结果。"""
    pull = ("(function(){var q=window.__litOutbox;if(!q||!q.length)return '[]';"
            "window.__litOutbox=[];return JSON.stringify(q)})()")
    misses = 0
    while RUNNING:
        cur = next((x for x in _cdp_targets() if x.get("id") == tid), None)
        if not cur or not cur.get("webSocketDebuggerUrl"):
            misses += 1
            if misses >= 6:      # 页面目标已关闭：结束该窗口的轮询
                return
            time.sleep(0.6)
            continue
        misses = 0
        r = _cdp_eval(cur["webSocketDebuggerUrl"], pull, timeout=4)
        raw = ((r or {}).get("result") or {}).get("result") or {}
        val = raw.get("value") if isinstance(raw, dict) else None
        if isinstance(val, str) and val not in ("", "[]"):
            try:
                items = json.loads(val)
            except Exception:
                items = []
            for it in items if isinstance(items, list) else []:
                if not isinstance(it, dict):
                    continue
                qid, method, params = it.get("id"), it.get("m"), it.get("p") or {}
                if method in _NATIVE_AI_METHODS:
                    threading.Thread(target=_native_handle,
                                     args=(tid, qid, method, params), daemon=True).start()
                else:
                    _native_handle(tid, qid, method, params)
        time.sleep(0.22)


def _start_native_loop(tid):
    if not tid or tid in _NATIVE_STARTED:
        return
    _NATIVE_STARTED.add(tid)
    threading.Thread(target=_native_loop, args=(tid,), daemon=True).start()


def _embed_js(pmid, expr, timeout=4):
    """在指定 pmid 的内嵌原网页里执行一段 JS 并取回结果；页面不存在或未就绪时返回 None。"""
    tid = EMBED_TARGET.get(str(pmid or "").strip())
    if not tid:
        return None
    cur = next((x for x in _cdp_targets() if x.get("id") == tid), None)
    if not cur or not cur.get("webSocketDebuggerUrl"):
        return None
    r = _cdp_eval(cur["webSocketDebuggerUrl"], expr, timeout=timeout)
    raw = ((r or {}).get("result") or {}).get("result") or {}
    if not isinstance(raw, dict) or raw.get("type") == "undefined":
        return None
    return raw.get("value")


_PDF_VIEWER_EXT = "mhjfbmdgcfjbbpaeojofohoefgiehjai"
# Edge/Chrome 内置 PDF 查看器的正文由插件渲染，不在网页 DOM 里；经查看器脚本消息通道读取选区
_PDF_SEL_JS = r"""(function(){
  return new Promise(function(resolve){
    var v = window.viewer;
    if(!v || !v.pluginController_ || typeof v.pluginController_.postMessage !== 'function'){ resolve(''); return; }
    var done = false, orig = v.handleSelectedTextReply;
    function finish(txt){
      if(done) return;
      done = true;
      try{ v.handleSelectedTextReply = orig; }catch(e){}
      resolve(String(txt == null ? '' : txt));
    }
    try{
      v.handleSelectedTextReply = function(t){ finish(t); };
      v.pluginController_.postMessage({type: 'getSelectedText'});
    }catch(e){ finish(''); return; }
    setTimeout(function(){ finish(''); }, 600);
  });
})()"""


def _page_target_id(pmid, target_id=""):
    """阅读助手要读取的页面目标 id：优先调用方明确指定的（独立窗口原生通道自带），其次内嵌页。"""
    if target_id:
        return str(target_id)
    pid = str(pmid or "").strip()
    tid = EMBED_TARGET.get(pid)
    if tid:
        return tid
    tid = STANDALONE_TARGET.get(pid)
    if tid:
        if any(x.get("id") == tid for x in _cdp_targets()):
            return tid
        STANDALONE_TARGET.pop(pid, None)
    return ""


def _pdf_viewer_target(pmid, target_id=""):
    """目标页面若由 Edge 内置 PDF 查看器承载，返回 (页面目标, 查看器 webview 目标)；否则返回 (None, None)。"""
    tid = _page_target_id(pmid, target_id)
    if not tid:
        return None, None
    tgs = _cdp_targets()
    page = next((x for x in tgs if x.get("id") == tid), None)
    if not page or not page.get("webSocketDebuggerUrl"):
        return None, None
    r = _cdp_eval(page["webSocketDebuggerUrl"], "String(document.contentType||'')", timeout=2)
    raw = ((r or {}).get("result") or {}).get("result") or {}
    if not str(raw.get("value") or "").lower().startswith("application/pdf"):
        return None, None
    wv = next((x for x in tgs
               if x.get("type") == "webview" and x.get("parentId") == tid
               and _PDF_VIEWER_EXT in (x.get("url") or "")
               and x.get("webSocketDebuggerUrl")), None)
    return page, wv


def _pdf_selected_text(wv):
    if not wv or not wv.get("webSocketDebuggerUrl"):
        return ""
    r = _cdp_call(wv["webSocketDebuggerUrl"], "Runtime.evaluate",
                  {"expression": _PDF_SEL_JS, "returnByValue": True, "awaitPromise": True},
                  timeout=2)
    raw = ((r or {}).get("result") or {}).get("result") or {}
    v = raw.get("value") if isinstance(raw, dict) else None
    return v if isinstance(v, str) else ""


def reader_page_op(pmid, op, nid="", target_id=""):
    """主窗口标注栏顶部的「阅读助手」读取内嵌原网页：当前选区 / 正文上下文 / 重画高亮 / 定位到某条标注。"""
    page, wv = _pdf_viewer_target(pmid, target_id)
    if page is not None:
        # PDF 正文在查看器插件里，DOM 选区/高亮都不可用：选区经查看器消息读取，标注照常写入标注列表
        if op == "sel":
            return {"ok": True, "quote": _pdf_selected_text(wv), "pdf": True}
        if op in ("clear", "sync"):
            return {"ok": True, "done": False, "pdf": True}
        if op == "ctx":
            return {"ok": True, "text": "", "pdf": True}
        if op == "loc":
            return {"ok": True, "found": False, "pdf": True}
        return {"ok": False, "error": "unknown op"}
    if op == "sel":
        v = _embed_js(pmid, "window.__litSel ? String(window.__litSel() || '') : ''")
        if v is None:
            return {"ok": False, "error": "内嵌原网页尚未就绪或已关闭", "quote": ""}
        return {"ok": True, "quote": v if isinstance(v, str) else ""}
    if op == "clear":
        v = _embed_js(pmid, "window.__litClearSel ? (window.__litClearSel(), 'ok') : 'no'")
        if v is None:
            return {"ok": False, "error": "内嵌原网页尚未就绪或已关闭"}
        return {"ok": True, "done": v == "ok"}
    if op == "ctx":
        v = _embed_js(pmid, "window.__litCtx ? String(window.__litCtx() || '') : ''", timeout=8)
        if v is None:
            return {"ok": False, "error": "内嵌原网页尚未就绪或已关闭", "text": ""}
        return {"ok": True, "text": v if isinstance(v, str) else ""}
    if op == "sync":
        v = _embed_js(pmid, "window.__litSyncNow ? (window.__litSyncNow(), 'ok') : 'no'")
        if v is None:
            return {"ok": False, "error": "内嵌原网页尚未就绪或已关闭"}
        return {"ok": True, "done": v == "ok"}
    if op == "loc":
        v = _embed_js(pmid, "window.__litGoto ? !!window.__litGoto(%s) : false" % json.dumps(str(nid or "")))
        if v is None:
            return {"ok": False, "error": "内嵌原网页尚未就绪或已关闭"}
        return {"ok": True, "found": bool(v)}
    return {"ok": False, "error": "unknown op"}


def _inject(target, js):
    if not target or not target.get("webSocketDebuggerUrl"):
        return False
    res = _cdp_eval(target["webSocketDebuggerUrl"], js)
    return bool(res and not res.get("error"))


def _has_bridge(ws_url):
    r = _cdp_eval(ws_url, "!!(window.__litDesk && window.__litApi)", timeout=3)
    val = ((r or {}).get("result") or {}).get("result") or {}
    return bool(val.get("value"))


def _ensure_bridge(target, timeout=15):
    """确保目标页面存在桥接 API：先注册新文档脚本，再轮询补注入。"""
    if not target or not target.get("webSocketDebuggerUrl"):
        return False
    ws = target["webSocketDebuggerUrl"]
    js = bridge_js()
    try:
        _cdp_add_script(ws, js, timeout=3)
    except Exception:
        pass
    end = time.time() + timeout
    while time.time() < end:
        try:
            if _has_bridge(ws):
                return True
            _cdp_eval(ws, js, timeout=3)
        except Exception:
            pass
        time.sleep(0.4)
        cur = next((x for x in _cdp_targets() if x.get("id") == target.get("id")), None)
        if cur and cur.get("webSocketDebuggerUrl"):
            ws = cur["webSocketDebuggerUrl"]
    return False


def _wait_target(match, timeout=12):
    end = time.time() + timeout
    while time.time() < end:
        for t in _cdp_targets():
            if t.get("type") == "page" and match(t.get("url") or ""):
                return t
        time.sleep(0.35)
    return None


_TARGET_CLAIMS = set()   # 已被某个“打开窗口”会话认领的页面目标 id（避免旧线程注入到别的窗口）


def _claim_new_target(old_ids, cues, timeout=15):
    """为本次 Popen 打开的新窗口认领它自己的页面目标：
    只在“打开前不存在且未被其它会话认领”的页面里选，优先 URL 命中线索的；
    返回目标 id（超时返回 None）。"""
    end = time.time() + timeout
    while time.time() < end:
        tg = [x for x in _cdp_targets() if x.get("type") == "page"]
        _TARGET_CLAIMS.intersection_update({x.get("id") for x in tg})
        cand = [x for x in tg if x.get("id") and x.get("id") not in old_ids
                and x.get("id") not in _TARGET_CLAIMS and x.get("webSocketDebuggerUrl")]
        if cand:
            hit = [x for x in cand if any(c and c in (x.get("url") or "") for c in cues)]
            pick = (hit or cand)[0]
            _TARGET_CLAIMS.add(pick["id"])
            return pick["id"]
        time.sleep(0.25)
    return None


def _embed_launch_geo(d):
    """由前端上报的 #ftEmbed 视口矩形估算 Edge 窗口初始几何（含视口上方自绘标题条与隐形边距），
    避免新窗先以默认大窗闪出；精确对齐与裁剪随后由 _embed_sync 完成。"""
    try:
        scale = float(d.get("dpr", 1) or 1)
        tx, ty, tw, th = _embed_target_rect(d)
    except Exception:
        return None
    # 无边框附属窗口的实测固定边距（物理像素）：左右各 7px、底部 7px、视口上方自绘标题条约 30*dpr
    ox, rw, rb = 7, 7, 7
    oy = int(round(30 * scale))
    return (tx - ox, ty - oy, tw + ox + rw, th + oy + rb)


def _pick_child(cands, geo=None):
    """在本次新出现的 Edge 窗口中挑出内嵌附属窗：有预估几何时取最接近该几何的，
    否则取窗口句柄最大的（并发快速打开两个窗口时避免把独立窗误认成附属窗）。"""
    if not cands:
        return 0
    if len(cands) == 1 or not geo:
        return max(cands)
    best, bd = 0, None
    for h in cands:
        r = wintypes.RECT()
        _U32.GetWindowRect(wintypes.HWND(h), ctypes.byref(r))
        d = (abs(r.left - geo[0]) + abs(r.top - geo[1])
             + abs((r.right - r.left) - geo[2]) + abs((r.bottom - r.top) - geo[3]))
        if bd is None or d < bd:
            best, bd = h, d
    return best


def _edge_args(url, size="1440,900", embedded_child=False, geo=None):
    if geo:
        size = "%d,%d" % (geo[2], geo[3])
    args = [
        _edge(), "--app=" + url,
        "--user-data-dir=" + str(PROFILE),
        "--remote-debugging-port=%d" % CDP_PORT,
        "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-notifications",
        "--disable-permissions-api",
        # 注意：只能出现一个 --disable-features（重复时后者覆盖前者），否则 LocalNetworkAccessChecks
        # 重新启用，出版商 https 页面对 127.0.0.1 桥接的 fetch 会被 Edge 以“loopback 地址空间权限被拒”拦截
        "--disable-features=msEdgeSyncConfirmation,msEdgeWelcomePage,msEdgeFirstRun,"
        "LocalNetworkAccessChecks,CalculateNativeWinOcclusion",
        "--window-size=" + size, "--lang=zh-CN",
    ]
    if geo:
        args.append("--window-position=%d,%d" % (geo[0], geo[1]))
    # 同一 profile 下第二个 --app 窗口由首个 Edge 进程承载，这些开关必须在主进程启动参数中
    args += ["--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
             "--disable-background-timer-throttling"]
    return args


def open_window(kind, pmid):
    pid = str(pmid or "").strip()
    if not pid.isdigit():
        return {"ok": False, "error": "PMID 无效"}
    standalone = kind == "orig_standalone"
    embedded_kind = kind in ("orig", "pubmed")
    doi_tail = ""
    if kind == "pubmed":
        url = "https://pubmed.ncbi.nlm.nih.gov/" + pid + "/"
        needle = "pubmed.ncbi.nlm.nih.gov"
    elif kind in ("orig", "orig_standalone"):
        url = fulltext.article_url(pid)
        if not url:
            return {"ok": False, "error": "库中找不到该 PMID"}
        parts = urllib.parse.urlsplit(url)
        needle = parts.netloc or pid
        doi_tail = parts.path.rsplit("/", 1)[-1] if "doi.org" in parts.netloc else ""
    elif kind in ("reader", "extracted"):
        p = BASE / "reports" / "read.html"
        if not p.exists():
            return {"ok": False, "error": "缺少 read.html"}
        url = p.resolve().as_uri() + "?pmid=" + pid
        needle = "read.html"
    else:
        url = ""
        needle = pid
    PROFILE.mkdir(parents=True, exist_ok=True)
    if embedded_kind:
        close_embedded(pid)   # 关闭并停止旧嵌入同步线程
    elif kind in ("reader", "extracted"):
        # 仅正文阅读类替换内嵌会话；独立窗口(orig_standalone)不再清空 EMBED_RECT，
        # 否则回到内嵌阅读时后端拿不到矩形，新窗会以默认大尺寸盖住主界面
        global EMBED_RECT
        EMBED_RECT = None
        _embed_wake.set()
    _OPEN_SEQ[pid] = _OPEN_SEQ.get(pid, 0) + 1
    seq = _OPEN_SEQ[pid]
    size0 = "1280,860" if not embedded_kind else "1000,640"

    def setup():
        if _OPEN_SEQ.get(pid) != seq:
            return
        geo = None
        if embedded_kind:
            # 等前端上报 #ftEmbed 矩形（最多 2 秒），避免矩形未到就以默认大窗打开盖住主界面
            end = time.time() + 2.0
            while time.time() < end and _OPEN_SEQ.get(pid) == seq:
                d = EMBED_RECT
                if isinstance(d, dict) and not d.get("hidden") and d.get("width") and d.get("height"):
                    geo = _embed_launch_geo(d)
                    break
                time.sleep(0.05)
        if _OPEN_SEQ.get(pid) != seq:
            return
        _log("open kind=%s pid=%s geo=%s seq=%s" % (kind, pid, geo, seq))
        before = _edge_hwnds()
        old_ids = {x.get("id") for x in _cdp_targets() if x.get("id")}
        subprocess.Popen(_edge_args(url, size0, embedded_child=embedded_kind, geo=geo),
                         cwd=str(BASE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if embedded_kind:
            child = 0
            for _ in range(24):
                if _OPEN_SEQ.get(pid) != seq:
                    return
                new = _edge_hwnds() - before
                if new:
                    child = _pick_child(new, geo)
                    break
                time.sleep(0.2)
            if child:
                # 立刻改造成无边框附属窗口（不进任务栏/Alt+Tab、无标题栏、随主窗口最小化）
                _embed_chrome_init(child, _main_hwnd())
                stop = [False]
                EMBED_HWNDS[pid] = child
                EMBED_STATE[pid] = {"hwnd": child, "stop": stop, "last": None}
                threading.Thread(target=_embed_sync, args=(pid, child, stop), daemon=True).start()
                _embed_wake.set()   # 立刻按已上报的矩形对齐，不等 1.5 秒轮询超时
        cues = [needle, pid] + ([doi_tail] if doi_tail else [])
        # 锁定本次新窗口自己的页面目标：每个打开线程只操作它自己创建的页面，快速连续打开
        # （如先点“独立窗口”又立刻点“全文阅读”）时不会互相把嵌入/非嵌入形态的桥接注入串窗
        tid = _claim_new_target(old_ids, cues, timeout=15) if _OPEN_SEQ.get(pid) == seq else None
        if not tid:
            return
        if embedded_kind:
            EMBED_TARGET[pid] = tid
        elif standalone:
            STANDALONE_TARGET[pid] = tid
        # 出版商原文页 / 独立窗口：桥接走 CDP 原生通道（不依赖页面 fetch，绕开 CSP 与本地网络访问限制）
        panel_kind = kind in ("orig", "pubmed", "orig_standalone")
        bjs = bridge_js(embedded=not standalone, native=panel_kind)
        nav_guard = EMBED_NAV_JS if embedded_kind else ""
        if panel_kind:
            _start_native_loop(tid)

        def _cur():
            return next((x for x in _cdp_targets() if x.get("id") == tid), None)

        if panel_kind:
            panel = INJECT_JS.replace("__PMID__", pid)
            deferred = ("(function(){var n=0;var t=setInterval(function(){n++;"
                        "if(document.body){clearInterval(t);" + panel + "}"
                        "else if(n>160){clearInterval(t)}},250)})();")
            added = False
            miss = 0
            for _ in range(40):
                # 本次附属窗口已被更新的内嵌会话替换/关闭时停手（窗口都没了，不必再注入）
                if embedded_kind and child and EMBED_HWNDS.get(pid) != child:
                    return
                cur = _cur()
                if not cur or not cur.get("webSocketDebuggerUrl"):
                    miss += 1
                    if miss >= 12:
                        return      # 窗口已关闭
                    time.sleep(0.5)
                    continue
                miss = 0
                ws = cur["webSocketDebuggerUrl"]
                if embedded_kind and pid not in _EMBED_STRIP:
                    # 实测 Edge 自绘标题条高度：客户区高度 - innerHeight*dpr（用于窗口区域裁剪与视口对齐）
                    rm = _cdp_eval(ws, "(function(){return JSON.stringify({ih:window.innerHeight,dpr:window.devicePixelRatio||1})})()", timeout=3)
                    mv = ((rm or {}).get("result") or {}).get("result") or {}
                    try:
                        o = json.loads(mv.get("value") or "{}")
                        ih = float(o.get("ih") or 0)
                        dp = float(o.get("dpr") or 1) or 1
                        wh = EMBED_HWNDS.get(pid)
                        if ih > 0 and wh and _U32.IsWindow(wintypes.HWND(wh)):
                            cr0 = wintypes.RECT()
                            _U32.GetClientRect(wintypes.HWND(wh), ctypes.byref(cr0))
                            stp = int(round(cr0.bottom - ih * dp))
                            if 0 <= stp < 120:
                                _EMBED_STRIP[pid] = stp
                                _log("embed strip pid=%s = %dpx" % (pid, stp))
                                _embed_wake.set()
                    except Exception:
                        pass
                if not added:
                    if _cdp_add_script(ws, bjs + "\n;\n" + nav_guard + "\n;\n" + deferred, timeout=4):
                        added = True
                r = _cdp_eval(ws, "!!document.getElementById('litDeskPanel')", timeout=4)
                val = ((r or {}).get("result") or {}).get("result") or {}
                if val.get("value"):
                    break
                # 用带 body 轮询的 deferred 版本注入：慢加载页面在 body 出现前执行 panel 会直接返回
                _inject(cur, bjs + "\n;\n" + nav_guard + "\n;\n" + deferred)
                time.sleep(1)
        else:
            cur = _cur()
            if cur:
                _ensure_bridge(cur, timeout=10)
    # 立即返回，窗口注入在后台执行，点击不会出现长时间无响应
    threading.Thread(target=setup, daemon=True).start()
    return {"ok": True, "url": url}


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _allowed_origin(self):
        # 页面侧桥接请求既来自本机 file:// / 127.0.0.1 页面，也来自嵌入或独立窗口里的
        # 出版商 https 页面（原网页浮层的标注/AI/Zotero 全部走这里）；访问控制由
        # X-Lit-Token 承担，这里仅拒绝非 http(s) 的异常 Origin，并对合法来源回显 CORS。
        o = (self.headers.get("Origin") or "").strip()
        if not o or o == "null" or o.startswith("file://"):
            return True
        try:
            p = urllib.parse.urlsplit(o)
            return p.scheme in ("http", "https") and bool(p.hostname)
        except Exception:
            return False

    def _cors(self):
        o = (self.headers.get("Origin") or "").strip()
        if o and self._allowed_origin():
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Lit-Token")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")

    def _auth_ok(self):
        if self.headers.get("X-Lit-Token") != BRIDGE_TOKEN:
            self._json({"ok": False, "error": "unauthorized"}, 403)
            return False
        if not self._allowed_origin():
            self._json({"ok": False, "error": "forbidden origin"}, 403)
            return False
        return True

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if not self._allowed_origin():
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if 0 < n <= 1024 * 1024 else b"{}"

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(u.query)
        get = lambda k: (qs.get(k) or [""])[0]
        if u.path == "/health":
            return self._json({"ok": True, "base": str(BASE), "cdp": CDP_PORT, "embed_writes": EMBED_WRITES[0]})
        if not self._auth_ok():
            return
        if u.path == "/open":
            return self._json(open_window(get("type"), get("pmid")))
        if u.path == "/close":
            return self._json(close_embedded(get("pmid")))
        if u.path == "/embed/state":
            items = [{"pmid": p} for p, h in list(EMBED_HWNDS.items()) if _U32.IsWindow(h)]
            return self._json({"ok": True, "items": items})
        if u.path == "/api/meta":
            return self._json({"ok": True, **fulltext.article_meta(get("pmid"))})
        if u.path == "/api/reader/page":
            return self._json(reader_page_op(get("pmid"), get("op"), get("id")))
        if u.path == "/api/reading":
            try:
                r = requests.get(SERVICE + "/api/reading", params={"pmid": get("pmid")},
                                 headers=_headers(), timeout=15)
                return self._json(r.json(), r.status_code)
            except Exception as e:
                return self._json({"ok": False, "error": str(e)[:160]}, 502)
        self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        if not self._auth_ok():
            return
        u = urllib.parse.urlsplit(self.path)
        raw = self._body()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return self._json({"ok": False, "error": "invalid json"}, 400)
        try:
            if u.path == "/embed/rect":
                global EMBED_RECT
                EMBED_RECT = payload if isinstance(payload, dict) else None
                _embed_wake.set()
                return self._json({"ok": True, "clip": EMBED_CLIP[0]})
            if u.path == "/embed/nav":
                return self._json(embed_nav(payload.get("pmid"), payload.get("action")))
            if u.path == "/api/reading":
                r = requests.post(SERVICE + "/api/reading", json=payload,
                                  headers=_headers(), timeout=20)
                return self._json(r.json(), r.status_code)
            if u.path == "/api/zotero/push":
                r = requests.post(SERVICE + "/api/zotero/push", json=payload,
                                  headers=_headers(), timeout=60)
                return self._json(r.json(), r.status_code)
            if u.path == "/api/ai/chat":
                r = requests.post(SERVICE + "/api/ai/chat", json=payload,
                                  headers=_headers(), stream=True, timeout=(10, 300))
                answer = ""
                for line in r.iter_lines(decode_unicode=True):
                    if not line or not line.startswith("data:"):
                        continue
                    try:
                        o = json.loads(line[5:].strip())
                    except Exception:
                        continue
                    if o.get("type") == "delta":
                        answer += o.get("text") or ""
                    elif o.get("type") == "error":
                        return self._json({"ok": False, "error": o.get("error") or "生成失败"})
                r.close()
                return self._json({"ok": True, "answer": answer or "（没有返回内容）"})
        except Exception as e:
            return self._json({"ok": False, "error": str(e)[:200]}, 502)
        self._json({"ok": False, "error": "not found"}, 404)


def _run_pipeline_mode(extra_args):
    """冻结版以子进程方式运行周报流水线：LitAssistant.exe --pipeline [run_pipeline 参数]。

    窗口程序没有控制台（sys.stdout/stderr 为 None），这里先把输出重定向到日志文件，
    再在同一进程内调用 run_pipeline.main()，各步骤由 run_pipeline 以进程内方式执行。
    """
    try:
        (BASE / "logs").mkdir(parents=True, exist_ok=True)
        fp = open(BASE / "logs" / "pipeline_console.log", "a", encoding="utf-8")
        sys.stdout = fp
        sys.stderr = fp
    except Exception:
        pass
    try:
        os.chdir(str(BASE))
    except OSError:
        pass
    try:
        import run_pipeline
        rc = run_pipeline.main(extra_args)
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    except Exception:
        traceback.print_exc()
        rc = 1
    raise SystemExit(rc if isinstance(rc, int) else (0 if rc is None else 1))


def _main():
    global CDP_PORT, BRIDGE_PORT, RUNNING
    if "--reset-data" in sys.argv:
        # 安装器「清空旧数据」/ 卸载器「同时删除配置」调用：只清应用管理的用户数据与引导配置后直接退出
        try:
            product.reset_user_data()
        except Exception:
            pass
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            _U32.SetProcessDPIAware()
        except Exception:
            pass
    if "--pipeline" in sys.argv:
        i = sys.argv.index("--pipeline")
        _run_pipeline_mode(sys.argv[i + 1:])
        return
    if "--reset-profile" in sys.argv:
        _reset_profile()
    if "--service" in sys.argv:
        import serve_digest
        sys.argv = [sys.argv[0]]
        serve_digest.main()
        return
    try:
        product.ensure_data_root(BASE)
    except Exception:
        pass
    _log("desktop start base=%s force=%s" % (BASE, os.environ.get("LITASSISTANT_FORCE_START") or "0"))
    _restart_log("desktop start pid=%s base=%s force=%s argv=%r" % (
        os.getpid(), BASE, os.environ.get("LITASSISTANT_FORCE_START") or "0", sys.argv[1:]))
    if not _edge():
        _fatal("未找到 Microsoft Edge 或 Chrome 浏览器")
        return
    # 云同步：先完成一次同步（笔记本首次运行/拉取新一期简报、主机推送最新快照），再启动本地服务与窗口
    try:
        import cloud_sync
        cloud_sync.startup_sync()
    except Exception:
        pass
    ensure_service()
    if _already_running():
        return   # 已有运行实例，重复双击不覆盖其桥接注入
    digest = latest_digest()
    if not digest:
        _fatal("未找到 reports/digest_*.html")
        return
    _close_old_windows()
    CDP_PORT, BRIDGE_PORT = _pick_ports()
    try:
        (BASE / "data" / "bridge_info.json").write_text(
            json.dumps({"cdp": CDP_PORT, "bridge": BRIDGE_PORT, "token": BRIDGE_TOKEN}), encoding="utf-8")
    except OSError:
        pass
    httpd = ThreadingHTTPServer(("127.0.0.1", BRIDGE_PORT), Bridge)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    PROFILE.mkdir(parents=True, exist_ok=True)
    url = digest.resolve().as_uri() + "?litdesk=1"
    proc = subprocess.Popen(_edge_args(url), cwd=str(BASE),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = _wait_target(lambda u: "litdesk=1" in u or "digest_" in u, timeout=20)
    _ensure_bridge(t, timeout=15)

    def _close_own_windows():
        for tg in _cdp_targets():
            u = tg.get("url") or ""
            if tg.get("type") == "page" and ("litdesk=1" in u or "digest_" in u or "read.html" in u):
                _close_target(tg.get("id"))

    def guard():
        global RUNNING
        while RUNNING:
            time.sleep(1)
            try:
                # 切换数据根后：关闭当前窗口与桥接，由主循环收尾并以新数据根重启
                if product.restart_requested():
                    _restart_log("guard saw restart flag")
                    _close_own_windows()
                    time.sleep(0.6)
                    RUNNING = False
                    return
                _guard_tick()
            except Exception:
                try:
                    _log("guard tick error: " + traceback.format_exc()[-300:])
                except Exception:
                    pass

    def _guard_tick():
        if True:
            for pid, hwnd in list(EMBED_HWNDS.items()):
                if not _U32.IsWindow(hwnd):
                    st = EMBED_STATE.pop(pid, None)
                    if st:
                        st["stop"][0] = True
                    if EMBED_HWNDS.get(pid) == hwnd:
                        EMBED_HWNDS.pop(pid, None)
                        EMBED_TARGET.pop(pid, None)
                    _dispatch_embed_closed(pid)
                elif pid in EMBED_STATE:
                    _embed_wake.set()
            # 内嵌窗已设主窗口为 owner：最小化/还原随主窗口自动跟随，
            # 不再由这里 ShowWindow 强行显示/隐藏（否则会与同步线程互相打架、把窗口弹回来）
            for tg in _cdp_targets():
                u = tg.get("url") or ""
                if u.startswith("edge://permission-request-dialog"):
                    _close_target(tg.get("id"))
                elif tg.get("type") == "page" and ("litdesk=1" in u or "digest_" in u):
                    if tg.get("webSocketDebuggerUrl") and not _has_bridge(tg["webSocketDebuggerUrl"]):
                        _ensure_bridge(tg, timeout=6)
    threading.Thread(target=guard, daemon=True).start()

    try:
        empty_since = None
        while RUNNING:
            time.sleep(1)
            # 主循环也检查重启信号（不依赖 guard 线程存活）：切换数据根后立即收尾并重启
            if product.restart_requested():
                _log("restart requested (data_root switch)")
                _restart_log("main loop saw restart flag pid=%s base=%s" % (os.getpid(), BASE))
                _close_own_windows()
                time.sleep(0.6)
                break
            # Edge 启动器可能提前退出（把窗口交给常驻实例），不能据此关闭桥接；
            # 仅当 CDP 中本程序页面已全部消失超过 3 秒才退出。
            if proc.poll() is not None and not any(
                    x.get("type") == "page" for x in _cdp_targets()):
                if empty_since is None:
                    empty_since = time.time()
                elif time.time() - empty_since > 3:
                    break
            else:
                empty_since = None
    finally:
        RUNNING = False
        for pid in list(EMBED_HWNDS):
            close_embedded(pid)
        httpd.shutdown()
        try:
            httpd.server_close()
        except Exception:
            pass
    _restart_log("loop ended pid=%s base=%s flag=%s" % (os.getpid(), BASE, product.restart_requested()))
    if product.consume_restart_flag():
        # 数据根切换：稍等旧服务退出（端口释放）后以新数据根重新拉起桌面进程
        time.sleep(1.2)
        try:
            flags = 0
            if os.name == "nt":
                flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                         | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            env = dict(os.environ)
            # 本进程启动时把旧数据根写进了 LITASSISTANT_BASE；必须清掉，子进程才会按 bootstrap 解析到新数据根
            env.pop("LITASSISTANT_BASE", None)
            env["LITASSISTANT_FORCE_START"] = "1"
            args = [sys.executable] + [a for a in sys.argv[1:] if a != "--reset-profile"]
            child = subprocess.Popen(args, cwd=str(BASE), env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=flags, close_fds=True)
            _restart_log("respawned pid=%s args=%r cwd=%s" % (child.pid, args, BASE))
        except Exception:
            _restart_log("respawn failed: " + traceback.format_exc()[-500:])


def main():
    try:
        _main()
    except Exception:
        _fatal(traceback.format_exc())


if __name__ == "__main__":
    main()
