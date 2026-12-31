# -*- coding: utf-8 -*-
"""
图片序列 / 视频 -> 视频成片 + 上下对比视频 + 顺序拼接 工具
依赖：Python 标准库(tkinter) + 外部 ffmpeg/ffprobe

「上下对比」页：下轨素材单一入口，两种来源二选一：
  1. 视频文件：现成视频（mp4/mkv/...）直接作为对比片下半部分；
  2. 图片文件夹：编号帧序列串成画面，作为对比片下半部分。

「顺序拼接」页：把多个视频 / 图片序列按列表顺序首尾相接成一条成片，
参数一致时无损直拼，不一致时先统一规格再拼。

「设置」页：启动是否自动检查更新、路径历史保留条数、配置位置。
各路径框统一用可下拉的 PathCombo：点 ▾ 弹出浮层，里面能一边打字一边收窄历史路径，
省掉每次翻文件对话框；历史存在 config.json，跟着 _save_cfg / _restore_cfg 走。
"""
import os
import re
import sys
import shutil
import tempfile
import threading
import subprocess
import queue
import json
import time

# Windows 下子进程不弹控制台黑窗（后台静默运行）
_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
import glob
import urllib.request
import urllib.error
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_TITLE = "视频合成 · 对比 / 拼接 / 提亮 工具"
# 版本号单一真源：源码、打包文件名、更新比对都引用这一处。
APP_VERSION = "1.3.0"
REPO_OWNER = "ZhoCooper"
REPO_NAME = "video-compare-tool"
RELEASE_API = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases"
# Release 下载兜底源：原始 GitHub 优先，后面是国内加速镜像前缀（前缀后拼原始下载地址）。
# 公共镜像寿命短、可用性会变，下载时按顺序依次尝试，任一源下成且大小校验通过即停；
# 这里只代理 release 文件下载，不代理 api.github.com，版本清单仍走上面的 API。
RELEASE_DOWNLOAD_MIRRORS = (
    "",  # 原始 GitHub
    "https://ghproxy.net/",
    "https://gh-proxy.com/",
)
VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".ts")
IMG_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tiff")

# 路径历史：各路径框下拉里共用的"最近用过的路径"清单，存 config.json。
# 条数上限给几档可选，不让人填数字填出负数来；默认 12 条足够覆盖手头几个工程目录。
HISTORY_LIMIT_CHOICES = ("8", "12", "20", "30")
HISTORY_LIMIT_DEFAULT = "12"
# 任务队列里三种任务的显示名：类型键（源码内部用）→ 界面中文
JOB_KIND_LABEL = {"cmp": "对比 / 叠片", "join": "拼接", "bright": "提亮"}
# 配方预设记哪些参数：(界面变量名, 中文名)。只记参数不记路径——路径走历史清单那一套。
PRESET_FIELDS = (
    ("enc", "编码器"),
    ("crf", "对比页 CRF"),
    ("cmp_width", "对比片宽度"),
    ("res", "成片分辨率"),
    ("join_crf", "拼接 CRF"),
    ("join_res", "拼接分辨率"),
    ("join_fast", "无损直拼"),
    ("bright_crf", "提亮 CRF"),
    ("bright_level", "提亮档位"),
    ("bright_denoise", "提亮降噪"),
)
# 启动自动检查更新的延迟：先把界面画完、控件就绪，再联网，别让网络拖慢启动。
AUTO_CHECK_DELAY_MS = 3000

# 更新日志（单一真源）：新版本加在最前面，界面「设置 → 查看更新日志」和更新弹窗的兜底内容
# 都读这一处，别在文档里再抄一份条目正文（文档只说明"日志维护在这里"）。
CHANGELOG = (
    ("1.3.0", (
        "新增「任务队列」页：三个页都能把当前参数打成一条任务加进队列，一次排好多镜多版本，点「开始队列」依次跑完",
        "队列里能看每条任务的状态（待跑 / 跑中 / 完成 / 出错），可上移下移、移除、清空；跑中可「跑完这条就停」",
        "拼接页、提亮页支持从剪贴板粘贴路径入列（Ctrl+V 或按钮），不用一层层点文件对话框",
        "新增「配方预设」：把编码器 + CRF + 分辨率 + 提亮档位这些组合存成命名配方，一键切换，避免这次和上次不一致",
    )),
    ("1.2.0", (
        "检查更新发现新版本时，弹窗里直接显示该版本的更新内容（优先用 Release 说明，没填就用这里的日志）",
        "新增「更新日志」：设置页可离线查看每个版本改了什么",
    )),
    ("1.1.0", (
        "路径框加下拉栏：点 ▾ 弹出输入栏 + 历史路径清单，边打字边过滤、回车或单击填入",
        "启动 3 秒后自动检查更新，无新版 / 网络不通只写日志不弹窗；设置页可关掉",
        "新增「设置」页：自动检查开关、路径历史保留条数与清空、配置文件位置",
    )),
    ("1.0.0", (
        "首个可用版本：上下对比 / 叠片、顺序拼接、暗场提亮三页",
        "编码器自动 / CPU / NVENC 三档，NVENC 走恒定 QP（qp = CRF-1）",
        "配置记忆；检查更新 + 下载 + 临时批处理替换重启",
    )),
)

# 源码运行时的 ffmpeg 候选目录：不写死本机用户名 / 软件安装路径。
# 打包版 ffmpeg/ffprobe 由 spec 内置（见 resource_base_dir）；源码运行时按顺序找：
# 脚本 / exe 同目录 → PATH；都找不到就在界面手动指定 ffmpeg.exe。
FFMPEG_CANDIDATES = []


def resource_base_dir():
    """PyInstaller 打包后内置资源在 sys._MEIPASS；源码运行时为脚本目录。"""
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass and os.path.exists(meipass):
        return meipass
    return os.path.dirname(os.path.abspath(__file__))


def find_ffmpeg(manual=""):
    if manual and os.path.exists(manual):
        return manual
    # 1. 打包内置目录
    builtin = os.path.join(resource_base_dir(), "ffmpeg.exe")
    if os.path.exists(builtin):
        return builtin
    # 2. exe 同目录（绿色外置）
    ext_ff = os.path.join(os.path.dirname(sys.executable), "ffmpeg.exe")
    if os.path.exists(ext_ff):
        return ext_ff
    # 3. 本机候选路径
    for c in FFMPEG_CANDIDATES:
        if os.path.exists(c):
            return c
    # 4. PATH 中查找
    import shutil
    p = shutil.which("ffmpeg")
    if p:
        return p
    return ""


def parse_version(ver):
    """把 'v1.0.0' / '1.0' 拆成可比较的整数三元组，缺段补 0；非数字段忽略。"""
    ver = (ver or "").strip().lstrip("vV")
    parts = re.split(r"[.+-]", ver)
    out = []
    for p in parts:
        num = re.sub(r"\D", "", p)
        out.append(int(num) if num else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def _system_proxies():
    """合并环境变量代理与 Windows 注册表(IE)系统代理，返回 {scheme: proxy_url}。

    裸 urlopen 的默认代理探测在环境变量被占用时会漏读注册表系统代理，
    导致直连 GitHub 超时；这里统一把两边都兜一遍，读不到就回退直连。
    """
    proxies = dict(urllib.request.getproxies())
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
        server, _ = winreg.QueryValueEx(key, "ProxyServer")
        winreg.CloseKey(key)
        if enable and server:
            server = str(server).strip()
            if "=" not in server:
                url = server if "://" in server else "http://" + server
                proxies.setdefault("http", url)
                proxies.setdefault("https", url)
            else:
                for pair in server.split(";"):
                    if "=" in pair:
                        scheme, addr = pair.split("=", 1)
                        addr = addr.strip()
                        if addr:
                            if "://" not in addr:
                                addr = "http://" + addr
                            proxies[scheme.strip().lower()] = addr
    except OSError:
        pass
    return proxies


# 带系统代理的 opener：下载更新走它（本机下载经代理更稳）。
_PROXY_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler(_system_proxies()))
# 直连 opener：不带任何代理。API 经代理出口被 GitHub 匿名限流(403)时回退直连。
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# 下载沿用旧名，避免改动下载链路。
_UPDATE_OPENER = _PROXY_OPENER


def _fetch_release_info():
    """请求 Release latest：先代理 opener，失败再回退直连 opener，任一成功即返回 dict。

    代理出口 IP 可能被 GitHub 匿名限流(403)，此时直连往往仍能通；每个 opener 内部
    对偶发 TLS EOF / 超时重试 2 次，403 限流不重试直接换下一个 opener；都失败抛出最后异常。
    """
    last_err = None
    for opener in (_PROXY_OPENER, _DIRECT_OPENER):
        for attempt in range(1, 3):
            # 每个 opener / 重试都新建 Request，避免被上一条链路的 403 响应污染。
            req = urllib.request.Request(
                RELEASE_API, headers={"User-Agent": f"{REPO_NAME}/{APP_VERSION}"})
            try:
                with opener.open(req, timeout=15) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code == 403:
                    break  # 限流，换另一条链路，重试无益
                if attempt < 2:
                    time.sleep(2)
            except Exception as e:
                last_err = e
                if attempt < 2:
                    time.sleep(2)
    raise last_err


def _download_candidates(asset_url):
    """原始下载地址 + 各镜像前缀拼成候选源列表，按优先级依次尝试。"""
    if not asset_url:
        return []
    return [prefix + asset_url if prefix else asset_url
            for prefix in RELEASE_DOWNLOAD_MIRRORS]


def fps_rate(fps):
    """帧率 → ffmpeg 认的串（24 / 24000/1001）。

    23.976、29.97 这类 NTSC 帧率必须用分数串，写成 23.976 时间轴会慢慢漂。
    """
    f = float(fps or 0)
    if f <= 0:
        return "24"
    for num, den in ((24000, 1001), (30000, 1001), (48000, 1001),
                     (60000, 1001), (120000, 1001)):
        if abs(f - num / den) <= 0.01:
            return f"{num}/{den}"
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:.3f}".rstrip("0").rstrip(".")


def ffmpeg_frac(frac):
    """探测到的分数帧率 → ffmpeg 串（'24/1' → '24'，'24000/1001' 原样保留）"""
    s = str(frac or "").strip()
    if not s:
        return ""
    if "/" in s:
        a, b = s.split("/", 1)
        try:
            af, bf = float(a), float(b)
        except Exception:
            return ""
        if bf <= 0:
            return ""
        if abs(af / bf - round(af / bf)) < 1e-4:
            return str(int(round(af / bf)))
        return f"{int(round(af))}/{int(round(bf))}"
    return fps_rate(s)


def frac_value(frac):
    """'24000/1001' / '24/1' / '24' → 浮点帧率"""
    try:
        s = str(frac).strip()
        if "/" in s:
            a, b = s.split("/", 1)
            return float(a) / float(b) if float(b) else 0.0
        return float(s)
    except Exception:
        return 0.0


def frac_str(frac):
    """分数帧率串 → 界面上显示的帧率（24000/1001 → 23.976，24/1 → 24）"""
    v = frac_value(frac)
    if v <= 0:
        return ""
    if abs(v - round(v)) < 1e-4:
        return str(int(round(v)))
    return f"{v:.3f}".rstrip("0").rstrip(".")


def fps_from_probe(info):
    """从探测结果里取原片真实帧率串，优先用原始分数（24/1、24000/1001），
    不要用四舍五入后的浮点，否则 23.976 会变成 24 而慢慢漂。"""
    frac = (info or {}).get("fps_frac") or ""
    if frac and frac_value(frac) > 0:
        return frac
    v = (info or {}).get("fps") or 0
    return fps_rate(v) if v else ""


def ffprobe_json(ffprobe, path):
    """用 ffprobe 读取媒体信息，返回 dict"""
    if not ffprobe or not os.path.exists(ffprobe):
        return {}
    if not path or not os.path.exists(path):
        return {}
    cmd = [
        ffprobe, "-v", "error", "-show_streams", "-show_format",
        "-of", "json", path
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                             creationflags=_NO_WIN)
        data = json.loads(out.stdout or "{}")
    except Exception:
        return {}
    info = {"width": 0, "height": 0, "fps": 0.0, "fps_frac": "",
            "nb_frames": 0, "has_audio": False,
            "vcodec": "", "pix_fmt": "", "sar": "", "duration": 0.0,
            "acodec": "", "ar": 0, "ac": 0}
    for s in data.get("streams", []):
        if s.get("codec_type") == "video":
            info["width"] = int(s.get("width") or 0)
            info["height"] = int(s.get("height") or 0)
            for key in ("r_frame_rate", "avg_frame_rate"):
                fr = s.get(key, "0/0") or "0/0"
                v = frac_value(fr)
                if v > 0:
                    info["fps"] = round(v, 3)
                    info["fps_frac"] = fr
                    break
            info["nb_frames"] = int(s.get("nb_frames") or 0)
            # 顺序拼接要用到的编码侧信息（判断能否直接无损拼）
            info["vcodec"] = s.get("codec_name") or ""
            info["pix_fmt"] = s.get("pix_fmt") or ""
            sar = s.get("sample_aspect_ratio") or ""
            info["sar"] = "" if sar in ("0:1", "N/A") else sar
            try:
                if s.get("duration"):
                    info["duration"] = float(s.get("duration"))
            except Exception:
                pass
        elif s.get("codec_type") == "audio":
            info["has_audio"] = True
            info["acodec"] = s.get("codec_name") or ""
            info["ar"] = int(s.get("sample_rate") or 0)
            info["ac"] = int(s.get("channels") or 0)
    if not info["duration"]:
        try:
            info["duration"] = float((data.get("format") or {}).get("duration") or 0)
        except Exception:
            pass
    return info


def scan_image_sequence(img_dir):
    """扫描图片目录，识别编号序列。
    返回 dict: prefix, ext, digits, start, count, pattern, first, skipped, error
    编号位数按文件名里原始数字串的长度计算（不能转 int 后再取长度，
    否则 0001 的前导零会丢，被误判成 1 位/3 位，导致 ffmpeg 找不到帧）。
    目录里混有不同前缀 / 后缀时，取文件数最多的那一组作为主序列。
    """
    if not img_dir or not os.path.isdir(img_dir):
        return {"error": "图片文件夹无效"}
    files = [f for f in os.listdir(img_dir) if f.lower().endswith(IMG_EXTS)]
    if not files:
        return {"error": "文件夹内没有图片"}
    pat = re.compile(r"^(.*?)(\d+)(\.\w+)$")
    groups = {}  # (prefix, ext) -> [(num:int, num_str:str, fname), ...]
    unmatched = 0
    for f in files:
        m = pat.match(f)
        if m:
            prefix, num_str, ext = m.group(1), m.group(2), m.group(3).lower()
            groups.setdefault((prefix, ext), []).append((int(num_str), num_str, f))
        else:
            unmatched += 1
    if not groups:
        return {"error": "图片文件名缺少编号，无法识别序列"}
    # 取文件数最多的一组；并列时按键排序取第一个，保证结果稳定
    best_key = max(groups.keys(), key=lambda k: (len(groups[k]), k))
    prefix, ext = best_key
    members = groups[best_key]
    members.sort(key=lambda x: x[0])
    nums = [x[0] for x in members]
    widths = [len(x[1]) for x in members]
    # 位数取该组数字串长度的众数（等宽编号场景即其实际宽度）
    digits = max(set(widths), key=widths.count)
    start = nums[0]
    count = len(members)
    pattern = os.path.join(img_dir, f"{prefix}%0{digits}d{ext}")
    skipped = unmatched + sum(len(v) for k, v in groups.items() if k != (prefix, ext))
    return {
        "prefix": prefix, "ext": ext, "digits": digits,
        "start": start, "count": count, "pattern": pattern,
        "first": os.path.join(img_dir, members[0][2]), "skipped": skipped, "error": None
    }


def natkey(s):
    """自然排序键：数字段按数值比，超女2 排在 超女10 前面。"""
    key = []
    for part in re.split(r"(\d+)", (s or "").lower()):
        if part.isdigit():
            key.append((1, int(part), ""))
        elif part:
            key.append((0, 0, part))
    return key


def hms(sec):
    """秒 → 2:03.4 / 1:02:03 这样的时长文本。"""
    sec = max(0.0, float(sec or 0))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    if h:
        return f"{h}:{m:02d}:{s:04.1f}"
    return f"{m}:{s:04.1f}"


def concat_escape(path):
    """concat 清单里的路径：统一正斜杠，单引号按 ffmpeg 规矩转义。"""
    p = os.path.abspath(path).replace("\\", "/")
    return p.replace("'", "'\\''")


def clip_join_key(info):
    """把片段的编码参数压成可比较的键：键完全相同才能不重编码直接拼。"""
    info = info or {}
    has_a = bool(info.get("has_audio"))
    return (
        info.get("vcodec"), info.get("width"), info.get("height"),
        info.get("pix_fmt"),
        ffmpeg_frac(info.get("fps_frac") or "") or fps_rate(info.get("fps")),
        info.get("sar") or "1:1",
        has_a,
        info.get("acodec") if has_a else "",
        info.get("ar") if has_a else 0,
        info.get("ac") if has_a else 0,
    )


# ---------------- 编码器：CPU(x264) / 显卡(NVENC) ----------------
ENC_MODES = ["自动（有显卡用显卡）", "CPU（兼容最好）", "显卡（NVENC）"]
ENC_LABEL = {"x264": "CPU libx264", "nvenc": "显卡 NVENC"}

# 暗场提亮档位：先降噪（提亮会把噪点一起放大）→ curves 抬暗部黑场 → eq 调对比/伽马/亮度。
# curve: curves 滤镜暗部控制点（输入/输出，0=纯黑 1=纯白）；denoise: hqdn3d 四路参数。
BRIGHT_LEVELS = {
    "轻度提亮": {
        "curve": "0/0.08:0.25/0.35:1/1",
        "contrast": "1.05", "gamma": "1.35", "brightness": "0.02",
        "denoise": "1:1:4:4",
    },
    "标准提亮": {
        "curve": "0/0.15:0.3/0.5:1/1",
        "contrast": "1.10", "gamma": "1.70", "brightness": "0.05",
        "denoise": "1.5:1.5:6:6",
    },
    "强力提亮": {
        "curve": "0/0.22:0.3/0.6:1/1",
        "contrast": "1.15", "gamma": "2.20", "brightness": "0.09",
        "denoise": "2:2:8:8",
    },
}
BRIGHT_LEVEL_NAMES = list(BRIGHT_LEVELS.keys())


def detect_nvenc(ff, timeout=25):
    """真编一帧试试，光看 -encoders 列表不作数。

    笔记本双显卡（独显省电休眠 / 被其他程序占用）时 h264_nvenc 会在打开编码器
    那一步报错，列表里照样列得出来，所以必须实际编一帧确认。
    """
    if not ff or not os.path.exists(ff):
        return False, "找不到 ffmpeg"
    try:
        p = subprocess.run(
            [ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", "color=c=black:s=320x240:r=24:d=0.2",
             "-frames:v", "1", "-c:v", "h264_nvenc", "-pix_fmt", "yuv420p",
             "-f", "null", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, creationflags=_NO_WIN)
        if p.returncode == 0:
            return True, ""
        txt = (p.stdout or b"").decode("utf-8", "replace").strip()
        lines = [l for l in txt.splitlines() if l.strip()]
        return False, (lines[-1] if lines else f"ffmpeg 退出码 {p.returncode}")
    except Exception as e:
        return False, str(e)


def venc_args(enc, crf, fps_s=None):
    """视频编码参数（含恒定帧率控制）。

    显卡走 NVENC 的恒定 QP 模式。这里不用网上常见的 `-rc vbr -cq N -b:v 0`：
    本机实测（RTX 4060 + ffmpeg 6.1.1）那个写法 cq 不生效，cq16/19/23 编出来
    体积和 PSNR 几乎一模一样（20.4MB / 28.5dB），画质严重低于同等 CRF 的 x264。
    换成 `-rc constqp -qp N` 才受控：qp18 = 218MB/41.7dB，x264 crf18 = 198MB/42.4dB，
    所以 qp 取 crf-1 即与 x264 同档位（体积约 +10%）。
    """
    crf = int(crf)
    if enc == "nvenc":
        qp = max(1, min(51, crf - 1))
        args = ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                "-rc", "constqp", "-qp", str(qp),
                "-pix_fmt", "yuv420p"]
    else:
        args = ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                "-pix_fmt", "yuv420p"]
    if fps_s:
        args += ["-fps_mode", "cfr", "-r", str(fps_s)]
    return args


def _md_to_plain(text):
    """Release 说明是 Markdown：抹掉加粗 / 行内代码 / 标题井号标记，保留分行与列表。

    只做"看着干净"这一层的清理，不引第三方 Markdown 渲染库——弹窗里能读明白就够了，
    为一份说明多背一个依赖不值得。
    """
    out = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        s = line.replace("**", "").replace("__", "").replace("`", "")
        s = re.sub(r"^\s*#{1,6}\s*", "", s)
        out.append(s.rstrip())
    return "\n".join(out).strip()


def changelog_items(ver):
    """取某个版本在本程序更新日志里的条目（更新弹窗在 Release 没写说明时兜底）。"""
    key = str(ver or "").strip().lstrip("vV")
    for v, items in CHANGELOG:
        if v == key:
            return list(items)
    return []


def changelog_text():
    """把 CHANGELOG 拼成可读文本，标出当前版本。"""
    lines = []
    for v, items in CHANGELOG:
        lines.append(f"v{v}" + ("    ← 当前版本" if v == APP_VERSION else ""))
        lines.extend(f"  · {it}" for it in items)
        lines.append("")
    return "\n".join(lines).strip()


def cfg_path():
    """配置存放位置：%LOCALAPPDATA%\\视频合成工具\\config.json。

    不用 exe 同目录：程序可能被放在只读目录或 U 盘里，写不进去就记不住设置。
    """
    base = os.getenv("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "视频合成工具", "config.json")


def cfg_load():
    try:
        with open(cfg_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def cfg_save(d):
    """先写临时文件再原子替换，避免写到一半断电留下坏配置。"""
    p = cfg_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return True
    except Exception:
        return False


class PathCombo(ttk.Frame):
    """路径框 + 下拉浮层：浮层里有输入栏和历史路径清单，边打字边收窄。

    为什么不用 ttk.Combobox：Combobox 的下拉只是一份固定候选，既不能在下拉里边打字
    过滤，也会把条目截成一行；这里用 Toplevel 自绘浮层，行为跟编辑器"最近打开的目录"
    一样——点 ▾ 弹、输入即过滤、回车或单击即填入、Esc 或点别处即关。

    参数：
      var        —— 绑定的 StringVar（真正被各页读的值）
      history    —— 取历史清单的函数，返回 ["路径", ...]（最近的排前面）
      on_commit  —— 填入某个路径后的回调（记历史、保存配置用它）
    """

    def __init__(self, master, var, history, on_commit):
        super().__init__(master)
        self.var = var
        self._history_get = history
        self._on_commit = on_commit
        self._pop = None            # 浮层 Toplevel，None 表示没开
        self._listbox = None
        self._filter = None
        self._rows = []             # 浮层当前显示的路径，与列表行一一对应
        self._bind_click = None
        self._bind_cfg = None

        self.columnconfigure(0, weight=1)
        self.entry = ttk.Entry(self, textvariable=var)
        self.entry.grid(row=0, column=0, sticky="ew")
        self.btn = ttk.Button(self, text="▾", width=2, command=self.toggle)
        self.btn.grid(row=0, column=1, padx=(2, 0), sticky="ns")
        # 双击 / ↓ 也能开，照顾不爱摸鼠标找小三角的习惯
        self.entry.bind("<Double-Button-1>", lambda e: self.open())
        self.entry.bind("<Down>", self._open_by_key)

    # ---------- 开 / 关浮层 ----------
    def _open_by_key(self, e=None):
        self.open()
        return "break"

    def toggle(self):
        if self._pop is not None:
            self.close()
        else:
            self.open()

    def open(self):
        if self._pop is not None:
            self._focus_filter()
            return
        self._rows = self._paths()
        pop = tk.Toplevel(self)
        pop.withdraw()                      # 先藏起来，量完尺寸再落位，避免闪一下
        pop.overrideredirect(True)          # 去掉标题栏，看着像贴在下方的下拉栏
        try:
            pop.attributes("-topmost", True)
        except tk.TclError:
            pass

        box = ttk.Frame(pop, borderwidth=1, relief="solid")
        box.pack(fill="both", expand=True)
        self._filter = ttk.Entry(box)
        self._filter.pack(fill="x", padx=6, pady=(6, 4))
        self._filter.bind("<KeyRelease>", lambda e: self._refresh_rows())
        self._filter.bind("<Return>", self._commit_typed)
        self._filter.bind("<Down>", lambda e: self._move_sel(1))
        self._filter.bind("<Up>", lambda e: self._move_sel(-1))
        self._filter.bind("<Escape>", lambda e: self.close())

        body = ttk.Frame(box)
        body.pack(fill="both", expand=True, padx=6)
        self._listbox = tk.Listbox(body, height=8, activestyle="dotbox",
                                   exportselection=False, borderwidth=0,
                                   highlightthickness=0, font=("Microsoft YaHei", 9))
        sb = ttk.Scrollbar(body, orient="vertical", command=self._listbox.yview)
        self._listbox.configure(yscrollcommand=sb.set)
        self._listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._listbox.bind("<ButtonRelease-1>", self._pick_slot)
        self._listbox.bind("<Return>", self._pick_slot)
        self._listbox.bind("<Escape>", lambda e: self.close())

        ttk.Label(box, text="输入即过滤，回车确认；Esc 或点别处关闭",
                  foreground="gray").pack(anchor="w", padx=6, pady=(4, 6))

        self._refresh_rows()
        self._pop = pop

        # 宽度对齐输入框，贴它正下方；下面放不下就翻到上面去
        self.update_idletasks()
        w = max(self.entry.winfo_width(), 320)
        h = max(pop.winfo_reqheight(), 120)
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() + self.entry.winfo_height() + 2
        if y + h > self.winfo_screenheight() - 40:
            y = max(0, self.entry.winfo_rooty() - h - 2)
        pop.geometry(f"{w}x{h}+{x}+{y}")
        pop.deiconify()
        self._focus_filter()

        # 点主窗口别处就关；主窗口自己挪动/缩放时也关（浮层不跟着跑，省得错位）
        try:
            root = self.winfo_toplevel()
            self._bind_click = root.bind("<Button-1>", self._on_root_click, add="+")
            self._bind_cfg = root.bind("<Configure>", self._on_root_configure, add="+")
        except tk.TclError:
            pass
        pop.bind("<FocusOut>", self._on_focus_out)

    def _on_root_configure(self, event=None):
        # 只认主窗口自己的 Configure：子控件改变尺寸也会冒到顶层 bindtag，别误关
        try:
            if event is not None and event.widget is self.winfo_toplevel():
                self.close()
        except tk.TclError:
            pass

    def close(self):
        if self._pop is None:
            return
        pop, self._pop = self._pop, None
        try:
            root = self.winfo_toplevel()
            if self._bind_click:
                root.unbind("<Button-1>", self._bind_click)
            if self._bind_cfg:
                root.unbind("<Configure>", self._bind_cfg)
        except tk.TclError:
            pass
        self._bind_click = self._bind_cfg = None
        self._listbox = self._filter = None
        self._rows = []
        try:
            pop.destroy()
        except tk.TclError:
            pass

    # ---------- 浮层内部 ----------
    def _paths(self):
        try:
            return [str(p) for p in (self._history_get() or []) if str(p).strip()]
        except Exception:
            return []

    def _focus_filter(self):
        if self._filter is not None:
            try:
                self._filter.focus_force()
                self._filter.selection_range(0, "end")
            except tk.TclError:
                pass

    def _refresh_rows(self):
        if self._listbox is None or self._filter is None:
            return
        kw = self._filter.get().strip().lower().replace("/", "\\")
        rows = self._paths()
        if kw:
            rows = [p for p in rows if kw in p.lower().replace("/", "\\")]
        self._rows = rows
        lb = self._listbox
        lb.delete(0, "end")
        if not rows:
            lb.insert("end", "（没有匹配的历史路径，直接在上面输入完整路径后回车）")
            lb.itemconfig(0, foreground="gray")
            return
        for i, p in enumerate(rows):
            # 失效路径照样留着（可能只是盘没插），只标灰，点一下还能改成新路径
            ok = os.path.exists(p)
            lb.insert("end", p if ok else p + "    （已失效）")
            if not ok:
                lb.itemconfig(i, foreground="gray")
        lb.selection_set(0)

    def _move_sel(self, delta):
        lb = self._listbox
        if lb is None or not self._rows:
            return "break"
        cur = lb.curselection()
        i = (cur[0] if cur else 0) + delta
        i = max(0, min(len(self._rows) - 1, i))
        lb.selection_clear(0, "end")
        lb.selection_set(i)
        lb.see(i)
        return "break"

    def _pick_slot(self, e=None):
        lb = self._listbox
        if lb is not None and self._rows:
            cur = lb.curselection()
            if cur and cur[0] < len(self._rows):
                self._commit(self._rows[cur[0]])
                return "break"
        return self._commit_typed()

    def _commit_typed(self, e=None):
        p = (self._filter.get() if self._filter is not None else "").strip()
        if not p:
            return "break"
        self._commit(p.strip('"'))
        return "break"

    def _commit(self, path):
        path = (path or "").strip().strip('"')
        if not path:
            return
        self.var.set(path)
        self.close()
        if self._on_commit:
            try:
                self._on_commit(path)
            except Exception:
                pass

    def _on_root_click(self, event=None):
        # 点自己和自己的 ▾ 不算"点别处"，否则会在 toggle 之前先关掉再重开
        if event is not None and event.widget in (self.entry, self.btn):
            return
        self.close()

    def _on_focus_out(self, e=None):
        # 焦点跑到别的程序才算真关；点到浮层内部（列表）时焦点还在浮层里
        try:
            w = self._pop.focus_get() if self._pop is not None else None
        except tk.TclError:
            w = None
        if w is None:
            self.close()


class NotesDialog(tk.Toplevel):
    """带可滚动正文的小弹窗：显示"发现新版本"的更新内容，也复用给更新日志。

    为什么不用 messagebox：它不能滚动，Release 说明长一点就被截断，也塞不下"打开 Release"
    这类额外的按钮。外观尽量沿用系统弹窗那种老实样子（白底、底部按钮、Esc/关闭即取消），
    不为了好看另造一套皮肤。
    """

    def __init__(self, master, title, headline, notes, buttons=(), width=600, height=420):
        super().__init__(master)
        self.title(title)
        self.transient(master)
        self.result = None

        wrap = ttk.Frame(self, padding=(14, 12))
        wrap.pack(fill="both", expand=True)

        head = ttk.Frame(wrap)
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text="⬆", font=("Segoe UI", 16), foreground="#0a6fc2").pack(
            side="left", padx=(2, 10), anchor="n")
        ttk.Label(head, text=headline, font=("Microsoft YaHei", 10, "bold"),
                  wraplength=width - 110, justify="left").pack(side="left", anchor="w")

        # 按钮行先占住底部，正文再吃掉剩下的空间。
        # 反过来（先 pack 正文再 pack 按钮）正文的 expand 会把按钮挤成 1px 高，
        # 弹窗底部就看不见"关闭 / 立即更新"了。
        foot = ttk.Frame(wrap)
        foot.pack(side="bottom", fill="x", pady=(10, 0))
        for text, value in buttons:
            ttk.Button(foot, text=text, command=lambda v=value: self._done(v)).pack(
                side="right", padx=(6, 0))

        body = ttk.Frame(wrap)
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, wrap="word", borderwidth=1, relief="solid",
                            font=("Microsoft YaHei", 9), background="#fbfbfb",
                            padx=8, pady=6)
        sb = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.text.insert("1.0", notes or "（没有更新说明）")
        self.text.configure(state="disabled")

        self.protocol("WM_DELETE_WINDOW", lambda: self._done(None))
        self.bind("<Escape>", lambda e: self._done(None))
        self.geometry(f"{width}x{height}")
        # 居中到主窗口上，别开在屏幕角落。
        # 注意：位置要跟尺寸写在同一条 geometry 里——窗口还没映射时只给 "+x+y"
        # 会把尺寸留成 1x1，弹出来是个小方块。
        self.update_idletasks()
        try:
            x = master.winfo_rootx() + max(0, (master.winfo_width() - width) // 2)
            y = master.winfo_rooty() + max(0, (master.winfo_height() - height) // 3)
            self.geometry(f"{width}x{height}+{x}+{y}")
        except tk.TclError:
            pass

    def _done(self, value):
        self.result = value
        self.destroy()


def ask_notes(master, title, headline, notes, buttons=(), width=600, height=420):
    """同步弹出一个正文对话框，返回被点按钮的 value（关窗口 / Esc 返回 None）。"""
    dlg = NotesDialog(master, title, headline, notes, buttons, width, height)
    try:
        dlg.grab_set()
    except tk.TclError:
        pass
    master.wait_window(dlg)
    return dlg.result


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("920x820")
        self.minsize(860, 700)
        self.ffmpeg = tk.StringVar()
        self.ffprobe = tk.StringVar()
        self.src = tk.StringVar()          # 上轨：原片视频
        self.bot_video = tk.StringVar()     # 下轨：视频文件（可选）
        self.imgdir = tk.StringVar()         # 下轨：图片文件夹（可选）
        self.bot_src = tk.StringVar()        # 下轨统一显示路径
        self.outdir = tk.StringVar()
        self.out_file = tk.StringVar()       # 覆盖目标视频文件（可选，与目录二选一）
        self.outname = tk.StringVar()
        self.fps = tk.StringVar(value="24")
        self.follow_fps = tk.BooleanVar(value=True)   # 帧率跟随原片（默认开）
        self.crf = tk.StringVar(value="18")
        self.res = tk.StringVar(value="自动（跟随原片）")
        self.cmp_width = tk.StringVar(value="1920")
        # 配置（编码器选择 + 各级目录）跨次启动记住
        self.cfg = cfg_load()
        self._dlg_dirs = dict(self.cfg.get("dirs") or {})
        _enc0 = self.cfg.get("enc") if self.cfg.get("enc") in ENC_MODES else ENC_MODES[0]
        self.enc = tk.StringVar(value=_enc0)   # 编码器（两页共用）
        # 路径历史与更新开关：都跟着 config.json 走，先读出来再建界面，控件初次显示就是对的
        _hist0 = self.cfg.get("history") or {}
        self._hist = [str(x) for x in (_hist0.get("paths") or []) if str(x).strip()]
        _lim0 = str(_hist0.get("limit") or "")
        self.hist_limit = tk.StringVar(
            value=_lim0 if _lim0 in HISTORY_LIMIT_CHOICES else HISTORY_LIMIT_DEFAULT)
        _upd0 = self.cfg.get("update") or {}
        self.auto_check = tk.BooleanVar(value=bool(_upd0.get("auto_check", True)))
        self._checking = False
        self._updating = False
        self._silent_check = False
        self._auto_job = None
        self._hist_info = None                  # 设置页里"已记录 N 条"的标签，建界面后才有
        self._nvenc_cache = {}                          # ff路径 -> (可用, 原因)
        self.make_solo = tk.BooleanVar(value=True)
        self.make_cmp = tk.BooleanVar(value=True)
        self.make_blend = tk.BooleanVar(value=False)

        # ---- 顺序拼接页 ----
        self.clips = []                        # [{kind:'video'|'img', path, info, seq, duration}]
        self.join_outdir = tk.StringVar()
        self.join_out_file = tk.StringVar()
        self.join_outname = tk.StringVar()
        self.join_fps = tk.StringVar(value="24")
        self.join_follow = tk.BooleanVar(value=True)   # 帧率跟随第一段
        self.join_crf = tk.StringVar(value="18")
        self.join_res = tk.StringVar(value="跟随第一段")
        self.join_fast = tk.BooleanVar(value=True)     # 参数一致时直接无损拼接
        self.join_keep_tmp = tk.BooleanVar(value=False)
        self.join_sum = tk.StringVar(value="尚未添加片段")
        self.join_running = False
        # 选中片段的取用范围（秒，留空 = 整段）
        self.join_in = tk.StringVar()
        self.join_out = tk.StringVar()
        self.join_clipinfo = tk.StringVar(value="未选中片段")
        self._drag_iid = ""
        self._drag_moved = False
        self._filling_range = False

        # ---- 视频提亮页 ----
        self.bright_clips = []              # [{path, info}]
        self.bright_outdir = tk.StringVar()
        self.bright_level = tk.StringVar(value=BRIGHT_LEVEL_NAMES[1])
        self.bright_denoise = tk.BooleanVar(value=True)
        self.bright_crf = tk.StringVar(value="18")
        self.bright_running = False
        self._preview_busy = False
        self._preview_img = None           # PhotoImage 引用，防被 GC 回收
        self._preview_tmp = ""

        self.running = False
        self._syncing = False
        self._queue = queue.Queue()
        self._probe_job = None
        self._src_info = {}

        # ---- 任务队列 ----
        self.jobs = []                 # [{id, kind, label, out, args, status}]
        self._job_seq = 0
        self.queue_running = False
        self.queue_stop = False
        # 队列里跑任务时置 True：收尾只写日志、不弹窗，免得一个任务一弹把人堵在屏幕前
        self.queue_active = False

        # ---- 配方预设 ----
        self.presets = {}              # {名字: 参数快照}
        self.preset_name = tk.StringVar()

        self._build_ui()
        self._locate_ffmpeg()
        # 下轨输入栏手改后自动判定视频 / 图片目录；输出文件名手改后同步覆盖目标文件名
        self.bot_src.trace_add("write", lambda *a: self._sync_bot_source())
        self.outname.trace_add("write", lambda *a: self._sync_outfile_name())
        # 原片一变就重新读帧率；勾选"跟随原片"时把帧率框锁成只读
        self.src.trace_add("write", lambda *a: self._schedule_src_probe())
        self.follow_fps.trace_add("write", lambda *a: self._apply_follow_state())
        self.join_follow.trace_add("write", lambda *a: self._apply_join_follow())
        self._refresh_mode()
        self._join_refresh()
        self._restore_cfg()
        self._refresh_hist_info()
        self.after(100, self._drain_queue)
        # 启动自动检查更新：延后一点，等界面画完再联网；关掉开关就一次也不查
        if self.auto_check.get():
            self._auto_job = self.after(AUTO_CHECK_DELAY_MS, self._auto_check_update)

    # ---------- 配置记忆 ----------
    def _save_cfg(self):
        """把编码器选择、各级目录、路径历史、更新开关写进配置文件，下次启动直接沿用。"""
        self.cfg = {
            "enc": self.enc.get(),
            "paths": {
                "src": self.src.get().strip(),
                "bot": self.bot_src.get().strip(),
                "out": self.out_file.get().strip() or self.outdir.get().strip(),
                "join_out": self.join_out_file.get().strip() or self.join_outdir.get().strip(),
                "bright_out": self.bright_outdir.get().strip(),
            },
            "bright": {
                "level": self.bright_level.get(),
                "denoise": bool(self.bright_denoise.get()),
            },
            "dirs": self._dlg_dirs,
            "history": {
                "paths": list(self._hist),
                "limit": self._hist_limit_int(),
            },
            "update": {
                "auto_check": bool(self.auto_check.get()),
            },
            "presets": dict(self.presets),
        }
        cfg_save(self.cfg)

    def _restore_cfg(self):
        """回填上次的原片 / 素材 / 输出位置；路径已不存在就跳过，不拿死路径挡路。"""
        p = self.cfg.get("paths") or {}
        restored = []
        src = (p.get("src") or "").strip()
        if src and os.path.exists(src):
            self.src.set(src)
            restored.append("原片")
        bot = (p.get("bot") or "").strip()
        if bot and os.path.exists(bot):
            self.bot_src.set(bot)
            restored.append("素材")
        out = (p.get("out") or "").strip()
        if out:
            if os.path.isdir(out):
                self.outdir.set(out)
                restored.append("输出目录")
            elif os.path.isfile(out):
                self.out_file.set(out)
                self.outdir.set(out)
                restored.append("覆盖目标")
        jo = (p.get("join_out") or "").strip()
        if jo:
            if os.path.isdir(jo):
                self.join_outdir.set(jo)
                restored.append("拼接输出目录")
            elif os.path.isfile(jo):
                self.join_out_file.set(jo)
                restored.append("拼接覆盖目标")
        bo = (p.get("bright_out") or "").strip()
        if bo and os.path.isdir(bo):
            self.bright_outdir.set(bo)
            restored.append("提亮输出目录")
        br = self.cfg.get("bright") or {}
        if br.get("level") in BRIGHT_LEVELS:
            self.bright_level.set(br["level"])
        if "denoise" in br:
            self.bright_denoise.set(bool(br["denoise"]))
        self._sync_level_btn_state(self.bright_level.get())
        # 配方预设：老配置没有这一项就当空清单，不报错
        pre = self.cfg.get("presets")
        if isinstance(pre, dict):
            self.presets = {str(k): v for k, v in pre.items() if isinstance(v, dict)}
        self._preset_refresh()
        # 历史清单按当前条数上限截一刀（上限改小过，旧清单可能还超）
        if len(self._hist) > self._hist_limit_int():
            self._hist = self._hist[:self._hist_limit_int()]
        if restored or self.enc.get() != ENC_MODES[0]:
            self.log_msg(f"[配置] 已沿用上次设置（编码器：{self.enc.get()}"
                         + (f"；路径：{'、'.join(restored)}" if restored else "") + "）")

    def _dlg_dir(self, key):
        """文件对话框的起始目录：上次在这个框里选的目录，失效就不用。"""
        d = (self._dlg_dirs.get(key) or "").strip()
        return d if d and os.path.isdir(d) else ""

    def _dlg_kw(self, key):
        d = self._dlg_dir(key)
        return {"initialdir": d} if d else {}

    def _remember_dir(self, key, p):
        if not p:
            return
        d = p if os.path.isdir(p) else os.path.dirname(p)
        if d:
            self._dlg_dirs[key] = d
        self._hist_add(p, save=False)
        self._save_cfg()

    # ---------- 路径历史 ----------
    def _hist_limit_int(self):
        try:
            return max(1, int(self.hist_limit.get()))
        except (ValueError, TypeError):
            return int(HISTORY_LIMIT_DEFAULT)

    def _hist_list(self):
        """给各 PathCombo 取用的历史清单（最近的排最前）。"""
        return list(self._hist)

    def _hist_add(self, p, save=True):
        """把用过的路径记进历史：去重（Windows 不区分大小写 / 斜杠）、置顶、按上限截断。

        只记真正用过的路径（选中的、手输回车确认的、出片用到的），打错没确认的不进清单，
        免得攒一堆无效路径把好用的挤掉。
        """
        p = (p or "").strip().strip('"')
        if not p:
            return
        # 只记真实存在的路径：手打错一个字母就攒进历史，会把这些好用的挤下去。
        # 已经记过、后来失效的照样留着（可能只是盘没插），下拉里标灰，不当场删。
        if not os.path.exists(p):
            return
        key = os.path.normcase(os.path.normpath(p))
        keep = [x for x in self._hist
                if os.path.normcase(os.path.normpath(str(x))) != key]
        keep.insert(0, p)
        self._hist = keep[:self._hist_limit_int()]
        if save:
            self._save_cfg()
            self._refresh_hist_info()

    def _path_committed(self, key, p):
        """下拉里确认了某个路径：记历史 + 记住这个框的对话框起始目录 + 存配置。"""
        p = (p or "").strip().strip('"')
        if not p:
            return
        self._hist_add(p, save=False)
        d = p if os.path.isdir(p) else os.path.dirname(p)
        if d:
            self._dlg_dirs[key] = d
        self._save_cfg()
        self._refresh_hist_info()

    def _outdir_committed(self, p):
        """输出框下拉里确认路径：是视频文件就按"覆盖目标"处理（同「选视频…」），否则当输出目录。"""
        p = (p or "").strip().strip('"')
        if not p:
            return
        if os.path.isfile(p) and os.path.splitext(p)[1].lower() in VIDEO_EXTS:
            self.out_file.set(p)
            self.outdir.set(p)
            if not self.outname.get():
                self.outname.set(os.path.splitext(os.path.basename(p))[0])
        else:
            self.outdir.set(p)
            self.out_file.set("")
        self._path_committed("out", p)

    def _refresh_hist_info(self):
        """设置页里刷新"已记录 N 条 / 上限 M 条"这行字。"""
        if self._hist_info is None:
            return
        try:
            self._hist_info.configure(
                text=f"已记录 {len(self._hist)} 条（上限 {self._hist_limit_int()} 条）")
        except tk.TclError:
            pass

    def _on_hist_limit_change(self):
        """改条数上限：立即按新上限截断，并保存。"""
        self._hist = self._hist[:self._hist_limit_int()]
        self._save_cfg()
        self._refresh_hist_info()
        self.log_msg(f"[配置] 路径历史保留条数改为 {self._hist_limit_int()} 条")

    def _hist_clear(self):
        if not self._hist:
            messagebox.showinfo("路径历史", "还没有记录任何路径。")
            return
        if not messagebox.askyesno("清空路径历史",
                                   f"将清空 {len(self._hist)} 条历史路径，界面里已填的路径不受影响。\n是否继续？"):
            return
        self._hist = []
        self._save_cfg()
        self._refresh_hist_info()
        self.log_msg("[配置] 路径历史已清空")

    def _open_cfg_folder(self):
        """打开配置文件所在文件夹，方便手改或备份。"""
        d = os.path.dirname(cfg_path())
        try:
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:
            messagebox.showwarning("打开失败", f"{d}\n{e}")

    # ---------- UI ----------
    def _build_ui(self):
        root = ttk.Frame(self)
        root.pack(fill="both", expand=True, padx=10, pady=(10, 6))

        # 顶部工具条：版本号 + 检查更新
        bar = ttk.Frame(root)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text=f"v{APP_VERSION}", foreground="gray").pack(side="left")
        self.btn_check = ttk.Button(bar, text="检查更新",
                                    command=lambda: self._on_check_update())
        self.btn_check.pack(side="right")

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        tab_cmp = ttk.Frame(self.nb)
        tab_join = ttk.Frame(self.nb)
        tab_bright = ttk.Frame(self.nb)
        tab_queue = ttk.Frame(self.nb)
        tab_set = ttk.Frame(self.nb)
        self.nb.add(tab_cmp, text="   上下对比 / 叠片   ")
        self.nb.add(tab_join, text="   顺序拼接   ")
        self.nb.add(tab_bright, text="   视频提亮   ")
        self.nb.add(tab_queue, text="   任务队列   ")
        self.nb.add(tab_set, text="   设置   ")
        self.tab_queue = tab_queue
        self._build_compare_tab(tab_cmp)
        self._build_join_tab(tab_join)
        self._build_bright_tab(tab_bright)
        self._build_queue_tab(tab_queue)
        self._build_settings_tab(tab_set)

        # 日志（两页共用一份）
        logf = ttk.LabelFrame(root, text="日志")
        logf.pack(fill="both", expand=True, pady=(6, 0))
        self.log = tk.Text(logf, height=11, wrap="word", state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=6, pady=6)

    def _build_compare_tab(self, frm):
        pad = {"padx": 8, "pady": 5}

        # 上轨：原片视频
        ttk.Label(frm, text="原片视频：").grid(row=0, column=0, sticky="w", **pad)
        self.pc_src = PathCombo(frm, self.src, self._hist_list,
                                lambda p: self._path_committed("src", p))
        self.pc_src.grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(frm, text="浏览…", command=self.pick_src).grid(row=0, column=2, **pad)

        # 下轨素材：视频文件 / 图片文件夹 二选一
        ttk.Label(frm, text="素材：").grid(row=1, column=0, sticky="w", **pad)
        self.pc_bot = PathCombo(frm, self.bot_src, self._hist_list,
                                lambda p: self._path_committed("bot", p))
        self.pc_bot.grid(row=1, column=1, sticky="ew", **pad)
        bot_btns = ttk.Frame(frm)
        bot_btns.grid(row=1, column=2, **pad)
        ttk.Button(bot_btns, text="选视频…", command=self.pick_bot_video).pack(side="left", padx=2)
        ttk.Button(bot_btns, text="选图片…", command=self.pick_imgdir).pack(side="left", padx=2)

        # 输出位置：文件夹 / 覆盖视频文件 二选一
        ttk.Label(frm, text="输出保存到：").grid(row=2, column=0, sticky="w", **pad)
        self.pc_out = PathCombo(frm, self.outdir, self._hist_list, self._outdir_committed)
        self.pc_out.grid(row=2, column=1, sticky="ew", **pad)
        out_btns = ttk.Frame(frm)
        out_btns.grid(row=2, column=2, **pad)
        ttk.Button(out_btns, text="选文件夹…", command=self.pick_outdir).pack(side="left", padx=2)
        ttk.Button(out_btns, text="选视频…", command=self.pick_outfile).pack(side="left", padx=2)

        # 输出文件名
        ttk.Label(frm, text="输出文件名：").grid(row=3, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=self.outname).grid(row=3, column=1, sticky="ew", **pad)
        ttk.Label(frm, text="（留空则自动取名）", foreground="gray").grid(row=3, column=2, sticky="w", **pad)

        frm.columnconfigure(1, weight=1)

        # 参数区
        param = ttk.LabelFrame(frm, text="参数")
        param.grid(row=4, column=0, columnspan=3, sticky="ew", **pad)

        ttk.Label(param, text="帧率 FPS：").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.fps_entry = ttk.Entry(param, textvariable=self.fps, width=8, state="readonly")
        self.fps_entry.grid(row=0, column=1, padx=6)
        ttk.Checkbutton(param, text="跟随原片", variable=self.follow_fps).grid(row=0, column=2, sticky="w")
        ttk.Label(param, text="画质 CRF：").grid(row=0, column=3, sticky="w", padx=6)
        ttk.Entry(param, textvariable=self.crf, width=8).grid(row=0, column=4, padx=6)

        ttk.Label(param, text="成片分辨率：").grid(row=1, column=0, sticky="w", padx=6, pady=6)
        ttk.Combobox(param, textvariable=self.res, width=16, state="readonly",
                      values=["自动（跟随原片）", "1920×1080", "3840×2160", "保持图片原始分辨率"]
                      ).grid(row=1, column=1, columnspan=2, sticky="w", padx=6)

        ttk.Label(param, text="对比片宽度：").grid(row=1, column=3, sticky="w", padx=6, pady=6)
        ttk.Entry(param, textvariable=self.cmp_width, width=8).grid(row=1, column=4, padx=6)

        ttk.Label(param, text="编码器：").grid(row=2, column=0, sticky="w", padx=6, pady=(0, 6))
        cb = ttk.Combobox(param, textvariable=self.enc, width=16, state="readonly",
                          values=ENC_MODES)
        cb.grid(row=2, column=1, columnspan=2, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._save_cfg())
        ttk.Label(param, text="显卡编码快 6~9 倍，体积约 +10%；不可用时自动回退 CPU。",
                  foreground="gray").grid(row=2, column=3, columnspan=2, sticky="w", padx=6)

        # 选项
        opt = ttk.Frame(frm)
        opt.grid(row=5, column=0, columnspan=3, sticky="w", **pad)
        self.chk_solo = ttk.Checkbutton(opt, text="生成图片合成成片", variable=self.make_solo)
        self.chk_solo.pack(side="left", padx=6)
        ttk.Checkbutton(opt, text="生成上下对比视频", variable=self.make_cmp).pack(side="left", padx=6)
        ttk.Checkbutton(opt, text="生成叠片视频（各 50% 混合）", variable=self.make_blend).pack(side="left", padx=6)

        # 生成按钮 + 加入队列（队列页统一排队跑，多镜多版本不用守在这儿）
        runrow = ttk.Frame(frm)
        runrow.grid(row=6, column=0, columnspan=3, sticky="ew", padx=6, pady=10)
        runrow.columnconfigure(0, weight=1)
        self.btn = ttk.Button(runrow, text="开 始 生 成", command=self.start)
        self.btn.grid(row=0, column=0, sticky="ew")
        self.btn_queue_cmp = ttk.Button(runrow, text="加入队列", width=11,
                                        command=self.queue_add_cmp)
        self.btn_queue_cmp.grid(row=0, column=1, padx=(6, 0))

    def _build_join_tab(self, frm):
        """顺序拼接页：把多个视频 / 图片序列按列表顺序首尾相接成一条成片。"""
        pad = {"padx": 8, "pady": 5}
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(1, weight=1)

        ttk.Label(frm, text="片段（按下面列表顺序，从上到下首尾相接；按住行可以直接拖拽改顺序）：").grid(
            row=0, column=0, columnspan=2, sticky="w", **pad)

        listf = ttk.Frame(frm)
        listf.grid(row=1, column=0, columnspan=2, sticky="nsew", **pad)
        listf.columnconfigure(0, weight=1)
        cols = ("no", "kind", "file", "dur", "cut", "detail")
        self.clip_tree = ttk.Treeview(listf, columns=cols, show="headings", height=9,
                                      selectmode="browse")
        heads = {"no": ("序", 40), "kind": ("类型", 76), "file": ("文件 / 目录", 300),
                 "dur": ("时长", 70), "cut": ("取用", 96), "detail": ("规格", 214)}
        for c, (text, w) in heads.items():
            self.clip_tree.heading(c, text=text)
            self.clip_tree.column(c, width=w, anchor="w" if c in ("kind", "file", "detail") else "center",
                                  stretch=(c == "file"))
        self.clip_tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(listf, orient="vertical", command=self.clip_tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.clip_tree.configure(yscrollcommand=sb.set)

        bar = ttk.Frame(frm)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)
        addbar = ttk.Frame(bar)
        addbar.pack(anchor="w")
        ttk.Button(addbar, text="添加视频…", command=self.join_add_videos).pack(side="left", padx=2)
        ttk.Button(addbar, text="添加图片序列…", command=self.join_add_imgdir).pack(side="left", padx=2)
        ttk.Button(addbar, text="添加文件夹…", command=self.join_add_folder).pack(side="left", padx=2)
        ttk.Button(addbar, text="从剪贴板加入", command=self.join_add_clipboard).pack(side="left", padx=2)
        movebar = ttk.Frame(bar)
        movebar.pack(anchor="w", pady=(4, 0))
        ttk.Button(movebar, text="上移", command=lambda: self.join_move(-1)).pack(side="left", padx=2)
        ttk.Button(movebar, text="下移", command=lambda: self.join_move(1)).pack(side="left", padx=2)
        ttk.Button(movebar, text="移除", command=self.join_remove).pack(side="left", padx=2)
        ttk.Button(movebar, text="清空", command=self.join_clear).pack(side="left", padx=2)
        ttk.Button(movebar, text="按文件名排序", command=self.join_sort_by_name).pack(side="left", padx=2)

        # 选中片段的取用范围（掐头去尾）
        rangef = ttk.Frame(frm)
        rangef.grid(row=3, column=0, columnspan=2, sticky="ew", **pad)
        ttk.Label(rangef, text="选中片段取用范围：").pack(side="left")
        ttk.Label(rangef, text="入点").pack(side="left", padx=(6, 2))
        ttk.Entry(rangef, textvariable=self.join_in, width=8).pack(side="left")
        ttk.Label(rangef, text="秒").pack(side="left", padx=(1, 6))
        ttk.Label(rangef, text="出点").pack(side="left", padx=(6, 2))
        ttk.Entry(rangef, textvariable=self.join_out, width=8).pack(side="left")
        ttk.Label(rangef, text="秒").pack(side="left", padx=(1, 6))
        ttk.Button(rangef, text="应用", command=self.join_apply_range).pack(side="left", padx=2)
        ttk.Button(rangef, text="恢复整段", command=self.join_clear_range).pack(side="left", padx=2)
        ttk.Label(rangef, textvariable=self.join_clipinfo, foreground="#444").pack(side="left", padx=8)

        ttk.Label(frm, textvariable=self.join_sum, foreground="#444").grid(
            row=4, column=0, columnspan=2, sticky="w", padx=10)

        # 输出位置：文件夹 / 覆盖视频文件 二选一
        ttk.Label(frm, text="输出保存到：").grid(row=5, column=0, sticky="w", **pad)
        outrow = ttk.Frame(frm)
        outrow.grid(row=5, column=1, sticky="ew", padx=(0, 8), pady=5)
        outrow.columnconfigure(0, weight=1)
        self.pc_join_out = PathCombo(
            outrow, self.join_outdir, self._hist_list,
            lambda p: self._path_committed("join_out", p))
        self.pc_join_out.grid(row=0, column=0, sticky="ew")
        ttk.Button(outrow, text="选文件夹…", command=self.join_pick_outdir).grid(row=0, column=1, padx=2)
        ttk.Button(outrow, text="选视频…", command=self.join_pick_outfile).grid(row=0, column=2, padx=2)

        ttk.Label(frm, text="输出文件名：").grid(row=6, column=0, sticky="w", **pad)
        namerow = ttk.Frame(frm)
        namerow.grid(row=6, column=1, sticky="ew", padx=(0, 8), pady=5)
        namerow.columnconfigure(0, weight=1)
        ttk.Entry(namerow, textvariable=self.join_outname).grid(row=0, column=0, sticky="ew")
        ttk.Label(namerow, text="（留空则取第一段名字 + _拼接）",
                  foreground="gray").grid(row=0, column=1, padx=6)

        # 参数
        param = ttk.LabelFrame(frm, text="参数")
        param.grid(row=7, column=0, columnspan=2, sticky="ew", **pad)

        ttk.Label(param, text="帧率 FPS：").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.join_fps_entry = ttk.Entry(param, textvariable=self.join_fps, width=8, state="readonly")
        self.join_fps_entry.grid(row=0, column=1, padx=6)
        ttk.Checkbutton(param, text="跟随第一段", variable=self.join_follow).grid(row=0, column=2, sticky="w")
        ttk.Label(param, text="画质 CRF：").grid(row=0, column=3, sticky="w", padx=6)
        ttk.Entry(param, textvariable=self.join_crf, width=8).grid(row=0, column=4, padx=6)

        ttk.Label(param, text="成片分辨率：").grid(row=1, column=0, sticky="w", padx=6, pady=6)
        ttk.Combobox(param, textvariable=self.join_res, width=16, state="readonly",
                     values=["跟随第一段", "1920×1080", "3840×2160"]
                     ).grid(row=1, column=1, columnspan=2, sticky="w", padx=6)
        ttk.Checkbutton(param, text="参数一致时直接无损拼接（快）",
                        variable=self.join_fast).grid(row=1, column=3, columnspan=2, sticky="w", padx=6)

        ttk.Label(param, text="编码器：").grid(row=2, column=0, sticky="w", padx=6, pady=(0, 6))
        cb = ttk.Combobox(param, textvariable=self.enc, width=16, state="readonly",
                          values=ENC_MODES)
        cb.grid(row=2, column=1, columnspan=2, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._save_cfg())
        ttk.Label(param, text="每段都要转码，显卡编码收益最大。",
                  foreground="gray").grid(row=2, column=3, columnspan=2, sticky="w", padx=6)

        ttk.Label(param, text="帧率或分辨率不一致、含图片序列时，先统一转码再首尾相接；画面等比缩放居中补边，不拉伸变形。",
                  foreground="gray", wraplength=760).grid(
            row=3, column=0, columnspan=5, sticky="w", padx=6, pady=(0, 4))

        ttk.Checkbutton(param, text="保留中间片段文件（默认拼接完即删除）",
                        variable=self.join_keep_tmp).grid(row=4, column=0, columnspan=5, sticky="w", padx=6, pady=(0, 4))

        runrow = ttk.Frame(frm)
        runrow.grid(row=8, column=0, columnspan=2, sticky="ew", padx=6, pady=10)
        runrow.columnconfigure(0, weight=1)
        self.join_btn = ttk.Button(runrow, text="开 始 拼 接", command=self.join_start)
        self.join_btn.grid(row=0, column=0, sticky="ew")
        self.btn_queue_join = ttk.Button(runrow, text="加入队列", width=11,
                                         command=self.queue_add_join)
        self.btn_queue_join.grid(row=0, column=1, padx=(6, 0))

        # 行拖拽排序 + 选中变化时把该段的取用范围回填到输入框
        self.clip_tree.bind("<ButtonPress-1>", self._join_drag_start)
        self.clip_tree.bind("<B1-Motion>", self._join_drag_move)
        self.clip_tree.bind("<ButtonRelease-1>", self._join_drag_drop)
        self.clip_tree.bind("<<TreeviewSelect>>", lambda e: self._join_show_range())
        # 在列表上按 Ctrl+V 也能把资源管理器里复制的路径加进来
        self.clip_tree.bind("<Control-v>", lambda e: self.join_add_clipboard())

    def _build_bright_tab(self, frm):
        """视频提亮页：把偏暗的视频逐段提亮到能看清，保留原片分辨率 / 帧率 / 音频。"""
        pad = {"padx": 8, "pady": 5}
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(1, weight=1)

        ttk.Label(frm, text="待提亮视频（可多选批量处理；保持原分辨率与帧率，只调画面明暗）：").grid(
            row=0, column=0, columnspan=2, sticky="w", **pad)

        listf = ttk.Frame(frm)
        listf.grid(row=1, column=0, columnspan=2, sticky="nsew", **pad)
        listf.columnconfigure(0, weight=1)
        cols = ("no", "file", "spec", "dur")
        self.bright_tree = ttk.Treeview(listf, columns=cols, show="headings", height=9,
                                        selectmode="browse")
        heads = {"no": ("序", 40), "file": ("文件", 340),
                 "spec": ("规格", 220), "dur": ("时长", 80)}
        for c, (text, w) in heads.items():
            self.bright_tree.heading(c, text=text)
            self.bright_tree.column(c, width=w, anchor="w" if c in ("file", "spec") else "center",
                                    stretch=(c == "file"))
        self.bright_tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(listf, orient="vertical", command=self.bright_tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.bright_tree.configure(yscrollcommand=sb.set)
        self.bright_tree.bind("<Control-v>", lambda e: self.bright_add_clipboard())

        bar = ttk.Frame(frm)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)
        ttk.Button(bar, text="添加视频…", command=self.bright_add_videos).pack(side="left", padx=2)
        ttk.Button(bar, text="从剪贴板加入", command=self.bright_add_clipboard).pack(side="left", padx=2)
        ttk.Button(bar, text="移除", command=self.bright_remove).pack(side="left", padx=2)
        ttk.Button(bar, text="清空", command=self.bright_clear).pack(side="left", padx=2)
        ttk.Button(bar, text="预览抽帧", command=self.bright_preview).pack(side="left", padx=2)

        # 输出目录
        ttk.Label(frm, text="输出保存到：").grid(row=3, column=0, sticky="w", **pad)
        outrow = ttk.Frame(frm)
        outrow.grid(row=3, column=1, sticky="ew", padx=(0, 8), pady=5)
        outrow.columnconfigure(0, weight=1)
        self.pc_bright_out = PathCombo(
            outrow, self.bright_outdir, self._hist_list,
            lambda p: self._path_committed("bright_out", p))
        self.pc_bright_out.grid(row=0, column=0, sticky="ew")
        ttk.Button(outrow, text="选文件夹…", command=self.bright_pick_outdir).grid(row=0, column=1, padx=2)

        # 参数
        param = ttk.LabelFrame(frm, text="参数")
        param.grid(row=4, column=0, columnspan=2, sticky="ew", **pad)

        ttk.Label(param, text="提亮档位：").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        lv_cb = ttk.Combobox(param, textvariable=self.bright_level, width=14, state="readonly",
                             values=BRIGHT_LEVEL_NAMES)
        lv_cb.grid(row=0, column=1, sticky="w", padx=6)
        lv_cb.bind("<<ComboboxSelected>>",
                   lambda e: self._sync_level_btn_state(self.bright_level.get()))
        ttk.Checkbutton(param, text="提亮前先降噪（压住被放大的暗场噪点）",
                        variable=self.bright_denoise).grid(row=0, column=2, columnspan=2, sticky="w", padx=6)

        ttk.Label(param, text="画质 CRF：").grid(row=1, column=0, sticky="w", padx=6, pady=(0, 6))
        ttk.Entry(param, textvariable=self.bright_crf, width=8).grid(row=1, column=1, padx=6)
        ttk.Label(param, text="编码器：").grid(row=1, column=2, sticky="w", padx=6)
        cb = ttk.Combobox(param, textvariable=self.enc, width=16, state="readonly",
                          values=ENC_MODES)
        cb.grid(row=1, column=3, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._save_cfg())

        ttk.Label(param, text="档位从浅到深：轻度 = 稍暗的片子；标准 = 常见暗场景；强力 = 几乎看不清的极暗画面（高光可能偏亮）。",
                  foreground="gray", wraplength=760).grid(
            row=2, column=0, columnspan=4, sticky="w", padx=6, pady=(0, 4))

        # 预览对照区：左原片帧 / 右提亮帧，满意档位再批量转
        prevf = ttk.LabelFrame(frm, text="预览（选中片段的中间帧：左原片 / 右提亮；点下方档位按钮直接换档对照）")
        prevf.grid(row=5, column=0, columnspan=2, sticky="ew", **pad)
        levelbar = ttk.Frame(prevf)
        levelbar.pack(fill="x", padx=6, pady=(6, 0))
        ttk.Label(levelbar, text="档位快切：").pack(side="left", padx=(0, 2))
        self._bright_level_btns = {}
        for name in BRIGHT_LEVEL_NAMES:
            b = ttk.Button(levelbar, text=name, width=10,
                           command=lambda n=name: self._bright_preview_level(n))
            b.pack(side="left", padx=2)
            self._bright_level_btns[name] = b
        self.bright_preview_label = ttk.Label(prevf, text="（选中一段后点「预览抽帧」出对照帧）",
                                              foreground="gray", anchor="center")
        self.bright_preview_label.pack(padx=6, pady=6)

        runrow = ttk.Frame(frm)
        runrow.grid(row=6, column=0, columnspan=2, sticky="ew", padx=6, pady=10)
        runrow.columnconfigure(0, weight=1)
        self.bright_btn = ttk.Button(runrow, text="开 始 提 亮", command=self.bright_start)
        self.bright_btn.grid(row=0, column=0, sticky="ew")
        self.btn_queue_bright = ttk.Button(runrow, text="加入队列", width=11,
                                           command=self.queue_add_bright)
        self.btn_queue_bright.grid(row=0, column=1, padx=(6, 0))

    def _build_settings_tab(self, frm):
        """设置页：启动自动检查更新、路径历史条数、配置文件位置。"""
        pad = {"padx": 8, "pady": 5}
        frm.columnconfigure(0, weight=1)

        upd = ttk.LabelFrame(frm, text="更新")
        upd.grid(row=0, column=0, sticky="ew", **pad)
        ttk.Checkbutton(upd, text="启动时自动检查更新（只在发现新版本时提示）",
                        variable=self.auto_check,
                        command=self._on_auto_check_toggle).grid(
            row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        ttk.Label(upd, text="关掉后只在点右上角「检查更新」时联网；无新版或网络不通一律只写日志，不弹窗。"
                            "自动替换仅在打包后的 exe 生效，源码运行只能提示去 Release 手动下载。",
                  foreground="gray", wraplength=740).grid(
            row=1, column=0, sticky="w", padx=8, pady=(0, 6))
        vrow = ttk.Frame(upd)
        vrow.grid(row=2, column=0, sticky="w", padx=8, pady=(0, 8))
        ttk.Label(vrow, text=f"当前版本：v{APP_VERSION}").pack(side="left", padx=(0, 12))
        ttk.Button(vrow, text="查看更新日志", command=self._show_changelog).pack(side="left")

        hist = ttk.LabelFrame(frm, text="路径历史（各路径框下拉里的记录）")
        hist.grid(row=1, column=0, sticky="ew", **pad)
        hrow = ttk.Frame(hist)
        hrow.pack(fill="x", padx=8, pady=8)
        ttk.Label(hrow, text="保留条数：").pack(side="left")
        hcb = ttk.Combobox(hrow, textvariable=self.hist_limit, width=6, state="readonly",
                           values=list(HISTORY_LIMIT_CHOICES))
        hcb.pack(side="left", padx=(2, 12))
        hcb.bind("<<ComboboxSelected>>", lambda e: self._on_hist_limit_change())
        ttk.Button(hrow, text="清空历史", command=self._hist_clear).pack(side="left", padx=2)
        self._hist_info = ttk.Label(hrow, text="", foreground="#444")
        self._hist_info.pack(side="left", padx=10)
        ttk.Label(hist, text="记录来源：选目录 / 下拉里确认的路径 / 出片实际用过的输出目录；"
                             "失效路径留着并标灰（可能只是盘没插），点一下就能改成新路径。",
                  foreground="gray", wraplength=740).pack(anchor="w", padx=8, pady=(0, 8))

        pre = ttk.LabelFrame(frm, text="配方预设（编码器 / CRF / 分辨率 / 提亮档位一键切换）")
        pre.grid(row=2, column=0, sticky="ew", **pad)
        prow = ttk.Frame(pre)
        prow.pack(fill="x", padx=8, pady=(8, 4))
        ttk.Label(prow, text="名称：").pack(side="left")
        ttk.Entry(prow, textvariable=self.preset_name, width=20).pack(side="left", padx=(2, 6))
        ttk.Button(prow, text="保存当前配方", command=self.preset_save).pack(side="left", padx=2)
        pbody = ttk.Frame(pre)
        pbody.pack(fill="x", padx=8, pady=(0, 4))
        self.preset_list = tk.Listbox(pbody, height=4, exportselection=False)
        self.preset_list.pack(side="left", fill="x", expand=True)
        pbtns = ttk.Frame(pbody)
        pbtns.pack(side="left", padx=(8, 0), fill="y")
        ttk.Button(pbtns, text="应用", command=self.preset_apply_sel).pack(fill="x", pady=1)
        ttk.Button(pbtns, text="删除", command=self.preset_delete).pack(fill="x", pady=1)
        ttk.Label(pre, text="配方只记参数（编码器、CRF、分辨率、提亮档位等），不记路径与素材；同名保存会覆盖。",
                  foreground="gray", wraplength=740).pack(anchor="w", padx=8, pady=(0, 8))

        cf = ttk.LabelFrame(frm, text="配置")
        cf.grid(row=3, column=0, sticky="ew", **pad)
        ttk.Label(cf, text=f"配置文件：{cfg_path()}", foreground="#444",
                  wraplength=720).pack(anchor="w", padx=8, pady=(8, 4))
        ttk.Button(cf, text="打开所在文件夹", command=self._open_cfg_folder).pack(
            anchor="w", padx=8, pady=(0, 8))
        ttk.Label(frm, text="编码器、各页目录、提亮档位等仍随各自控件自动记住，不需要在这里再设一遍。",
                  foreground="gray", wraplength=740).grid(row=4, column=0, sticky="w", padx=12, pady=(0, 8))

    # ---------- 配方预设 ----------
    def _preset_snapshot(self):
        """把当前各页参数拍成一份快照（只记参数，路径与素材不进配方）。"""
        snap = {}
        for key, _label in PRESET_FIELDS:
            var = getattr(self, key, None)
            if var is None:
                continue
            try:
                val = var.get()
            except Exception:
                continue
            snap[key] = bool(val) if isinstance(var, tk.BooleanVar) else str(val)
        return snap

    def _preset_refresh(self, select=None):
        if not hasattr(self, "preset_list"):
            return
        lb = self.preset_list
        lb.delete(0, "end")
        names = sorted(self.presets)
        for n in names:
            lb.insert("end", n)
        if select and select in names:
            lb.selection_set(names.index(select))
            lb.see(names.index(select))

    def preset_save(self):
        name = self.preset_name.get().strip()
        if not name:
            messagebox.showwarning("提示", "先给这份配方起个名字（比如「白模交付 1080P」）")
            return
        existed = name in self.presets
        self.presets[name] = self._preset_snapshot()
        self._save_cfg()
        self._preset_refresh(select=name)
        self.log_msg(f"[配方] 已{'覆盖' if existed else '保存'}「{name}」："
                     f"编码器 {self.enc.get()}，对比页 CRF {self.crf.get()}，"
                     f"分辨率 {self.res.get()}，提亮档位 {self.bright_level.get()}")

    def preset_apply_sel(self):
        sel = self.preset_list.curselection()
        if not sel:
            messagebox.showwarning("提示", "先在列表里选中一个配方")
            return
        name = self.preset_list.get(sel[0])
        snap = self.presets.get(name)
        if not snap:
            return
        applied = []
        for key, label in PRESET_FIELDS:
            var = getattr(self, key, None)
            if var is None or key not in snap:
                continue
            try:
                if isinstance(var, tk.BooleanVar):
                    var.set(bool(snap[key]))
                else:
                    var.set(str(snap[key]))
                applied.append(label)
            except Exception:
                pass
        self._sync_level_btn_state(self.bright_level.get())
        self._save_cfg()
        self.log_msg(f"[配方] 已应用「{name}」：" + "、".join(applied))

    def preset_delete(self):
        sel = self.preset_list.curselection()
        if not sel:
            messagebox.showwarning("提示", "先在列表里选中要删除的配方")
            return
        name = self.preset_list.get(sel[0])
        if not messagebox.askyesno("删除配方", f"删除配方「{name}」？"):
            return
        self.presets.pop(name, None)
        self._save_cfg()
        self._preset_refresh()
        self.log_msg(f"[配方] 已删除「{name}」")

    def _show_changelog(self):
        """设置页：离线看各版本改了什么（内容来自源码顶部 CHANGELOG，不联网）。"""
        ask_notes(self, "更新日志", f"更新日志（当前 v{APP_VERSION}）",
                  changelog_text(), [("关闭", "ok")], width=640, height=440)

    # ---------- 任务队列 ----------
    def _build_queue_tab(self, frm):
        """任务队列页：把三个页排好的参数攒成一条条任务，按顺序跑完再回来收片。"""
        pad = {"padx": 8, "pady": 5}
        frm.columnconfigure(0, weight=1)
        frm.rowconfigure(1, weight=1)

        ttk.Label(frm, text="队列（从上到下依次执行；在各自页点「加入队列」把当前参数存成一条任务）：").grid(
            row=0, column=0, sticky="w", **pad)

        listf = ttk.Frame(frm)
        listf.grid(row=1, column=0, sticky="nsew", **pad)
        listf.columnconfigure(0, weight=1)
        cols = ("no", "kind", "label", "out", "status")
        self.job_tree = ttk.Treeview(listf, columns=cols, show="headings", height=8,
                                     selectmode="browse")
        heads = {"no": ("序", 40), "kind": ("类型", 72), "label": ("任务", 190),
                 "out": ("输出", 320), "status": ("状态", 78)}
        for c, (text, w) in heads.items():
            self.job_tree.heading(c, text=text)
            self.job_tree.column(c, width=w,
                                 anchor="w" if c in ("label", "out") else "center",
                                 stretch=(c == "out"))
        self.job_tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(listf, orient="vertical", command=self.job_tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.job_tree.configure(yscrollcommand=sb.set)
        self.job_tree.bind("<Double-1>", lambda e: self.queue_remove())

        bar = ttk.Frame(frm)
        bar.grid(row=2, column=0, sticky="ew", **pad)
        self.queue_btn = ttk.Button(bar, text="开 始 队 列", command=self.queue_start)
        self.queue_btn.pack(side="left", padx=2)
        ttk.Button(bar, text="跑完这条就停",
                   command=self.queue_request_stop).pack(side="left", padx=2)
        ttk.Button(bar, text="上移", command=lambda: self.queue_move(-1)).pack(side="left", padx=2)
        ttk.Button(bar, text="下移", command=lambda: self.queue_move(1)).pack(side="left", padx=2)
        ttk.Button(bar, text="移除", command=self.queue_remove).pack(side="left", padx=2)
        ttk.Button(bar, text="清空", command=self.queue_clear).pack(side="left", padx=2)

        ttk.Label(frm, text="队列里的任务是「加入那一刻的参数快照」，之后再改界面上的数字不会影响已排好的任务；"
                            "跑队列时每条收尾只写日志、不逐个弹窗。双击一行也能移除。",
                  foreground="gray", wraplength=760).grid(row=3, column=0, sticky="w",
                                                          padx=12, pady=(0, 8))

    def _queue_refresh(self):
        tv = self.job_tree
        for it in tv.get_children():
            tv.delete(it)
        for i, j in enumerate(self.jobs, 1):
            tv.insert("", "end", iid=str(j["id"]),
                      values=(i, JOB_KIND_LABEL.get(j["kind"], j["kind"]),
                              j["label"], j["out"], j.get("status", "待跑")))

    def _enqueue(self, job):
        """把一条已校验好的任务追加到队列末尾。job 为 None 表示校验没过、已弹过提示。"""
        if not job:
            return
        self._job_seq += 1
        job["id"] = self._job_seq
        job["status"] = "待跑"
        self.jobs.append(job)
        self._queue_refresh()
        self.log_msg(f"[队列] 已加入第 {len(self.jobs)} 条：{job['label']} → {job['out']}")
        self.log_msg("[队列] 到「任务队列」页点「开始队列」才会跑")

    def queue_add_cmp(self):
        self._enqueue(self._prepare_cmp_job())

    def queue_add_join(self):
        self._enqueue(self._prepare_join_job())

    def queue_add_bright(self):
        self._enqueue(self._prepare_bright_job())

    def _queue_sel_index(self):
        sel = self.job_tree.selection()
        if not sel:
            return -1
        for i, j in enumerate(self.jobs):
            if str(j["id"]) == sel[0]:
                return i
        return -1

    def queue_move(self, delta):
        i = self._queue_sel_index()
        j = i + delta
        if i < 0 or j < 0 or j >= len(self.jobs):
            return
        self.jobs[i], self.jobs[j] = self.jobs[j], self.jobs[i]
        self._queue_refresh()
        self.job_tree.selection_set(str(self.jobs[j]["id"]))

    def queue_remove(self):
        i = self._queue_sel_index()
        if i < 0:
            return
        job = self.jobs.pop(i)
        self._queue_refresh()
        self.log_msg(f"[队列] 已移除：{job['label']}")

    def queue_clear(self):
        if not self.jobs:
            return
        if self.queue_running:
            messagebox.showwarning("提示", "队列正在跑，先等它跑完或点「跑完这条就停」")
            return
        if not messagebox.askyesno("清空", "确定清空队列吗？（只清任务，不删已出的片子）"):
            return
        self.jobs.clear()
        self._queue_refresh()
        self.log_msg("[队列] 已清空")

    def queue_request_stop(self):
        if not self.queue_running:
            self.log_msg("[队列] 当前没有在跑队列")
            return
        self.queue_stop = True
        self.log_msg("[队列] 收到停止请求：当前这条跑完就停，剩下的保持「待跑」")

    def queue_start(self):
        if self.queue_running:
            return
        if not self.jobs:
            messagebox.showwarning("提示", "队列是空的：先去各页点「加入队列」")
            return
        pending = [j for j in self.jobs if j.get("status") in ("待跑", "出错")]
        if not pending:
            messagebox.showinfo("提示", "队列里没有待跑的任务（都跑完了，可先清空再重排）")
            return
        for j in pending:
            j["status"] = "待跑"
        self._queue_refresh()
        self.queue_running = True
        self.queue_stop = False
        self.queue_btn.configure(state="disabled")
        self.log_msg("[队列] 开始跑：" + str(len(pending)) + " 条待跑")
        threading.Thread(target=self._queue_worker, args=(list(self.jobs),),
                         daemon=True).start()

    def _queue_worker(self, jobs):
        """队列工作线程：逐条调对应页的 run 函数，靠"产物是否存在"判断这条到底成没成。"""
        todo = [j for j in jobs if j.get("status") == "待跑"]
        total = len(todo)
        done = 0
        self.queue_active = True          # 期间收尾只写日志，不弹窗
        try:
            for job in jobs:
                if job.get("status") != "待跑":
                    continue
                if self.queue_stop:
                    self.log_msg("[队列] 已按要求停下，后面没跑的保持「待跑」")
                    break
                done += 1
                self.log_msg("=" * 40)
                self.log_msg(f"[队列] ({done}/{total}) {job['label']}")
                self._set_job_status(job, "跑中")
                try:
                    self._run_job(job)
                    missing = [p for p in (job.get("outs") or [job["out"]])
                               if not os.path.exists(p)]
                    if missing:
                        raise RuntimeError("没有产出：" +
                                           "、".join(os.path.basename(m) for m in missing))
                    self._set_job_status(job, "完成")
                except Exception as e:
                    self.log_msg(f"[队列] 出错：{e}")
                    self._set_job_status(job, "出错")
        finally:
            self.queue_active = False
            self.queue_running = False
            self._ui_call(self._queue_finish)

    def _run_job(self, job):
        args = job["args"]
        kind = job["kind"]
        if kind == "cmp":
            self._run(*args)
        elif kind == "join":
            self._join_run(*args)
        elif kind == "bright":
            self._bright_run(*args)
        else:
            raise RuntimeError("未知任务类型：" + str(kind))

    def _set_job_status(self, job, status):
        def do():
            job["status"] = status
            iid = str(job["id"])
            if self.job_tree.exists(iid):
                vals = list(self.job_tree.item(iid, "values"))
                vals[4] = status
                self.job_tree.item(iid, values=vals)
        self._ui_call(do)

    def _queue_finish(self):
        self.queue_btn.configure(state="normal")
        ok = len([j for j in self.jobs if j.get("status") == "完成"])
        bad = len([j for j in self.jobs if j.get("status") == "出错"])
        left = len([j for j in self.jobs if j.get("status") == "待跑"])
        self.log_msg(f"[队列] 收工：完成 {ok} 条，出错 {bad} 条，待跑 {left} 条")
        if bad:
            messagebox.showwarning("队列结束",
                                   f"完成 {ok} 条，出错 {bad} 条，待跑 {left} 条。\n"
                                   f"出错的条目在队列页能看到，日志里有原因。")
        else:
            messagebox.showinfo("队列结束", f"完成 {ok} 条，待跑 {left} 条。")

    def _notify(self, title, msg):
        """出片收尾提示：单跑弹窗；队列里只写日志，免得一个任务一弹把人堵在屏幕前。"""
        if self.queue_active:
            self.log_msg(f"[队列] {title}：" + msg.replace("\n", " / "))
            return
        self._ui_call(lambda: messagebox.showinfo(title, msg))

    def _notify_err(self, title, msg):
        if self.queue_active:
            self.log_msg(f"[队列] {title}：{msg}")
            return
        self._ui_call(lambda: messagebox.showerror(title, msg))

    def _locate_ffmpeg(self):
        ff = find_ffmpeg()
        self.ffmpeg.set(ff)
        # ffprobe 与 ffmpeg 同目录
        if ff:
            fp = os.path.join(os.path.dirname(ff), "ffprobe.exe")
            self.ffprobe.set(fp if os.path.exists(fp) else "")

    def _enc_resolve(self, ff):
        """按下拉选择决定这次用哪个编码器，返回 'x264' / 'nvenc'。

        选「自动」时探测不到或探测失败就静默回退 CPU，不让编码器问题挡住出片。
        """
        mode = self.enc.get()
        if mode.startswith("CPU"):
            self.log_msg(f"[编码] {ENC_LABEL['x264']}（按设定）")
            return "x264"
        key = os.path.abspath(ff) if ff else ""
        if key not in self._nvenc_cache:
            self._nvenc_cache[key] = detect_nvenc(ff)
        ok, why = self._nvenc_cache[key]
        if ok:
            self.log_msg(f"[编码] {ENC_LABEL['nvenc']}（QP = CRF-1，与 CPU 同档画质）")
            return "nvenc"
        if mode.startswith("显卡"):
            self.log_msg(f"[编码] 显卡编码不可用（{why}）→ 已改用 {ENC_LABEL['x264']}")
        else:
            self.log_msg(f"[编码] 没探测到可用的显卡编码（{why}）→ 自动用 {ENC_LABEL['x264']}")
        return "x264"

    def _schedule_src_probe(self):
        """原片路径变化后延迟一下再探测，避免手打字时每敲一下都起 ffprobe。"""
        if self._probe_job:
            try:
                self.after_cancel(self._probe_job)
            except Exception:
                pass
        self._probe_job = self.after(350, self._probe_src)

    def _probe_src(self):
        self._probe_job = None
        src = self.src.get().strip()
        if not src or not os.path.exists(src):
            return
        info = ffprobe_json(self.ffprobe.get(), src)
        if not info:
            return
        self._src_info = info
        frac = fps_from_probe(info)
        if not frac:
            self.log_msg("[原片] 读不到帧率，请取消『跟随原片』后手动填写")
            return
        if self.follow_fps.get():
            self.fps.set(frac_str(frac))
            self.log_msg(f"[原片] {os.path.basename(src)}  {info.get('width')}x{info.get('height')}  "
                         f"{frac_str(frac)}fps（{frac}）→ 帧率已跟随原片")

    def _apply_follow_state(self):
        if self.follow_fps.get():
            self.fps_entry.configure(state="readonly")
            self._probe_src()
        else:
            self.fps_entry.configure(state="normal")

    def _apply_join_follow(self):
        """拼接页：勾『跟随第一段』时帧率框只读，并立即按第一段刷新。"""
        if self.join_follow.get():
            self.join_fps_entry.configure(state="readonly")
            first = self.clips[0] if self.clips else None
            if first and first["kind"] == "video":
                frac = ffmpeg_frac(fps_from_probe(first.get("info")))
                if frac:
                    self.join_fps.set(frac_str(frac))
        else:
            self.join_fps_entry.configure(state="normal")
        self._join_refresh()

    def _refresh_mode(self):
        """下轨选了视频时，禁用『图片合成成片』选项。"""
        video_mode = bool(self.bot_video.get().strip())
        if video_mode:
            self.make_solo.set(False)
            self.chk_solo.configure(state="disabled")
        else:
            self.chk_solo.configure(state="normal")

    # ---------- 选择 ----------
    def pick_src(self):
        p = filedialog.askopenfilename(title="选择原片视频",
                                       filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov *.flv *.wmv *.ts")],
                                       **self._dlg_kw("src"))
        if p:
            self.src.set(p)
            if not self.outname.get():
                self.outname.set(os.path.splitext(os.path.basename(p))[0])
            self._remember_dir("src", p)

    def pick_bot_video(self):
        p = filedialog.askopenfilename(title="选择素材视频",
                                       filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov *.flv *.wmv *.ts")],
                                       **self._dlg_kw("bot"))
        if p:
            self.bot_src.set(p)
            if not self.outname.get():
                self.outname.set(os.path.splitext(os.path.basename(p))[0])
            self._remember_dir("bot", p)

    def pick_imgdir(self):
        p = filedialog.askdirectory(title="图片文件夹", **self._dlg_kw("bot"))
        if p:
            self.bot_src.set(p)
            if not self.outname.get():
                self.outname.set(os.path.basename(p))
            self._remember_dir("bot", p)

    def _sync_bot_source(self):
        """下轨输入栏手改 / 选择后，按扩展名判定是视频文件还是图片目录。"""
        p = self.bot_src.get().strip()
        if not p:
            self.bot_video.set("")
            self.imgdir.set("")
            self._refresh_mode()
            return
        if os.path.splitext(p)[1].lower() in VIDEO_EXTS:
            self.bot_video.set(p)
            self.imgdir.set("")
        else:
            self.imgdir.set(p)
            self.bot_video.set("")
        self._refresh_mode()

    def _sync_outfile_name(self, *a):
        """输出文件名手改后，覆盖目标视频只改文件名，保留目录与扩展名。"""
        if self._syncing:
            return
        p = self.out_file.get().strip()
        name = self.outname.get().strip()
        if not p or not name:
            return
        d = os.path.dirname(p)
        ext = os.path.splitext(p)[1]
        new = os.path.join(d, name + ext)
        self._syncing = True
        self.out_file.set(new)
        self.outdir.set(new)
        self._syncing = False

    def pick_outdir(self):
        p = filedialog.askdirectory(title="选择输出保存文件夹", **self._dlg_kw("out"))
        if p:
            self.outdir.set(p)
            self.out_file.set("")
            self._remember_dir("out", p)

    def pick_outfile(self):
        p = filedialog.askopenfilename(title="选择要覆盖的视频文件",
                                       filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov *.flv *.wmv *.ts")],
                                       **self._dlg_kw("out"))
        if p:
            self.out_file.set(p)
            self.outdir.set(p)
            self.outname.set(os.path.splitext(os.path.basename(p))[0])
            self._remember_dir("out", p)

    # ---------- 日志 ----------
    def log_msg(self, msg):
        self._queue.put(msg)

    # ---------- 检查更新 / 自动更新 ----------
    def _on_check_update(self, silent=False):
        """主线程入口：起后台线程查最新 Release，避免网络阻塞界面。

        silent=True 是启动自动检查用的：无新版、报错都只写日志，别弹窗打扰；
        真发现新版本仍然照常弹窗问要不要更新。
        """
        if self._checking or self._updating:
            return
        self._checking = True
        self._silent_check = bool(silent)
        if silent:
            self.log_msg(f"[更新] 启动自动检查更新（当前 v{APP_VERSION}）…")
        else:
            self.btn_check.configure(state="disabled", text="检查中…")
        threading.Thread(target=self._check_update_thread, args=(bool(silent),),
                         daemon=True).start()

    def _auto_check_update(self):
        """启动后延迟触发的那次检查：开关在这期间被关掉就跳过。"""
        self._auto_job = None
        if not self.auto_check.get():
            return
        self._on_check_update(silent=True)

    def _on_auto_check_toggle(self):
        """设置页勾选框变化：存配置；刚打开的话马上补查一次。"""
        on = bool(self.auto_check.get())
        self._save_cfg()
        if self._auto_job:
            try:
                self.after_cancel(self._auto_job)
            except (tk.TclError, ValueError):
                pass
            self._auto_job = None
        if on:
            self.log_msg("[更新] 已开启启动自动检查更新")
            if not self._checking and not self._updating:
                self._auto_job = self.after(800, self._auto_check_update)
        else:
            self.log_msg("[更新] 已关闭启动自动检查更新（可随时点「检查更新」手动查）")

    def _check_update_thread(self, silent=False):
        """子线程查最新 Release；网络 / 解析异常一律降级，不抛错不卡界面。

        代理 opener 被限流(403)时由 `_fetch_release_info` 自动回退直连；
        仍失败再区分限流与连接错误提示。
        """
        try:
            data = _fetch_release_info()
            latest = (data.get("tag_name") or "").strip()
            assets = data.get("assets") or []
            exe_asset = next(
                (a for a in assets if str(a.get("name", "")).lower().endswith(".exe")), None)
            asset_url = (exe_asset or {}).get("browser_download_url") or ""
            asset_size = int((exe_asset or {}).get("size") or 0)
            latest_url = data.get("html_url") or RELEASES_URL
            body = (data.get("body") or "").strip()   # Release 说明 = 这个版本的更新内容
            if not latest:
                self._ui_call(lambda: self._after_check("info",
                    "未读取到版本信息，可到 Release 页面查看：\n" + RELEASES_URL, silent))
            elif parse_version(latest) <= parse_version(APP_VERSION):
                self._ui_call(lambda: self._after_check(
                    "info", f"当前 v{APP_VERSION} 已是最新版本。", silent))
            elif not asset_url:
                self._ui_call(lambda: self._after_check("info",
                    f"有新版本 {latest}，但未找到可下载的 exe 资产。\n手动下载：\n" + latest_url, silent))
            else:
                self._ui_call(lambda: self._prompt_update(latest, asset_url, asset_size, body))
        except urllib.error.HTTPError as e:
            if e.code == 403:
                self._ui_call(lambda: self._after_check("warning",
                    "GitHub 接口限流（匿名访问次数用完），请稍等几分钟再试，或手动打开：\n" + RELEASES_URL, silent))
            else:
                self._ui_call(lambda: self._after_check("warning",
                    f"检查更新失败（HTTP {e.code}），可手动打开：\n" + RELEASES_URL, silent))
        except Exception:
            self._ui_call(lambda: self._after_check("warning",
                "检查更新失败：网络不通或暂时无法访问 GitHub。\n可手动打开：\n" + RELEASES_URL, silent))

    def _after_check(self, kind, msg, silent=False):
        """主线程收尾：恢复按钮，再按结果弹提示。

        silent（启动自动检查）时一律只写日志：每次开程序都弹"已是最新"是很烦的事。
        """
        self._checking = False
        if self.btn_check.winfo_exists():
            self.btn_check.configure(state="normal", text="检查更新")
        if silent:
            self.log_msg("[更新] " + msg.replace("\n", " "))
            return
        if kind == "info":
            messagebox.showinfo("检查更新", msg)
        else:
            messagebox.showwarning("检查更新", msg)

    def _prompt_update(self, latest, asset_url, asset_size, body=""):
        """主线程：有新版，弹窗里连同更新内容一起问是否下载。

        更新内容优先用 Release 说明（发版时写的那份），没写就退回本程序 CHANGELOG 里
        同版本的条目，两者都没有才提示去 Release 页面看——不让弹窗空着让人猜。
        启动自动检查发现新版时也走这里：该打断的只有"真有新版"这一种情况。
        """
        self._checking = False
        if self.btn_check.winfo_exists():
            self.btn_check.configure(state="normal", text="检查更新")
        self.log_msg(f"[更新] 发现新版本 {latest}（当前 v{APP_VERSION}）")

        notes = _md_to_plain(body)
        if not notes:
            items = changelog_items(latest)
            if items:
                notes = "更新内容：\n" + "\n".join("  · " + it for it in items)
            else:
                notes = "这个版本没有填写更新说明，可点「打开 Release 页面」查看，或手动下载。"
        head = f"发现新版本 {latest}（当前 v{APP_VERSION}）\n更新完成后程序会退出并重启到新版本。"
        r = ask_notes(self, "发现新版本", head, notes,
                      [("立即下载并更新", "ok"),
                       ("稍后", "later"),
                       ("打开 Release 页面", "page")])
        if r == "page":
            try:
                webbrowser.open(RELEASES_URL)
            except Exception:
                pass
            r = "later"
        if r == "ok":
            self._start_download_update(latest, asset_url, asset_size)
        elif r == "later":
            messagebox.showinfo("暂不更新", f"最新版本 {latest}\n手动下载：\n" + RELEASES_URL)
        else:
            self.log_msg("[更新] 已关掉更新提示，本次不更新")

    def _start_download_update(self, latest, asset_url, asset_size):
        self._updating = True
        self.btn_check.configure(state="disabled", text="下载中 0%")
        staging = os.path.join(
            tempfile.gettempdir(), f"video-tool-update-{latest.strip('vV')}.tmp")
        threading.Thread(
            target=self._download_update_thread,
            args=(latest, asset_url, asset_size, staging), daemon=True).start()

    def _download_update_thread(self, latest, asset_url, asset_size, staging):
        """子线程流式下载新 exe；先写 .tmp，校验大小通过再改名 .exe，半成品不动旧程序。

        下载源按 原始 GitHub → 国内镜像 依次兜底；每个源内部重试 2 次，偶发 TLS 中断 /
        断流就换下一个源；全部源都失败才走失败提示，当前程序保持不动。
        """
        final = staging[:-4] + ".exe"
        candidates = _download_candidates(asset_url)
        ok = False
        last_err = None
        for src in candidates:
            for attempt in range(1, 3):
                try:
                    req = urllib.request.Request(
                        src, headers={"User-Agent": f"{REPO_NAME}/{APP_VERSION}"})
                    with _UPDATE_OPENER.open(req, timeout=30) as resp, open(staging, "wb") as f:
                        total = int(resp.headers.get("Content-Length") or asset_size or 0)
                        done = 0
                        while True:
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            f.write(chunk)
                            done += len(chunk)
                            pct = f"{done * 100 // total}%" if total else "..."
                            self._ui_call(lambda p=pct: self.btn_check.configure(text=f"下载中 {p}"))
                    if asset_size and os.path.getsize(staging) != asset_size:
                        raise RuntimeError("下载文件大小与发布资产不符")
                    ok = True
                    break
                except Exception as e:
                    last_err = e
                    if os.path.exists(staging):
                        try:
                            os.remove(staging)
                        except OSError:
                            pass
                    if attempt < 2:
                        time.sleep(3)
            if ok:
                break
            time.sleep(2)
        if not ok:
            self._ui_call(lambda: self._on_update_fail(str(last_err)))
            return
        if os.path.exists(final):
            os.remove(final)
        os.rename(staging, final)
        self._ui_call(lambda: self._confirm_apply_update(latest, final))

    def _confirm_apply_update(self, latest, final):
        """主线程：下载完成，确认是否现在重启替换；取消则保留暂存件。"""
        if messagebox.askyesno("下载完成",
                f"新版本 {latest} 已下载。\n是否现在重启并替换为新版本？"):
            self._apply_update(final)
        else:
            self._updating = False
            self.btn_check.configure(state="normal", text="检查更新")
            messagebox.showinfo("稍后更新", f"新版本已暂存：\n{final}\n可手动到 Release 下载：\n" + RELEASES_URL)

    def _apply_update(self, final):
        """主线程：写临时批处理，等本进程退出后覆盖旧 exe 并启动新版本。"""
        if not getattr(sys, "_MEIPASS", ""):
            # 源码运行时 sys.executable 是 Python 解释器，不能拿来当更新目标。
            self._updating = False
            self.btn_check.configure(state="normal", text="检查更新")
            messagebox.showwarning("无法自动更新",
                "自动更新仅在打包后的 exe 中可用；当前为源码运行，请手动下载 Release：\n" + RELEASES_URL)
            return
        exe = sys.executable
        pid = os.getpid()
        bat = os.path.join(tempfile.gettempdir(), "video-tool-update.bat")
        lines = [
            "@echo off",
            f":wait",
            f'tasklist /FI "PID={pid}" | find /I "{pid}" >nul 2>&1',
            "if not errorlevel 1 ( timeout /t 1 /nobreak >nul & goto wait )",
            f'copy /Y "{final}" "{exe}"',
            f'start "" "{exe}"',
            'del "%~f0"',
        ]
        try:
            with open(bat, "w", encoding="gbk") as f:
                f.write("\r\n".join(lines))
            flags = _NO_WIN | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(["cmd", "/c", bat], creationflags=flags)
            self.destroy()
        except Exception as e:
            self._updating = False
            self.btn_check.configure(state="normal", text="检查更新")
            messagebox.showerror("更新失败", f"启动替换程序失败：{e}\n可手动下载：\n" + RELEASES_URL)

    def _on_update_fail(self, msg):
        self._updating = False
        self.btn_check.configure(state="normal", text="检查更新")
        messagebox.showwarning("更新失败",
            f"下载更新失败：{msg}\n未改动当前程序，可手动下载：\n" + RELEASES_URL)

    def _ui_call(self, fn):
        """把回调丢回主线程执行：子线程里碰 Tk 会报 main thread is not in main loop。"""
        self._queue.put(("call", fn))

    def _drain_queue(self):
        try:
            while True:
                msg = self._queue.get_nowait()
                if isinstance(msg, tuple) and msg and msg[0] == "call":
                    try:
                        msg[1]()
                    except Exception:
                        pass
                    continue
                self.log.configure(state="normal")
                self.log.insert("end", msg + "\n")
                self.log.see("end")
                self.log.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(100, self._drain_queue)

    # ---------- 校验与执行 ----------
    def start(self):
        if self.running:
            return
        job = self._prepare_cmp_job()
        if not job:
            return
        self.running = True
        self.btn.configure(state="disabled")
        self._save_cfg()
        threading.Thread(target=self._run, args=job["args"], daemon=True).start()

    def _prepare_cmp_job(self):
        """校验并打包一条「上下对比 / 叠片」任务：参数不合法就弹提示、返回 None。

        「开始生成」和「加入队列」共用这一份校验与路径推导，别在两个入口各判一套，
        否则改一处漏一处，最后只有排队那条路会出错。
        """
        # 校验
        imgdir = self.imgdir.get().strip()
        bot_video = self.bot_video.get().strip()
        src = self.src.get().strip()
        outdir = self.outdir.get().strip()
        video_mode = bool(bot_video)

        if not self.make_solo.get() and not self.make_cmp.get() and not self.make_blend.get():
            messagebox.showwarning("提示", "请至少勾选一个输出：成片、对比片或叠片")
            return

        # 下轨来源校验：视频优先，否则图片文件夹
        seq = None
        if video_mode:
            if not os.path.exists(bot_video):
                messagebox.showerror("素材视频不存在", bot_video)
                return
        else:
            seq = scan_image_sequence(imgdir)
            if seq["error"]:
                messagebox.showerror("图片识别失败", seq["error"])
                return
            self.log_msg(f"[图片] 识别到 {seq['count']} 帧，编号 {seq['digits']} 位，"
                         f"起始 {seq['start']}，格式 {os.path.basename(seq['pattern'])}")
            if seq.get("skipped"):
                self.log_msg(f"[图片] 已忽略 {seq['skipped']} 个命名不一致的文件")

        if (self.make_cmp.get() or self.make_blend.get()) and not src:
            messagebox.showerror("缺少原片", "生成对比片或叠片需要选择原片视频")
            return
        if src and not os.path.exists(src):
            messagebox.showerror("原片不存在", src)
            return
        out_file = self.out_file.get().strip()
        if not outdir and not out_file:
            messagebox.showerror("缺少输出位置", "请选择输出文件夹，或选择要覆盖的视频文件")
            return
        if out_file:
            if not os.path.exists(out_file):
                messagebox.showerror("覆盖文件不存在", out_file)
                return
            if not messagebox.askyesno("覆盖确认", f"将覆盖已有视频：\n{out_file}\n是否继续？"):
                return
            base_dir = os.path.dirname(out_file)
        else:
            os.makedirs(outdir, exist_ok=True)
            base_dir = outdir
            self._hist_add(outdir)      # 真出片用过的目录才进历史
        if not self.ffmpeg.get() or not os.path.exists(self.ffmpeg.get()):
            messagebox.showerror("缺少 ffmpeg", "请先指定 ffmpeg.exe 路径")
            return

        try:
            crf = int(self.crf.get())
            cmp_w = int(self.cmp_width.get())
        except ValueError:
            messagebox.showerror("参数错误", "CRF / 对比片宽度必须是数字")
            return

        # 探测原片（帧率以它为准）
        src_info = {}
        if src:
            src_info = ffprobe_json(self.ffprobe.get(), src)
            self.log_msg(f"[原片] {src}  {src_info.get('width')}x{src_info.get('height')} "
                         f"{src_info.get('fps')}fps 音频={'有' if src_info['has_audio'] else '无'}")

        # 帧率：默认跟随原片；读不到或取消勾选时才用手填值
        src_frac = ffmpeg_frac(fps_from_probe(src_info)) if src else ""
        if self.follow_fps.get() and src_frac:
            fps_s = src_frac
            self.fps.set(frac_str(src_frac))
            self.log_msg(f"[帧率] 跟随原片 = {frac_str(src_frac)}fps（{fps_s}）")
        else:
            try:
                fps_s = fps_rate(float(self.fps.get()))
            except ValueError:
                messagebox.showerror("参数错误", "帧率必须是数字")
                return
            if frac_value(fps_s) <= 0:
                messagebox.showerror("参数错误", "帧率必须大于 0")
                return
            self.log_msg(f"[帧率] 手填 = {frac_str(fps_s)}fps（{fps_s}）")
            if src_frac and abs(frac_value(src_frac) - frac_value(fps_s)) > 0.01:
                self.log_msg(f"[警告] 原片是 {frac_str(src_frac)}fps，这里填的是 {frac_str(fps_s)}fps，"
                             f"两边不一致会让切点整体漂，建议勾选『跟随原片』")
        fps = frac_value(fps_s)

        # 探测下轨视频
        bot_info = {}
        if video_mode:
            bot_info = ffprobe_json(self.ffprobe.get(), bot_video)
            self.log_msg(f"[素材视频] {bot_video}  {bot_info.get('width')}x{bot_info.get('height')} "
                         f"{bot_info.get('fps')}fps 音频={'有' if bot_info['has_audio'] else '无'}")
            if bot_info.get("fps") and abs(float(bot_info["fps"]) - fps) > 0.01:
                self.log_msg(f"[警告] 素材视频是 {bot_info['fps']}fps，输出 {fps:g}fps 会按帧重采样，"
                             f"切点可能差 1 帧，最好让素材和原片同帧率")

        # 成片分辨率
        res = self.res.get()
        if res == "1920×1080":
            vw, vh = 1920, 1080
        elif res == "3840×2160":
            vw, vh = 3840, 2160
        elif res == "保持图片原始分辨率":
            vw, vh = 0, 0  # 不缩放
        else:
            # 自动（跟随原片）：有原片跟原片；只出图片成片时跟第一张图的原始尺寸
            vw = src_info.get("width") or bot_info.get("width") or 0
            vh = src_info.get("height") or bot_info.get("height") or 0
            if (not vw or not vh) and seq:
                img_info = ffprobe_json(self.ffprobe.get(), seq.get("first") or "")
                vw = img_info.get("width") or 0
                vh = img_info.get("height") or 0
            if not vw or not vh:
                vw, vh = 1920, 1080
                self.log_msg("[分辨率] 自动模式读不到原片/图片尺寸，回退 1920×1080")
            else:
                self.log_msg(f"[分辨率] 自动 → 跟随 {vw}×{vh}")

        name = self.outname.get().strip()
        if not name:
            if seq:
                name = seq["prefix"]
            elif video_mode:
                name = os.path.splitext(os.path.basename(bot_video))[0]
            else:
                name = "output"
        if out_file:
            cmp_path = out_file
            solo_path = os.path.join(base_dir, f"{name}_合成.mp4")
            blend_path = os.path.join(base_dir, f"{name}_叠片.mp4")
        else:
            solo_path = os.path.join(outdir, f"{name}_合成.mp4")
            cmp_path = os.path.join(outdir, f"{name}_上下对比.mp4")
            blend_path = os.path.join(outdir, f"{name}_叠片.mp4")

        do_solo = bool(self.make_solo.get())
        do_cmp = bool(self.make_cmp.get())
        do_blend = bool(self.make_blend.get())
        # 只做出来才有得核对：成片只在下轨是图片序列时才有
        outs, labels = [], []
        if do_solo and not video_mode:
            outs.append(solo_path)
            labels.append("成片")
        if do_cmp:
            outs.append(cmp_path)
            labels.append("对比片")
        if do_blend:
            outs.append(blend_path)
            labels.append("叠片")
        ff_path = self.ffmpeg.get()
        return {
            "kind": "cmp",
            "label": f"{name}（{' + '.join(labels) or '无输出'}）",
            "out": outs[0] if outs else base_dir,
            "outs": outs,
            "args": (seq, src, src_info, bot_video, bot_info, video_mode,
                     fps_s, crf, vw, vh, cmp_w, solo_path, cmp_path, blend_path,
                     do_solo, do_cmp, do_blend, ff_path,
                     self._enc_resolve(ff_path)),
        }

    def _run(self, seq, src, src_info, bot_video, bot_info, video_mode,
             fps_s, crf, vw, vh, cmp_w, solo_path, cmp_path, blend_path,
             do_solo, do_cmp, do_blend, ff, enc="x264"):
        try:
            src_has_audio = src_info.get("has_audio", False) and bool(src)
            bot_has_audio = bot_info.get("has_audio", False) if video_mode else False
            venc = venc_args(enc, crf, fps_s)

            # 组装输入：0 = 下轨（帧序列 / 视频），1 = 原片
            if video_mode:
                base_inputs = ["-i", bot_video]
            else:
                base_inputs = ["-start_number", str(seq["start"]), "-framerate", fps_s,
                               "-i", seq["pattern"]]
            if src:
                base_inputs += ["-i", src]

            # ---- 成片（仅图片模式）----
            if do_solo and not video_mode:
                self.log_msg("=" * 40)
                self.log_msg("[成片] 开始生成：" + os.path.basename(solo_path))
                if vw and vh:
                    vf = f"[0:v]scale={vw}:{vh}:flags=lanczos[v]"
                else:
                    vf = "[0:v]copy[v]"
                cmd = [ff, "-y"] + base_inputs + [
                    "-filter_complex", vf, "-map", "[v]"
                ]
                if src_has_audio:
                    cmd += ["-map", "1:a:0"]
                cmd += venc
                if src_has_audio:
                    cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000"]
                else:
                    cmd += ["-an"]
                cmd += ["-shortest", solo_path]
                self._exec(cmd, "成片")

            # ---- 对比片 ----
            if do_cmp:
                self.log_msg("=" * 40)
                self.log_msg("[对比片] 开始生成：" + os.path.basename(cmp_path))
                ref_w = src_info.get("width") or bot_info.get("width") or 1920
                ref_h = src_info.get("height") or bot_info.get("height") or 1080
                ch = int(round(cmp_w * (ref_h / max(ref_w, 1))))
                if ch == 0:
                    ch = 1080
                vf = (
                    f"[1:v]fps={fps_s},setpts=N/({fps_s}*TB),"
                    f"scale={cmp_w}:{ch}:flags=lanczos,"
                    f"pad={cmp_w}:{ch}:(ow-iw)/2:(oh-ih)/2,setsar=1[top];"
                    f"[0:v]fps={fps_s},setpts=N/({fps_s}*TB),"
                    f"scale={cmp_w}:{ch}:flags=lanczos,"
                    f"pad={cmp_w}:{ch}:(ow-iw)/2:(oh-ih)/2,setsar=1[bot];"
                    f"[top][bot]vstack=inputs=2[v]"
                )
                cmd = [ff, "-y"] + base_inputs + [
                    "-filter_complex", vf, "-map", "[v]"
                ]
                if src_has_audio:
                    cmd += ["-map", "1:a:0"]
                elif bot_has_audio:
                    cmd += ["-map", "0:a:0"]
                cmd += venc
                if src_has_audio or bot_has_audio:
                    cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000"]
                else:
                    cmd += ["-an"]
                cmd += ["-shortest", cmp_path]
                self._exec(cmd, "对比片")

            # ---- 叠片（原片 + 素材各 50% 混合）----
            if do_blend:
                self.log_msg("=" * 40)
                self.log_msg("[叠片] 开始生成：" + os.path.basename(blend_path))
                bw = vw or src_info.get("width") or bot_info.get("width") or 1920
                bh = vh or src_info.get("height") or bot_info.get("height") or 1080
                vf = (
                    f"[1:v]fps={fps_s},setpts=N/({fps_s}*TB),"
                    f"scale={bw}:{bh}:flags=lanczos,"
                    f"pad={bw}:{bh}:(ow-iw)/2:(oh-ih)/2,setsar=1[a];"
                    f"[0:v]fps={fps_s},setpts=N/({fps_s}*TB),"
                    f"scale={bw}:{bh}:flags=lanczos,"
                    f"pad={bw}:{bh}:(ow-iw)/2:(oh-ih)/2,setsar=1[b];"
                    f"[a][b]blend=all_mode=overlay:all_opacity=0.5[v]"
                )
                cmd = [ff, "-y"] + base_inputs + [
                    "-filter_complex", vf, "-map", "[v]"
                ]
                if src_has_audio:
                    cmd += ["-map", "1:a:0"]
                elif bot_has_audio:
                    cmd += ["-map", "0:a:0"]
                cmd += venc
                if src_has_audio or bot_has_audio:
                    cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000"]
                else:
                    cmd += ["-an"]
                cmd += ["-shortest", blend_path]
                self._exec(cmd, "叠片")

            self.log_msg("=" * 40)
            self.log_msg("全部完成 ✔")
            if do_solo and not video_mode:
                self.log_msg("成片：" + solo_path)
            if do_cmp:
                self.log_msg("对比片：" + cmp_path)
            if do_blend:
                self.log_msg("叠片：" + blend_path)
            self._notify("完成", "视频已生成完毕。")
        except Exception as e:
            self.log_msg("出错：" + str(e))
            self._notify_err("执行出错", str(e))
        finally:
            self.running = False
            self._ui_call(lambda: self.btn.configure(state="normal"))

    def _exec(self, cmd, tag):
        self.log_msg(" ".join('"%s"' % c if " " in c else c for c in cmd))
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace",
                                bufsize=1, creationflags=_NO_WIN)
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                self.log_msg(f"[{tag}] " + line)
        proc.wait()
        if proc.returncode != 0:
            raise RuntimeError(f"{tag} ffmpeg 退出码 {proc.returncode}")

    # ---------- 顺序拼接：片段管理 ----------
    def _join_sel_index(self):
        sel = self.clip_tree.selection()
        if not sel:
            return -1
        try:
            return int(sel[0]) - 1
        except Exception:
            return -1

    def _add_clip(self, kind, path, seq=None, info=None):
        if kind == "video":
            if info is None:
                info = ffprobe_json(self.ffprobe.get(), path)
            self.clips.append({"kind": "video", "path": path, "info": info,
                               "seq": None, "duration": float(info.get("duration") or 0)})
        else:
            self.clips.append({"kind": "img", "path": path, "info": None,
                               "seq": seq or {}, "duration": 0.0})

    def join_add_videos(self):
        paths = filedialog.askopenfilenames(
            title="选择要拼接的视频（可多选）",
            filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov *.flv *.wmv *.ts")],
            **self._dlg_kw("join_videos"))
        if not paths:
            return
        for p in paths:
            self._add_clip("video", p)
        self.log_msg(f"[拼接] 加入 {len(paths)} 个视频（按选择顺序排在列表末尾）")
        self._remember_dir("join_videos", paths[0])
        self._join_after_change(keep=len(self.clips))

    def join_add_imgdir(self):
        p = filedialog.askdirectory(title="选择图片序列文件夹", **self._dlg_kw("join_imgdir"))
        if not p:
            return
        seq = scan_image_sequence(p)
        if seq["error"]:
            messagebox.showerror("图片识别失败", seq["error"])
            return
        self._add_clip("img", p, seq=seq)
        self.log_msg(f"[拼接] 加入图片序列：{seq['count']} 帧，编号 {seq['digits']} 位，"
                     f"起始 {seq['start']}，格式 {os.path.basename(seq['pattern'])}")
        if seq.get("skipped"):
            self.log_msg(f"[拼接] 该目录已忽略 {seq['skipped']} 个命名不一致的文件")
        self._remember_dir("join_imgdir", p)
        self._join_after_change(keep=len(self.clips))

    def join_add_folder(self):
        p = filedialog.askdirectory(title="选择包含视频的文件夹（按文件名自然顺序加入）",
                                    **self._dlg_kw("join_folder"))
        if not p:
            return
        files = []
        try:
            for name in os.listdir(p):
                full = os.path.join(p, name)
                if os.path.isfile(full) and os.path.splitext(name)[1].lower() in VIDEO_EXTS:
                    files.append(full)
        except OSError as e:
            messagebox.showerror("读取失败", str(e))
            return
        if not files:
            messagebox.showwarning("提示", "该文件夹下没有视频文件")
            return
        files.sort(key=lambda f: natkey(os.path.basename(f)))
        for f in files:
            self._add_clip("video", f)
        self.log_msg(f"[拼接] 从文件夹加入 {len(files)} 个视频（按文件名自然排序）")
        self._remember_dir("join_folder", p)
        self._join_after_change(keep=len(self.clips))

    def _clipboard_paths(self):
        """读剪贴板里的路径（每行一条），去掉引号和 file:// 前缀，只留本机真实存在的。

        资源管理器里 Ctrl+C 复制文件/文件夹，剪贴板就是每行一个带引号的完整路径；
        这里先把这些噪声抹掉再判断存在，避免把一整段文字当成路径加进列表。
        """
        try:
            raw = self.clipboard_get()
        except tk.TclError:
            return []
        out = []
        for line in (raw or "").splitlines():
            s = line.strip().strip('"').strip("'").strip()
            low = s.lower()
            if low.startswith("file:///"):
                s = s[8:]
            if re.match(r"^/[A-Za-z]:", s):      # /C:/xxx → C:/xxx
                s = s[1:]
            if not s or not os.path.exists(s):
                continue
            p = os.path.normpath(s)
            if p not in out:
                out.append(p)
        return out

    def _folder_videos(self, folder):
        """文件夹下一层的视频文件，按文件名自然排序（不递归，免得把整盘素材都吞进来）。"""
        files = []
        try:
            for name in os.listdir(folder):
                full = os.path.join(folder, name)
                if os.path.isfile(full) and os.path.splitext(name)[1].lower() in VIDEO_EXTS:
                    files.append(full)
        except OSError:
            return []
        files.sort(key=lambda f: natkey(os.path.basename(f)))
        return files

    def join_add_clipboard(self):
        """从剪贴板粘贴路径入列：视频文件直接加，文件夹按图片序列 / 含视频的目录自动判定。"""
        paths = self._clipboard_paths()
        if not paths:
            messagebox.showwarning("剪贴板里没有可用路径",
                                   "先在资源管理器里选中文件或文件夹按 Ctrl+C，再点这里。\n"
                                   "剪贴板里是文字或图片时不算路径。")
            return
        added = 0
        for p in paths:
            if os.path.isfile(p):
                if os.path.splitext(p)[1].lower() in VIDEO_EXTS:
                    self._add_clip("video", p)
                    added += 1
                continue
            seq = scan_image_sequence(p)
            if seq.get("error"):
                files = self._folder_videos(p)
                for f in files:
                    self._add_clip("video", f)
                added += len(files)
            else:
                self._add_clip("img", p, seq=seq)
                added += 1
        if added:
            self.log_msg(f"[拼接] 从剪贴板加入 {added} 段（{len(paths)} 个路径）")
            self._join_after_change(keep=len(self.clips))
        else:
            messagebox.showwarning("没加进去",
                                   "剪贴板里的路径里没有视频文件，也没有能识别的图片序列。")

    def join_sort_by_name(self):
        if len(self.clips) < 2:
            return
        self.clips.sort(key=lambda c: natkey(os.path.basename(c["path"])))
        self.log_msg("[拼接] 片段已按文件名重新排序")
        self._join_after_change(keep=1)

    def join_move(self, delta):
        i = self._join_sel_index()
        j = i + delta
        if i < 0 or j < 0 or j >= len(self.clips):
            return
        self.clips[i], self.clips[j] = self.clips[j], self.clips[i]
        self._join_after_change(keep=j + 1)

    def join_remove(self):
        i = self._join_sel_index()
        if i < 0:
            return
        self.clips.pop(i)
        self._join_after_change(keep=min(i + 1, len(self.clips)))

    def join_clear(self):
        if not self.clips:
            return
        if not messagebox.askyesno("清空", "确定清空片段列表吗？（只清列表，不删文件）"):
            return
        self.clips.clear()
        self._join_after_change()

    def _join_after_change(self, keep=None):
        """列表变动后：帧率跟随第一段、自动补输出名、刷新表格与合计时长。"""
        first = self.clips[0] if self.clips else None
        if first and first["kind"] == "video" and self.join_follow.get():
            frac = ffmpeg_frac(fps_from_probe(first.get("info")))
            if frac:
                self.join_fps.set(frac_str(frac))
        if first and not self.join_outname.get().strip():
            if first["kind"] == "video":
                self.join_outname.set(os.path.splitext(os.path.basename(first["path"]))[0])
            else:
                self.join_outname.set(os.path.basename(first["path"]))
        if not self.clips:
            self.join_outname.set("")
        self._join_refresh(keep)

    def _join_refresh(self, keep=None):
        tv = self.clip_tree
        for it in tv.get_children():
            tv.delete(it)
        fps = frac_value(self._join_fps_frac()) or 24
        total = 0.0
        for i, c in enumerate(self.clips, 1):
            info = c.get("info") or {}
            if c["kind"] == "video":
                kind = "视频"
                detail = (f'{info.get("width")}×{info.get("height")} · '
                          f'{frac_str(info.get("fps_frac")) or "-"}fps · '
                          + ("有音频" if info.get("has_audio") else "无音频"))
            else:
                seq = c.get("seq") or {}
                kind = "图片序列"
                detail = f'{seq.get("count", 0)} 帧 · 编号 {seq.get("digits", 0)} 位'
            cin = float(c.get("in") or 0)
            cout = float(c.get("out") or 0)
            if cin or cout:
                cut = (f"{cin:g}~{cout:g}s" if cout else f"{cin:g}s 起")
            else:
                cut = "整段"
            dur = self._clip_dur(c, fps)
            c["duration"] = dur
            total += dur
            tv.insert("", "end", iid=str(i),
                      values=(i, kind, os.path.basename(c["path"]), hms(dur), cut, detail))
        if not self.clips:
            self.join_sum.set("尚未添加片段")
        else:
            extra = "（图片序列按时长按当前帧率估算）" if any(c["kind"] == "img" for c in self.clips) else ""
            self.join_sum.set(f"共 {len(self.clips)} 段，预计总时长 {hms(total)}{extra}")
        if keep and 1 <= keep <= len(self.clips):
            tv.selection_set(str(keep))
            tv.see(str(keep))
        self._join_show_range()

    def _join_fps_frac(self):
        """拼接用的帧率串：跟随第一段（读不到就用界面上的值）。"""
        if self.join_follow.get() and self.clips:
            first = self.clips[0]
            if first["kind"] == "video":
                frac = ffmpeg_frac(fps_from_probe(first.get("info")))
                if frac:
                    return frac
        try:
            return fps_rate(float(self.join_fps.get()))
        except Exception:
            return "24"

    def join_pick_outdir(self):
        p = filedialog.askdirectory(title="选择拼接成品的保存文件夹", **self._dlg_kw("join_out"))
        if p:
            self.join_outdir.set(p)
            self.join_out_file.set("")
            self._remember_dir("join_out", p)

    def join_pick_outfile(self):
        p = filedialog.askopenfilename(title="选择要覆盖的视频文件",
                                       filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov")],
                                       **self._dlg_kw("join_out"))
        if p:
            self.join_out_file.set(p)
            self.join_outdir.set(p)
            self._remember_dir("join_out", p)

    # ---------- 顺序拼接：执行 ----------
    def join_start(self):
        if self.running or self.join_running:
            return
        job = self._prepare_join_job()
        if not job:
            return
        self.join_running = True
        self.join_btn.configure(state="disabled")
        self._save_cfg()
        threading.Thread(target=self._join_run, args=job["args"], daemon=True).start()

    def _prepare_join_job(self):
        """校验并打包一条顺序拼接任务；参数不合法就弹提示、返回 None。

        与「开始拼接」共用校验：两处各写一套，迟早会出现"单跑能过、排队报错"。
        """
        if not self.clips:
            messagebox.showwarning("提示", "请先添加要拼接的片段")
            return
        ff = self.ffmpeg.get()
        if not ff or not os.path.exists(ff):
            messagebox.showerror("缺少 ffmpeg", "请先指定 ffmpeg.exe 路径")
            return
        try:
            crf = int(self.join_crf.get())
        except ValueError:
            messagebox.showerror("参数错误", "CRF 必须是数字")
            return
        fps_s = self._join_fps_frac()
        if frac_value(fps_s) <= 0:
            messagebox.showerror("参数错误", "帧率必须大于 0")
            return

        # 分辨率：跟随第一段（图片序列看第一张图）/ 固定档
        first = self.clips[0]
        res = self.join_res.get()
        if res == "1920×1080":
            vw, vh = 1920, 1080
        elif res == "3840×2160":
            vw, vh = 3840, 2160
        else:
            if first["kind"] == "video":
                info = first.get("info") or {}
                vw, vh = info.get("width") or 0, info.get("height") or 0
            else:
                img_info = ffprobe_json(self.ffprobe.get(), (first.get("seq") or {}).get("first") or "")
                vw, vh = img_info.get("width") or 0, img_info.get("height") or 0
            if not vw or not vh:
                vw, vh = 1920, 1080
        vw -= vw % 2
        vh -= vh % 2
        if vw <= 0 or vh <= 0:
            vw, vh = 1920, 1080

        # 输出路径
        out_file = self.join_out_file.get().strip()
        outdir = self.join_outdir.get().strip()
        name = self.join_outname.get().strip()
        if not name:
            name = (os.path.splitext(os.path.basename(first["path"]))[0]
                    if first["kind"] == "video" else os.path.basename(first["path"]))
        if out_file:
            if not os.path.exists(out_file):
                messagebox.showerror("覆盖文件不存在", out_file)
                return
            if not messagebox.askyesno("覆盖确认", f"将覆盖已有视频：\n{out_file}\n是否继续？"):
                return
            out_path = out_file
        elif outdir:
            try:
                os.makedirs(outdir, exist_ok=True)
            except OSError as e:
                messagebox.showerror("输出目录无效", str(e))
                return
            out_path = os.path.join(outdir, name + "_拼接.mp4")
            self._hist_add(outdir)      # 真出片用过的目录才进历史
        else:
            messagebox.showerror("缺少输出位置", "请选择输出文件夹，或选择要覆盖的视频文件")
            return

        # 能否直接无损拼：全是视频，且编码参数完全一致
        can_copy = bool(self.join_fast.get()) and all(c["kind"] == "video" for c in self.clips)
        reason = ""
        if can_copy:
            keys = []
            for c in self.clips:
                info = c.get("info") or {}
                if not (info.get("vcodec") and info.get("width")):
                    can_copy = False
                    reason = f"读不到 {os.path.basename(c['path'])} 的编码信息"
                    break
                keys.append(clip_join_key(info))
            if can_copy and len(set(keys)) > 1:
                can_copy = False
                reason = "片段的编码 / 分辨率 / 帧率 / 音频参数不一致"
            if can_copy and any((c.get("in") or c.get("out")) for c in self.clips):
                can_copy = False
                reason = "有片段设置了取用范围（掐头去尾必须重编码）"
            if can_copy:
                # 无损拼接不重编码，成片规格必然等于片段本身，跟设定不符就只能转码
                info0 = self.clips[0].get("info") or {}
                if (info0.get("width"), info0.get("height")) != (vw, vh):
                    can_copy = False
                    reason = f"要求的成片分辨率 {vw}×{vh} 与片段原始分辨率不一致"
                elif ffmpeg_frac(info0.get("fps_frac")) != fps_s:
                    can_copy = False
                    reason = f"要求的帧率 {frac_str(fps_s)} 与片段原始帧率不一致"
        elif not self.join_fast.get():
            reason = "已取消『参数一致时直接无损拼接』"
        elif any(c["kind"] == "img" for c in self.clips):
            reason = "列表里有图片序列，需要先转成视频"
        else:
            reason = "无法判断"

        self.log_msg("=" * 40)
        self.log_msg(f"[拼接] {len(self.clips)} 段，帧率 {frac_str(fps_s)}fps（{fps_s}），"
                     f"成片 {vw}×{vh}，CRF {crf}")
        if can_copy:
            self.log_msg("[拼接] 编码参数一致 → 走无损快速拼接（不重编码）")
        else:
            self.log_msg(f"[拼接] 先统一转码再拼接（原因：{reason}）")
            if "图片序列" in reason:
                self.log_msg("[拼接] 图片序列按当前帧率串成视频参与拼接")
        self.log_msg("[拼接] 输出：" + out_path)

        # 一条任务里要产出哪些文件：跑完拿它验有没有真出片
        outs = [out_path]
        enc = self._enc_resolve(ff)
        return {
            "kind": "join",
            "label": f"{len(self.clips)} 段拼接（{name}）",
            "out": out_path,
            "outs": outs,
            "args": (list(self.clips), ff, fps_s, crf, vw, vh, out_path,
                     can_copy, self.join_keep_tmp.get(), self.ffprobe.get(), enc),
        }

    def _raw_dur(self, clip, fps):
        """片段整段原始时长（不看掐头去尾）。"""
        if clip["kind"] == "video":
            return float((clip.get("info") or {}).get("duration") or 0)
        seq = clip.get("seq") or {}
        return (seq.get("count") or 0) / (frac_value(fps) or 24)

    def _clip_dur(self, clip, fps):
        """片段实际进成片的时长（已算上取用范围）。"""
        total = self._raw_dur(clip, fps)
        cin = float(clip.get("in") or 0)
        cout = float(clip.get("out") or 0)
        if cout > cin:
            return max(0.0, cout - cin)
        return max(0.0, total - cin)

    # ---------- 拖拽排序 ----------
    def _join_drag_start(self, ev):
        self._drag_iid = self.clip_tree.identify_row(ev.y)
        self._drag_moved = False

    def _join_drag_move(self, ev):
        iid = self._drag_iid
        if not iid:
            return
        kids = self.clip_tree.get_children()
        if not kids or iid not in kids:
            return
        tgt = self.clip_tree.identify_row(ev.y)
        dest = kids.index(tgt) if tgt else len(kids) - 1
        if dest != kids.index(iid):
            self.clip_tree.move(iid, "", dest)
            self._drag_moved = True

    def _join_drag_drop(self, ev):
        iid, moved = self._drag_iid, self._drag_moved
        self._drag_iid, self._drag_moved = "", False
        if not iid or not moved:
            return
        order = [int(x) for x in self.clip_tree.get_children()]
        if sorted(order) != list(range(1, len(self.clips) + 1)):
            return  # 中途有异常顺序就放弃，保持原样
        self.clips = [self.clips[i - 1] for i in order]
        keep = order.index(int(iid)) + 1
        self._join_after_change(keep=keep)
        self.log_msg(f"[拼接] 拖拽调整：该片段现在排第 {keep} 位")

    # ---------- 取用范围（掐头去尾） ----------
    def _join_show_range(self):
        """选中行变化时，把该段当前的取用范围回填到输入框。"""
        if self._filling_range:
            return
        i = self._join_sel_index()
        self._filling_range = True
        try:
            if i < 0 or i >= len(self.clips):
                self.join_in.set("")
                self.join_out.set("")
                self.join_clipinfo.set("未选中片段")
                return
            c = self.clips[i]
            cin = float(c.get("in") or 0)
            cout = float(c.get("out") or 0)
            self.join_in.set(f"{cin:g}" if cin else "")
            self.join_out.set(f"{cout:g}" if cout else "")
            total = self._raw_dur(c, self._join_fps_frac())
            if c["kind"] == "img":
                seq = c.get("seq") or {}
                self.join_clipinfo.set(f"{seq.get('count', 0)} 帧 / {hms(total)}")
            else:
                self.join_clipinfo.set(f"原长 {hms(total)}")
        finally:
            self._filling_range = False

    def join_apply_range(self):
        i = self._join_sel_index()
        if i < 0:
            messagebox.showwarning("提示", "请先在列表里选中要掐头去尾的片段")
            return
        c = self.clips[i]
        total = self._raw_dur(c, self._join_fps_frac())
        try:
            cin = float(self.join_in.get().strip() or 0)
            cout = float(self.join_out.get().strip() or 0)
        except ValueError:
            messagebox.showerror("参数错误", "入点 / 出点要填秒数，例如 1.5（留空表示从 0 / 到尾）")
            return
        if cin < 0 or cout < 0:
            messagebox.showerror("参数错误", "入点 / 出点不能是负数")
            return
        if total > 0 and cin >= total - 1e-6:
            messagebox.showerror("参数错误", f"入点 {cin:g}s 已到片段结尾（原长 {total:.2f}s）")
            return
        if cout and cout <= cin:
            messagebox.showerror("参数错误", f"出点 {cout:g}s 必须大于入点 {cin:g}s")
            return
        if cout and total and cout > total + 1e-6:
            messagebox.showerror("参数错误", f"出点 {cout:g}s 超出片段长度 {total:.2f}s")
            return
        c["in"] = cin
        c["out"] = cout
        used = self._clip_dur(c, self._join_fps_frac())
        end = f"{cout:g}s" if cout else f"{total:.2f}s（到尾）"
        self.log_msg(f"[拼接] 第 {i + 1} 段取 {cin:g}s → {end}，进片时长 {used:.2f}s")
        self._join_after_change(keep=i + 1)

    def join_clear_range(self):
        i = self._join_sel_index()
        if i < 0:
            messagebox.showwarning("提示", "请先在列表里选中片段")
            return
        c = self.clips[i]
        c["in"] = 0.0
        c["out"] = 0.0
        self.log_msg(f"[拼接] 第 {i + 1} 段恢复整段")
        self._join_after_change(keep=i + 1)

    def _join_run(self, clips, ff, fps_s, crf, vw, vh, out_path, can_copy, keep_tmp, ffprobe,
                  enc="x264"):
        tmpdir = ""
        ok = False
        try:
            tmpdir = tempfile.mkdtemp(prefix="_join_", dir=os.path.dirname(os.path.abspath(out_path)))
            ext = os.path.splitext(out_path)[1].lower() or ".mp4"
            final_tmp = os.path.join(tmpdir, "joined" + ext)

            def write_list(entries):
                path = os.path.join(tmpdir, "concat.txt")
                with open(path, "w", encoding="utf-8") as f:
                    for e in entries:
                        f.write(f"file '{concat_escape(e)}'\n")
                return path

            def concat_copy(entries, tag):
                lst = write_list(entries)
                cmd = [ff, "-y", "-hide_banner", "-f", "concat", "-safe", "0",
                       "-i", lst]
                cmd += ["-c", "copy"]
                if ext == ".mp4":
                    cmd += ["-movflags", "+faststart"]
                cmd += [final_tmp]
                self._exec_progress(cmd, tag)
                return os.path.exists(final_tmp) and os.path.getsize(final_tmp) > 0

            if can_copy:
                if not concat_copy([c["path"] for c in clips], "无损拼接"):
                    self.log_msg("[拼接] 无损拼接没成功，改走统一转码再拼接")
                    can_copy = False

            if not can_copy:
                any_audio = any((c.get("info") or {}).get("has_audio")
                                for c in clips if c["kind"] == "video")
                if any_audio and not all((c.get("info") or {}).get("has_audio")
                                         for c in clips if c["kind"] == "video"):
                    self.log_msg("[拼接] 有片段没音轨，已为其补静音，保证音画长度对齐")
                parts = []
                n = len(clips)
                for i, c in enumerate(clips, 1):
                    dur = self._clip_dur(c, fps_s)
                    part = os.path.join(tmpdir, f"part_{i:03d}.mp4")
                    cmd = self._join_norm_cmd(ff, c, part, vw, vh, fps_s, crf, any_audio, dur, enc)
                    self.log_msg(f"[拼接] ({i}/{n}) 统一规格 ← {os.path.basename(c['path'])}")
                    self._exec_progress(cmd, f"拼接 {i}/{n}", dur)
                    parts.append(part)
                self.log_msg("[拼接] 各段规格已统一，开始首尾相接")
                if not concat_copy(parts, "合并"):
                    raise RuntimeError("合并失败")

            os.replace(final_tmp, out_path)
            ok = True
            self.log_msg("=" * 40)
            self.log_msg("[拼接] 完成 ✔ " + out_path)
            msg = f"已生成：\n{out_path}"
            if ffprobe and os.path.exists(ffprobe):
                info = ffprobe_json(ffprobe, out_path)
                if info:
                    self.log_msg(f"[拼接] 成品 {info.get('width')}×{info.get('height')} "
                                 f"{info.get('fps')}fps 时长 {hms(info.get('duration'))} "
                                 f"音频={'有' if info.get('has_audio') else '无'}")
                    msg += f"\n\n时长 {hms(info.get('duration'))}"
            self._notify("拼接完成", msg)
        except Exception as e:
            self.log_msg("[拼接] 出错：" + str(e))
            self._notify_err("拼接出错", str(e))
        finally:
            if tmpdir:
                if ok and not keep_tmp:
                    shutil.rmtree(tmpdir, ignore_errors=True)
                else:
                    self.log_msg("[拼接] 临时文件保留在：" + tmpdir)
            self.join_running = False
            self._ui_call(self._join_finish)

    def _join_finish(self):
        self.join_btn.configure(state="normal")

    # ---------- 视频提亮：片段管理 ----------
    def bright_add_videos(self):
        paths = filedialog.askopenfilenames(
            title="选择要提亮的视频（可多选）",
            filetypes=[("视频文件", "*.mp4 *.mkv *.avi *.mov *.flv *.wmv *.ts")],
            **self._dlg_kw("bright_videos"))
        if not paths:
            return
        added = 0
        for p in paths:
            if any(c["path"] == p for c in self.bright_clips):
                continue
            info = ffprobe_json(self.ffprobe.get(), p)
            self.bright_clips.append({"path": p, "info": info})
            added += 1
        self.log_msg(f"[提亮] 加入 {added} 个视频")
        self._remember_dir("bright_videos", paths[0])
        self._bright_refresh()

    def bright_add_clipboard(self):
        """从剪贴板粘贴路径加入提亮列表：视频文件直接加，文件夹取里面一层的视频。"""
        paths = self._clipboard_paths()
        if not paths:
            messagebox.showwarning("剪贴板里没有可用路径",
                                   "先在资源管理器里选中视频文件或文件夹按 Ctrl+C，再点这里。")
            return
        files = []
        for p in paths:
            if os.path.isfile(p):
                if os.path.splitext(p)[1].lower() in VIDEO_EXTS:
                    files.append(p)
            elif os.path.isdir(p):
                files += self._folder_videos(p)
        added = 0
        for p in files:
            if any(c["path"] == p for c in self.bright_clips):
                continue
            self.bright_clips.append({"path": p, "info": ffprobe_json(self.ffprobe.get(), p)})
            added += 1
        self.log_msg(f"[提亮] 从剪贴板加入 {added} 个视频（剪贴板 {len(paths)} 个路径）")
        if not added:
            messagebox.showwarning("没加进去", "剪贴板里没有可用的视频文件，或这些视频已在列表里。")
        self._bright_refresh()

    def bright_remove(self):
        sel = self.bright_tree.selection()
        if not sel:
            return
        i = int(sel[0]) - 1
        if 0 <= i < len(self.bright_clips):
            self.bright_clips.pop(i)
            self._bright_refresh()

    def bright_clear(self):
        if not self.bright_clips:
            return
        if not messagebox.askyesno("清空", "确定清空待提亮列表吗？（只清列表，不删文件）"):
            return
        self.bright_clips.clear()
        self._bright_refresh()

    def bright_pick_outdir(self):
        p = filedialog.askdirectory(title="选择提亮成品的保存文件夹", **self._dlg_kw("bright_out"))
        if p:
            self.bright_outdir.set(p)
            self._remember_dir("bright_out", p)

    def _bright_refresh(self):
        tv = self.bright_tree
        for it in tv.get_children():
            tv.delete(it)
        for i, c in enumerate(self.bright_clips, 1):
            info = c.get("info") or {}
            spec = (f'{info.get("width") or "-"}×{info.get("height") or "-"} · '
                    f'{frac_str(info.get("fps_frac")) or info.get("fps") or "-"}fps · '
                    + ("有音频" if info.get("has_audio") else "无音频"))
            tv.insert("", "end", iid=str(i),
                      values=(i, os.path.basename(c["path"]), spec,
                              hms(float(info.get("duration") or 0))))

    # ---------- 视频提亮：执行 ----------
    def bright_start(self):
        if self.running or self.bright_running:
            return
        job = self._prepare_bright_job()
        if not job:
            return
        self.bright_running = True
        self.bright_btn.configure(state="disabled")
        self._save_cfg()
        threading.Thread(target=self._bright_run, args=job["args"], daemon=True).start()

    def _prepare_bright_job(self):
        """校验并打包一条提亮任务：一次处理列表里所有片段，产出逐段命名。"""
        if not self.bright_clips:
            messagebox.showwarning("提示", "请先添加要提亮的视频")
            return
        ff = self.ffmpeg.get()
        if not ff or not os.path.exists(ff):
            messagebox.showerror("缺少 ffmpeg", "请先指定 ffmpeg.exe 路径")
            return
        outdir = self.bright_outdir.get().strip()
        if not outdir:
            messagebox.showerror("缺少输出位置", "请选择成品保存文件夹")
            return
        try:
            crf = int(self.bright_crf.get())
        except ValueError:
            messagebox.showerror("参数错误", "CRF 必须是数字")
            return
        level = self.bright_level.get()
        if level not in BRIGHT_LEVELS:
            messagebox.showerror("参数错误", "提亮档位无效，请重新选择")
            return
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError as e:
            messagebox.showerror("输出目录无效", str(e))
            return
        self._hist_add(outdir)          # 真出片用过的目录才进历史
        denoise = self.bright_denoise.get()
        self.log_msg("=" * 40)
        self.log_msg(f"[提亮] {len(self.bright_clips)} 段，档位「{level}」，"
                     f"{'降噪开' if denoise else '降噪关'}，CRF {crf}")
        self.log_msg("[提亮] 输出：" + outdir)

        enc = self._enc_resolve(ff)
        outs = [os.path.join(outdir, os.path.splitext(os.path.basename(c["path"]))[0] + "_提亮.mp4")
                for c in self.bright_clips]
        return {
            "kind": "bright",
            "label": f"{len(self.bright_clips)} 段提亮（档位「{level}」）",
            "out": outdir,
            "outs": outs,
            "args": (list(self.bright_clips), ff, crf, outdir, level, denoise, enc,
                     self.ffprobe.get()),
        }

    def _bright_run(self, clips, ff, crf, outdir, level, denoise, enc, ffprobe):
        try:
            n = len(clips)
            done = 0
            for i, c in enumerate(clips, 1):
                path = c["path"]
                info = c.get("info") or {}
                dur = float(info.get("duration") or 0)
                if not os.path.exists(path):
                    self.log_msg(f"[提亮] ({i}/{n}) 文件不存在，已跳过：{path}")
                    continue
                stem = os.path.splitext(os.path.basename(path))[0]
                out_path = os.path.join(outdir, f"{stem}_提亮.mp4")
                self.log_msg(f"[提亮] ({i}/{n}) ← {os.path.basename(path)}")
                cmd = self._bright_norm_cmd(ff, c, out_path, crf, level, denoise, enc, dur)
                self._exec_progress(cmd, f"提亮 {i}/{n}", dur)
                done += 1
                if ffprobe and os.path.exists(ffprobe) and os.path.exists(out_path):
                    o = ffprobe_json(ffprobe, out_path)
                    if o:
                        self.log_msg(f"[提亮] 成品 {o.get('width')}×{o.get('height')} "
                                     f"{o.get('fps')}fps 时长 {hms(o.get('duration'))}")
            self.log_msg("=" * 40)
            self.log_msg(f"[提亮] 完成 ✔ 共 {done}/{n} 段 → " + outdir)
            self._notify("提亮完成", f"已提亮 {done} 段：\n{outdir}")
        except Exception as e:
            self.log_msg("[提亮] 出错：" + str(e))
            self._notify_err("提亮出错", str(e))
        finally:
            self.bright_running = False
            self._ui_call(self._bright_finish)

    def _bright_finish(self):
        self.bright_btn.configure(state="normal")

    def bright_preview(self, level=None):
        """选中一段，抽中间帧出「原片 / 提亮」对照图；level 指定档位，缺省用下拉框当前档。"""
        if self._preview_busy or self.bright_running:
            return
        sel = self.bright_tree.selection()
        if not sel:
            messagebox.showwarning("提示", "请先在列表里选中要预览的片段")
            return
        i = int(sel[0]) - 1
        if not (0 <= i < len(self.bright_clips)):
            return
        ff = self.ffmpeg.get()
        if not ff or not os.path.exists(ff):
            messagebox.showerror("缺少 ffmpeg", "请先指定 ffmpeg.exe 路径")
            return
        if level is None:
            level = self.bright_level.get()
        else:
            # 档位快切按钮：同步下拉框，批量转码沿用刚预览的这一档
            self.bright_level.set(level)
        if level not in BRIGHT_LEVELS:
            messagebox.showerror("参数错误", "提亮档位无效，请重新选择")
            return
        self._sync_level_btn_state(level)
        clip = self.bright_clips[i]
        dur = float((clip.get("info") or {}).get("duration") or 0)
        seek = max(0.1, dur / 2) if dur > 0 else 0.1
        denoise = self.bright_denoise.get()
        self._preview_busy = True
        t = threading.Thread(target=self._bright_preview_run,
                             args=(clip, ff, level, denoise, seek), daemon=True)
        t.start()

    def _bright_preview_level(self, level):
        """预览区档位快切按钮：直接按指定档位出对照，不用回下拉框重选。"""
        self.bright_preview(level=level)

    def _sync_level_btn_state(self, level):
        """预览区档位按钮高亮当前档（● 前缀），其余还原。"""
        for name, b in self._bright_level_btns.items():
            b.configure(text=("● " + name) if name == level else name)

    def _bright_preview_run(self, clip, ff, level, denoise, seek):
        tmp = ""
        try:
            tmp = tempfile.mkdtemp(prefix="_bright_preview_")
            self._preview_tmp = tmp
            raw = os.path.join(tmp, "raw.png")
            bright = os.path.join(tmp, "bright.png")
            compare = os.path.join(tmp, "compare.png")
            base_vf = "scale=320:-2:flags=lanczos,setsar=1"
            bright_vf = ",".join(self._bright_filter_parts(level, denoise)) + "," + base_vf

            # 左：原片帧；右：按当前档位提亮后的帧
            self._run_preview_frame(ff, clip["path"], seek, raw, base_vf)
            self._run_preview_frame(ff, clip["path"], seek, bright, bright_vf)
            # 并排合成对照图
            cmd = [ff, "-y", "-hide_banner", "-i", raw, "-i", bright,
                   "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]",
                   "-map", "[v]", "-frames:v", "1", compare]
            self.log_msg(" ".join('"%s"' % c if " " in c else c for c in cmd))
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", creationflags=_NO_WIN)
            if r.returncode != 0:
                tail = "\n".join([l for l in (r.stderr or "").splitlines() if l.strip()][-6:])
                raise RuntimeError(f"对照图合成失败：{tail}")
            self.log_msg(f"[提亮预览] 对照帧已生成（档位「{level}」"
                         f"，{'降噪开' if denoise else '降噪关'}）")
            self._ui_call(lambda: self._show_preview(compare))
        except Exception as e:
            self.log_msg("[提亮预览] 出错：" + str(e))
            self._ui_call(lambda: messagebox.showerror("预览出错", str(e)))
        finally:
            self._preview_busy = False

    def _run_preview_frame(self, ff, path, seek, out_png, vf):
        cmd = [ff, "-y", "-hide_banner", "-ss", f"{seek:.3f}", "-i", path,
               "-frames:v", "1", "-vf", vf, out_png]
        self.log_msg(" ".join('"%s"' % c if " " in c else c for c in cmd))
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", creationflags=_NO_WIN)
        if r.returncode != 0:
            tail = "\n".join([l for l in (r.stderr or "").splitlines() if l.strip()][-6:])
            raise RuntimeError(f"抽帧失败：{tail}")

    def _show_preview(self, png):
        try:
            self._preview_img = tk.PhotoImage(file=png)
            self.bright_preview_label.configure(image=self._preview_img, text="")
        except Exception as e:
            self.bright_preview_label.configure(image="", text=f"预览图载入失败：{e}")

    def _bright_filter_parts(self, level, denoise):
        """提亮视觉滤镜部件（降噪 → curves 抬黑场 → eq 调对比/伽马/亮度）。

        成品命令与抽帧预览共用这一份，避免滤镜参数复制两处；不含帧率规整与像素格式。
        """
        L = BRIGHT_LEVELS[level]
        parts = []
        if denoise:
            parts.append(f"hqdn3d={L['denoise']}")
        parts += [
            f"curves=all={L['curve']}",
            f"eq=contrast={L['contrast']}:gamma={L['gamma']}:brightness={L['brightness']}:saturation=1.0",
        ]
        return parts

    def _bright_norm_cmd(self, ff, clip, out_path, crf, level, denoise, enc, dur=0):
        """把一段视频提亮成成品：保持原分辨率 / 帧率，只改画面明暗，音频原样保留。"""
        info = clip.get("info") or {}
        fps_s = ffmpeg_frac(fps_from_probe(info)) or "24"
        has_a = bool(info.get("has_audio"))
        vparts = self._bright_filter_parts(level, denoise)
        vparts += [
            f"fps={fps_s}", f"setpts=N/({fps_s}*TB)", "setsar=1", "format=yuv420p",
        ]
        cmd = [ff, "-y", "-hide_banner", "-i", clip["path"]]
        graph = ["[0:v]" + ",".join(vparts) + "[v]"]
        maps = ["-map", "[v]"]
        if has_a:
            graph.append("[0:a]aformat=sample_fmts=fltp:sample_rates=48000:"
                         "channel_layouts=stereo[a]")
            maps += ["-map", "[a]"]
        cmd += ["-filter_complex", ";".join(graph)] + maps
        if has_a:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        else:
            cmd += ["-an"]
        cmd += venc_args(enc, crf, fps_s)
        # 时长按整帧卡死，避免段尾留半帧造成假帧率
        fps_v = frac_value(fps_s) or 24.0
        frames = int(round(float(dur) * fps_v)) if dur and dur > 0 else 0
        if frames > 0:
            cmd += ["-frames:v", str(frames)]
            if has_a:
                cmd += ["-t", f"{frames / fps_v:.6f}"]
        elif dur and dur > 0:
            cmd += ["-t", f"{dur:.3f}"]
        cmd += [out_path]
        return cmd

    def _join_norm_cmd(self, ff, clip, out_part, vw, vh, fps_s, crf, any_audio, dur=0,
                       enc="x264"):
        """把一个片段规整成统一规格的中间片：同宽高 / 同帧率 / 同像素格式 / 同音频。

        统一用 -t 卡死每段时长：补静音的 anullsrc 是无限长源，只靠 -shortest
        在滤镜图里可能不生效（实测会一直编码下去），-t 才稳，顺带把音频尾部
        padding 也切掉，保证后续 copy 拼接不会越拼越不同步。
        """
        if clip["kind"] == "video":
            inputs = ["-i", clip["path"]]
            has_a = bool((clip.get("info") or {}).get("has_audio"))
        else:
            seq = clip.get("seq") or {}
            inputs = ["-start_number", str(seq.get("start", 1)), "-framerate", fps_s,
                      "-i", seq.get("pattern", "")]
            has_a = False
        cmd = [ff, "-y", "-hide_banner"] + inputs
        # 掐头去尾：在滤镜里 trim（不是输入端 -ss），解码后精确到帧
        cin = float(clip.get("in") or 0)
        cout = float(clip.get("out") or 0)
        cut = cin > 0 or cout > 0
        vparts = []
        if cut:
            t = f"trim=start={cin:.3f}"
            if cout > cin:
                t += f":end={cout:.3f}"
            vparts += [t, "setpts=PTS-STARTPTS"]
        vparts += [f"fps={fps_s}", f"setpts=N/({fps_s}*TB)",
                   f"scale={vw}:{vh}:force_original_aspect_ratio=decrease:flags=lanczos",
                   f"pad={vw}:{vh}:(ow-iw)/2:(oh-ih)/2", "setsar=1", "format=yuv420p"]
        graph = ["[0:v]" + ",".join(vparts) + "[v]"]
        maps = ["-map", "[v]"]
        if any_audio:
            if has_a:
                aparts = []
                if cut:
                    at = f"atrim=start={cin:.3f}"
                    if cout > cin:
                        at += f":end={cout:.3f}"
                    aparts += [at, "asetpts=PTS-STARTPTS"]
                aparts.append("aformat=sample_fmts=fltp:sample_rates=48000:"
                              "channel_layouts=stereo")
                graph.append("[0:a]" + ",".join(aparts) + "[a]")
            else:
                # 没音轨的片段补静音，长度由 -t 卡着走
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
                graph.append("[1:a]aformat=sample_fmts=fltp:sample_rates=48000:"
                             "channel_layouts=stereo[a]")
            maps += ["-map", "[a]"]
        cmd += ["-filter_complex", ";".join(graph)] + maps
        if any_audio:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        else:
            cmd += ["-an"]
        cmd += venc_args(enc, crf, fps_s)
        # 每段长度按整帧数卡死：只用 -t 秒数会在段尾留半帧，
        # 拼起来后容器的 r_frame_rate 会被读成 48fps 这种假帧率。
        fps_v = frac_value(fps_s) or 24.0
        frames = int(round(float(dur) * fps_v)) if dur and dur > 0 else 0
        if frames > 0:
            cmd += ["-frames:v", str(frames)]
            if any_audio:
                cmd += ["-t", f"{frames / fps_v:.6f}"]
        elif dur and dur > 0:
            cmd += ["-t", f"{dur:.3f}"]
        cmd += [out_part]
        return cmd

    def _exec_progress(self, cmd, tag, dur=0):
        """跑 ffmpeg 并只按 10% 一步打进度，避免长片日志刷屏。"""
        self.log_msg(" ".join('"%s"' % c if " " in c else c for c in cmd))
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace",
                                bufsize=1, creationflags=_NO_WIN)
        last_pct = -10
        tail = []
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            tail.append(line)
            if len(tail) > 10:
                tail.pop(0)
            m = re.search(r"time=(\d+):(\d+):(\d+\.?\d*)", line)
            if m and dur > 0:
                t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                pct = min(100, int(t / dur * 100))
                if pct >= last_pct + 10:
                    last_pct = pct
                    self.log_msg(f"[{tag}] {pct}%")
        proc.wait()
        if proc.returncode != 0:
            self.log_msg(f"[{tag}] ffmpeg 末尾输出：")
            for l in tail[-8:]:
                self.log_msg("    " + l)
            raise RuntimeError(f"{tag} ffmpeg 退出码 {proc.returncode}")


if __name__ == "__main__":
    app = App()
    app.mainloop()

