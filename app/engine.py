"""下载 / 转码引擎：yt-dlp 取流，ffmpeg 输出单一可播文件。

输出模式：原格式（无损封装，不转码）/ H.265 MP4 / H.264 MP4。
支持 YouTube 与哔哩哔哩（含分P），可选 cookies.txt 提升 B 站画质。
"""

from __future__ import annotations

import copy
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import yt_dlp
from yt_dlp.utils import DownloadCancelled

import platform_utils as plat

APP_NAME = "YouTube-DL"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 输出模式：原格式（无损封装不转码）/ H.265 / H.264
MODE_ORIGINAL = "original"
MODE_H265 = "h265"
MODE_H264 = "h264"
OUTPUT_MODES = (MODE_ORIGINAL, MODE_H265, MODE_H264)
MODE_SUMMARY = {
    MODE_ORIGINAL: "原格式",
    MODE_H265: "H.265 MP4",
    MODE_H264: "H.264 MP4",
}
STANDARD_HEIGHTS = (144, 240, 360, 480, 720, 1080, 1440, 2160, 4320)


class Cancelled(Exception):
    pass


class EngineError(Exception):
    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.detail = detail


def human_size(n) -> str:
    if not n:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def human_duration(sec) -> str:
    if not sec:
        return "—"
    sec = int(round(sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def friendly_error(raw: str) -> str:
    text = (raw or "").strip()
    low = text.lower()
    if "sign in to confirm" in low or ("bot" in low and "confirm" in low):
        return "站点要求登录验证，请稍后重试，或导入 Cookie 后再试。"
    if "no video formats found" in low:
        return "未能获取视频流：可能需要登录 Cookie，或该视频受地区/会员限制。"
    if "大会员" in text or ("vip" in low and "bili" in low):
        return "该清晰度需要哔哩哔哩大会员。"
    if "request was banned" in low or ("risk" in low and "bili" in low):
        return "哔哩哔哩触发风控，请稍后重试或导入 Cookie。"
    if "video unavailable" in low:
        return "视频不可用：可能已被删除、设为私享或存在地区限制。"
    if "private video" in low:
        return "这是私享视频，无法下载。"
    if "members-only" in low or "join this channel" in low:
        return "该视频仅限频道会员观看。"
    if "confirm your age" in low or "age-restricted" in low or "age restricted" in low:
        return "该视频有年龄限制，需要登录后才能访问。"
    if "unsupported url" in low:
        return "无法识别该链接，请粘贴 YouTube 或哔哩哔哩视频地址。"
    if "http error 403" in low:
        return "媒体地址被拒绝（403）：可能需要 Cookie，或链接已过期。"
    if "timed out" in low or "timeout" in low:
        return "网络连接超时，请检查网络后重试。"
    if "no space left" in low:
        return "磁盘空间不足，请清理后重试。"
    if "ffmpeg" in low and "not found" in low:
        return "找不到 ffmpeg，应用组件不完整。"
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    text = re.sub(r"^ERROR:\s*", "", text)
    return text.splitlines()[0][:300] if text else "发生未知错误。"


def normalize_mode(mode) -> str:
    mode = (mode or "").lower()
    return mode if mode in OUTPUT_MODES else MODE_H265


def remux_container(vext: str, aext: str = "") -> str:
    """原格式模式：按源流扩展名选最贴近原始封装的外层容器。"""
    def group(ext: str) -> str:
        ext = (ext or "").lower().lstrip(".")
        if ext in ("mp4", "m4v", "mov", "m4a"):
            return "mp4"
        if ext in ("webm", "weba"):
            return "webm"
        return ext

    vg, ag = group(vext), group(aext)
    if not ag:
        return vg if vg in ("mp4", "webm") else "mkv"
    if vg == ag and vg in ("mp4", "webm"):
        return vg
    return "mkv"


def sanitize_filename(name: str, limit: int = 90, max_bytes: int = 170) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\:*?\"<>|]+", " ", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    name = (name or "video")[:limit].strip() or "video"
    raw = name.encode("utf-8")
    if len(raw) > max_bytes:
        name = raw[:max_bytes].decode("utf-8", "ignore").rstrip(" .") or "video"
    return name


def normalize_height(h) -> int:
    try:
        h = int(round(float(h)))
    except Exception:
        return 0
    for std in STANDARD_HEIGHTS:
        if abs(h - std) <= max(2, std * 0.035):
            return std
    return h


def is_bilibili(url: str) -> bool:
    try:
        host = urllib.parse.urlsplit(url).netloc.lower()
    except Exception:
        return False
    return any(h in host for h in ("bilibili.com", "b23.tv", "bilibili.tv", "acg.tv"))


def url_part_index(url: str) -> int:
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        return max(1, int((q.get("p") or ["1"])[0]))
    except Exception:
        return 1


def strip_part_param(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
        if "/video/" not in parts.path:
            return url
        q = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != "p"]
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path,
                                        urllib.parse.urlencode(q), parts.fragment))
    except Exception:
        return url


def resolve_short_url(url: str) -> str:
    try:
        if "b23.tv" not in urllib.parse.urlsplit(url).netloc.lower():
            return url
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.geturl() or url
    except Exception:
        return url


class Engine:
    """耗时操作都在后台线程，主线程只消费 events 队列。"""

    def __init__(self, root_dir: Path):
        self.root_dir = root_dir
        self.bin_dir = root_dir / "bin"
        self.ffmpeg = self.bin_dir / ("ffmpeg.exe" if plat.IS_WIN else "ffmpeg")
        self.ffprobe = self.bin_dir / ("ffprobe.exe" if plat.IS_WIN else "ffprobe")

        self.support_dir = plat.support_dir()
        self.tmp_root = self.support_dir / "tmp"
        self.thumb_dir = self.support_dir / "thumbs"
        self.support_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        plat.process_guard_init()

        self.events: queue.Queue = queue.Queue()
        self.info: dict = {}
        self.title: str = ""
        self.duration: int = 0
        self.combos: list[dict] = []
        self.parts: list[dict] = []
        self.part_index: int = 0
        self.part_total: int = 1
        self.base_url: str = ""
        self.active_url: str = ""
        self.site: str = ""
        self.cookiefile: Path | None = None

        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self._proc_lock = threading.Lock()
        self._aux: set[subprocess.Popen] = set()
        self._run_dir: Path | None = None
        self._op = 0

    # ---------------------------------------------------------------- 公共接口
    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def op(self) -> int:
        return self._op

    def set_cookiefile(self, path: Path | None):
        self.cookiefile = Path(path) if path and Path(path).exists() else None

    def parse(self, url: str):
        self._launch(self._parse_worker, url)

    def select_part(self, index: int):
        """切换分P：不联网，直接复用解析结果。"""
        if self.busy or not self.parts:
            return
        if index < 0 or index >= len(self.parts):
            return
        entry = self.parts[index]
        self.part_index = index
        self.info = entry
        self.title = entry.get("title") or self.title
        self.duration = int(entry.get("duration") or 0)
        self.active_url = entry.get("webpage_url") or self._build_part_url(self.base_url, index)
        self.combos = self._build_combos(entry)
        self._emit(self._op, "meta", **self._meta_payload(entry))
        self._emit(self._op, "status", text=f"已切换到 P{index + 1}，选择清晰度后下载。")
        self._emit(self._op, "formats", combos=self.combos)

    def download(self, combo: dict, out_dir: Path, mode: str = MODE_H265):
        self._launch(self._download_worker, combo, out_dir, normalize_mode(mode))

    def cancel(self):
        self._cancel.set()
        self._kill_proc()

    def shutdown(self):
        self._cancel.set()
        self._kill_proc(force=True)
        self._kill_aux()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=2.0)
        self._purge_temp()
        RunRegistry.clear(self.support_dir)

    def fetch_thumbnail(self, url: str, size: tuple[int, int] = (352, 198)):
        if not url:
            return None
        try:
            if url.startswith("//"):
                url = "https:" + url
            headers = {"User-Agent": UA}
            host = urllib.parse.urlsplit(url).netloc.lower()
            if "hdslb" in host or "bilibili" in host:
                headers["Referer"] = "https://www.bilibili.com/"
            req = urllib.request.Request(url, headers=headers)
            data = urllib.request.urlopen(req, timeout=12).read()
            raw = self.thumb_dir / f"thumb-{uuid.uuid4().hex[:8]}"
            raw.write_bytes(data)
            out = raw.with_suffix(".png")
            cmd = [
                str(self.ffmpeg), "-hide_banner", "-loglevel", "error",
                "-i", str(raw),
                "-vf", f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase,"
                       f"crop={size[0]}:{size[1]}",
                "-frames:v", "1", "-y", str(out),
            ]
            proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **plat.popen_kwargs(),
            )
            with self._proc_lock:
                self._aux.add(proc)
            RunRegistry.add_child(self.support_dir, proc.pid, self.ffmpeg)
            plat.assign_process(proc)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                plat.terminate_process(proc, force=True)
            finally:
                with self._proc_lock:
                    self._aux.discard(proc)
                RunRegistry.remove_child(self.support_dir, proc.pid)
            raw.unlink(missing_ok=True)
            return str(out) if out.exists() else None
        except Exception:
            return None

    # ---------------------------------------------------------------- 线程管理
    def _launch(self, fn, *args):
        if self.busy:
            return
        self._cancel.clear()
        self._op += 1
        op = self._op

        def runner():
            try:
                fn(op, *args)
            except (Cancelled, DownloadCancelled):
                self._emit(op, "cancelled")
            except EngineError as e:
                self._emit(op, "error", message=e.message, detail=e.detail)
            except Exception as e:  # noqa: BLE001
                self._emit(op, "error", message=friendly_error(str(e)), detail=str(e))
            finally:
                self._proc = None

        self._thread = threading.Thread(target=runner, daemon=True, name="engine")
        self._thread.start()

    def _emit(self, op: int, kind: str, **data):
        self.events.put((op, kind, data))

    def _check(self):
        if self._cancel.is_set():
            raise Cancelled()

    # ---------------------------------------------------------------- yt-dlp
    def _common_opts(self, url: str) -> dict:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "ffmpeg_location": str(self.bin_dir),
            "cachedir": str(self.support_dir / "cache"),
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 25,
            "concurrent_fragment_downloads": 4,
        }
        # B 站分P必须是 playlist；其他站点避免误展开播放列表
        opts["noplaylist"] = not is_bilibili(url)
        if self.cookiefile and self.cookiefile.exists():
            opts["cookiefile"] = str(self.cookiefile)
        return opts

    def _parse_worker(self, op: int, url: str):
        self._emit(op, "status", text="正在向站点请求视频信息…")
        original = url
        resolved = resolve_short_url(url) if is_bilibili(url) else url
        requested_p = url_part_index(resolved)
        extract_url = strip_part_param(resolved) if is_bilibili(resolved) else resolved
        try:
            with yt_dlp.YoutubeDL(self._common_opts(extract_url)) as ydl:
                info = ydl.extract_info(extract_url, download=False)
        except Exception as e:  # noqa: BLE001
            raise EngineError(friendly_error(str(e)), str(e))
        self._check()

        if not info:
            raise EngineError("没有解析到视频信息。")

        self.parts = []
        self.part_total = 1
        self.part_index = 0
        self.base_url = info.get("webpage_url") or extract_url
        self.site = "bilibili" if is_bilibili(resolved) else "youtube"
        playlist_thumb = info.get("thumbnail")

        if info.get("_type") == "playlist":
            entries = [e for e in (info.get("entries") or []) if e and e.get("formats")]
            if not entries:
                first = (info.get("entries") or [None])[0]
                entry_url = (first or {}).get("webpage_url") or (first or {}).get("url")
                if not entry_url:
                    raise EngineError("该链接是合集/播放列表，但未找到可下载的视频。")
                with yt_dlp.YoutubeDL(self._common_opts(entry_url)) as ydl:
                    info = ydl.extract_info(entry_url, download=False)
            else:
                base_title = info.get("title") or ""
                self.parts = [self._part_entry(e, i, base_title) for i, e in enumerate(entries)]
                self.part_total = len(self.parts)
                idx = min(max(requested_p - 1, 0), self.part_total - 1)
                self.part_index = idx
                info = entries[idx]
                self.active_url = info.get("webpage_url") or self._build_part_url(self.base_url, idx)
                if not info.get("thumbnail") and playlist_thumb:
                    info = dict(info, thumbnail=playlist_thumb)

        if not self.active_url:
            self.active_url = info.get("webpage_url") or original

        self.info = info
        self.title = info.get("title") or info.get("fulltitle") or "未命名视频"
        self.duration = int(info.get("duration") or 0)
        self.combos = self._build_combos(info)
        if not self.combos:
            raise EngineError("这个视频没有可用的视频流（可能是直播或受保护内容）。")

        if self.part_total > 1:
            self._emit(op, "parts", parts=[p["label"] for p in self.parts],
                       index=self.part_index, total=self.part_total)
        self._emit(op, "status", text=f"解析完成 · 共 {len(self.combos)} 种清晰度/帧率组合")
        self._emit(op, "meta", **self._meta_payload(info))
        self._emit(op, "formats", combos=self.combos)

    def _part_entry(self, entry: dict, index: int, base_title: str = "") -> dict:
        title = entry.get("title") or f"P{index + 1}"
        short = title
        if base_title and base_title in short:
            short = short.replace(base_title, " ")
        short = re.sub(r"(?i)\bp\d{1,3}\b", " ", short)
        short = re.sub(r"\s+", " ", short).strip(" -—·_|:：")
        label = f"P{index + 1}" + (f" · {short}" if short else "")
        return {
            "index": index,
            "title": title,
            "label": label[:60],
            "webpage_url": entry.get("webpage_url") or entry.get("url"),
            "duration": entry.get("duration"),
            "thumbnail": entry.get("thumbnail"),
            "uploader": entry.get("uploader") or entry.get("channel"),
            "formats": entry.get("formats") or [],
            "id": entry.get("id"),
        }

    def _build_part_url(self, base: str, index: int) -> str:
        try:
            parts = urllib.parse.urlsplit(base)
            q = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != "p"]
            q.append(("p", str(index + 1)))
            return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path,
                                            urllib.parse.urlencode(q), parts.fragment))
        except Exception:
            return base

    def _meta_payload(self, info: dict) -> dict:
        thumb = info.get("thumbnail")
        if not thumb:
            thumbs = info.get("thumbnails") or []
            thumb = thumbs[-1].get("url") if thumbs else None
        if thumb and thumb.startswith("//"):
            thumb = "https:" + thumb
        if thumb and thumb.startswith("http://") and ("hdslb" in thumb or "bilibili" in thumb):
            thumb = "https://" + thumb[7:]
        height = normalize_height(info.get("height") or 0)
        if not height and self.combos:
            height = max(c["height"] for c in self.combos)
        return {
            "title": self.title,
            "uploader": info.get("uploader") or info.get("channel") or "",
            "duration": self.duration,
            "height": height,
            "thumb": thumb,
            "site": self.site,
            "part_index": self.part_index,
            "part_total": self.part_total,
        }

    def _build_combos(self, info: dict) -> list[dict]:
        formats = [f for f in (info.get("formats") or []) if f]
        duration = info.get("duration") or 0

        video_only, progressive = [], []
        for f in formats:
            if f.get("vcodec") in (None, "none"):
                continue
            if not f.get("height"):
                continue
            if f.get("protocol") not in (None, "http", "https"):
                continue
            (progressive if f.get("acodec") not in (None, "none") else video_only).append(f)

        sized = [f for f in video_only if f.get("filesize") or f.get("filesize_approx")]
        pool = sized or video_only or progressive
        if not pool:
            return []

        audios = [
            f for f in formats
            if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
        ]
        clean = [a for a in audios if "-drc" not in (a.get("format_id") or "")]
        audios = clean or audios

        def best_of(items):
            return max(items, key=lambda f: f.get("tbr") or f.get("abr") or 0) if items else None

        # 优先 m4a/AAC：体积合理、兼容性好；没有则取码率最高者
        m4a = [a for a in audios if (a.get("ext") or "") == "m4a"
               and "mp4a" in (a.get("acodec") or "")]
        pick_from = m4a or audios
        best_audio = best_of(pick_from)

        groups: dict[tuple, list[dict]] = {}
        for f in pool:
            h = f.get("height") or 0
            w = f.get("width") or 0
            disp_h = min(h, w) if w and h > w else h
            disp_h = normalize_height(disp_h)
            fps = int(round(f.get("fps") or 30))
            groups.setdefault((disp_h, fps), []).append(f)

        def score(f):
            codec = (f.get("vcodec") or "").split(".")[0].lower()
            factor = {"vp9": 1.0, "vp09": 1.0, "avc1": 0.98,
                      "av01": 0.94, "hev1": 0.86, "hvc1": 0.86}.get(codec, 0.9)
            return (f.get("tbr") or 0) * factor

        combos = []
        for (h, fps), items in groups.items():
            f = max(items, key=score)
            codec = (f.get("vcodec") or "").split(".")[0].lower()
            size = f.get("filesize") or f.get("filesize_approx")
            if not size and f.get("tbr") and duration:
                size = int(f["tbr"] * 1000 / 8 * duration)
            v_has_audio = f.get("acodec") not in (None, "none")
            audio = None if v_has_audio else best_audio
            vext = (f.get("ext") or "").lower()
            # 原格式模式：尽量让音频容器与视频一致（如 webm 视频配 webm/Opus 音频），
            # 这样可直接无损封装成 .webm；没有匹配音频时再退回通用音轨（混合封装为 .mkv）。
            if v_has_audio:
                raw_audio = None
            elif vext == "webm":
                same = [a for a in audios if (a.get("ext") or "").lower() in ("webm", "weba")]
                raw_audio = best_of(same) or audio
            else:
                raw_audio = audio
            if audio:
                a_size = audio.get("filesize") or audio.get("filesize_approx")
                if not a_size and audio.get("tbr") and duration:
                    a_size = int(audio["tbr"] * 1000 / 8 * duration)
                size = (size or 0) + (a_size or 0)
            audio_codec = ""
            if audio:
                audio_codec = audio.get("acodec") or ""
            elif v_has_audio:
                audio_codec = f.get("acodec") or ""
            combos.append({
                "height": h,
                "real_height": f.get("height") or h,
                "duration": duration,
                "fps": fps,
                "width": f.get("width") or 0,
                "codec": codec,
                "hdr": (f.get("dynamic_range") or "SDR") not in ("SDR",),
                "dynamic_range": f.get("dynamic_range") or "SDR",
                "size": size or 0,
                "vid": f.get("format_id"),
                "v_tbr": f.get("tbr") or 0,
                "vext": vext,
                "aid": (audio or {}).get("format_id"),
                "aext": (audio or {}).get("ext") or "",
                "a_codec": audio_codec,
                "a_tbr": (audio or {}).get("tbr") or 0,
                "a_channels": (audio or {}).get("audio_channels") or 2,
                "aid_raw": (raw_audio or {}).get("format_id"),
                "aext_raw": (raw_audio or {}).get("ext") or "",
                "a_codec_raw": (raw_audio or {}).get("acodec") or "",
                "has_audio": v_has_audio,
            })

        combos.sort(key=lambda c: (c["height"], c["fps"]), reverse=True)
        return combos

    # ---------------------------------------------------------------- 下载流程
    def _download_worker(self, op: int, combo: dict, out_dir: Path, mode: str = MODE_H265):
        mode = normalize_mode(mode)
        run_id = uuid.uuid4().hex[:10]
        run_dir = self.tmp_root / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        self._run_dir = run_dir
        files: dict[str, Path] = {}

        try:
            url = self.active_url
            self._emit(op, "status", text="正在获取最新媒体地址…", progress=0.01)
            try:
                with yt_dlp.YoutubeDL(self._common_opts(url)) as ydl:
                    raw = ydl.extract_info(url, download=False, process=False)
            except Exception as e:  # noqa: BLE001
                raise EngineError(friendly_error(str(e)), str(e))
            if not raw:
                raise EngineError("没有获取到可下载的媒体信息。")
            self._check()

            title = (raw or {}).get("title") or self.title
            duration = int((raw or {}).get("duration") or self.duration or 0)

            audio_id = ((combo.get("aid_raw") or combo.get("aid"))
                        if mode == MODE_ORIGINAL else combo.get("aid"))
            has_audio = bool(audio_id) or bool(combo.get("has_audio"))

            self._emit(op, "status", text="开始下载视频流…", progress=0.02)
            vpath = self._download_stream(
                op, raw, combo["vid"], run_dir, label="下载视频流",
                p0=0.02, p1=0.50 if has_audio else 0.65,
            )
            files["video"] = vpath
            self._check()

            if audio_id:
                self._emit(op, "status", text="开始下载音频流…", progress=0.50)
                apath = self._download_stream(
                    op, raw, audio_id, run_dir, label="下载音频流",
                    p0=0.50, p1=0.66,
                )
                files["audio"] = apath
            self._check()

            safe = sanitize_filename(title)
            part_tag = f"P{self.part_index + 1} " if self.part_total > 1 else ""
            base = f"{safe} [{part_tag}{combo['height']}p{combo['fps']} "
            out_dir.mkdir(parents=True, exist_ok=True)

            if mode == MODE_ORIGINAL:
                vext = (combo.get("vext") or vpath.suffix.lstrip(".")).lower()
                aext = apath.suffix.lstrip(".") if apath else ""
                ext = remux_container(vext, aext)
                name = f"{base}原格式].{ext}"
                temp_out = run_dir / f"remux.{ext}"
                self._emit(op, "phase",
                           text=f"正在无损封装原格式（{combo['height']}p{combo['fps']}，不重新编码）…")
                self._remux(op, files, temp_out, combo, duration, title, ext)
                self._check()
                self._emit(op, "status", text="正在校验输出文件…", progress=0.99)
                meta = probe_media(self.ffprobe, temp_out)
                if not meta or not meta.get("vcodec"):
                    raise EngineError("输出校验失败：文件没有可用的视频流。", str(meta))
                fmt = meta.get("format") or ""
                if ext == "mp4" and not fmt.startswith("mov"):
                    raise EngineError("输出校验失败：封装容器不是 MP4。", str(meta))
                if ext in ("mkv", "webm") and "matroska" not in fmt and "webm" not in fmt:
                    raise EngineError("输出校验失败：封装容器不是 WebM/Matroska。", str(meta))
                if has_audio and not meta.get("acodec"):
                    raise EngineError("输出校验失败：缺少音频流。", str(meta))
                summary = MODE_SUMMARY[mode]
            else:
                codec_name = "hevc" if mode == MODE_H265 else "h264"
                tag = "HEVC" if mode == MODE_H265 else "H.264"
                codec_label = "H.265" if mode == MODE_H265 else "H.264"
                name = f"{base}{tag}].mp4"
                temp_out = run_dir / "encoded.mp4"
                self._emit(op, "phase",
                           text=f"正在转码为 {codec_label}（{combo['height']}p{combo['fps']}）…")
                self._encode(op, files, temp_out, combo, duration, title, mode)
                self._check()
                self._emit(op, "status", text="正在校验输出文件…", progress=0.99)
                meta = probe_media(self.ffprobe, temp_out)
                if not meta or meta.get("vcodec") != codec_name:
                    raise EngineError(f"输出校验失败：文件不是 {codec_label} 编码。", str(meta))
                if not (meta.get("format") or "").startswith(("mov", "mp4")):
                    raise EngineError("输出校验失败：容器不是 mp4。", str(meta))
                if has_audio and not meta.get("acodec"):
                    raise EngineError("输出校验失败：缺少音频流。", str(meta))
                summary = MODE_SUMMARY[mode]

            output = unique_path(out_dir / name)
            shutil.move(str(temp_out), str(output))
            self._emit(
                op, "done",
                path=str(output), size=output.stat().st_size,
                duration=meta.get("duration") or duration,
                width=meta.get("width"), height=meta.get("height"),
                mode=mode, summary=summary,
                vcodec=meta.get("vcodec"), acodec=meta.get("acodec"),
            )
        except (Cancelled, DownloadCancelled):
            raise
        except EngineError:
            raise
        except Exception as e:  # noqa: BLE001
            raise EngineError(friendly_error(str(e)), str(e))
        finally:
            self._proc = None
            self._run_dir = None
            shutil.rmtree(run_dir, ignore_errors=True)

    def _download_stream(self, op, raw, fmt_id, run_dir: Path, label: str, p0: float, p1: float) -> Path:
        state = {"last": 0.0, "path": None}

        def hook(d):
            if self._cancel.is_set():
                raise DownloadCancelled("cancelled")
            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                got = d.get("downloaded_bytes") or 0
                frac = min(1.0, got / total) if total else 0
                now = time.time()
                if now - state["last"] > 0.12:
                    state["last"] = now
                    self._emit(
                        op, "progress", value=p0 + (p1 - p0) * frac, text=label,
                        got=got, total=total, speed=d.get("speed"), eta=d.get("eta"),
                    )
            elif status == "finished":
                state["path"] = d.get("filename")
                self._emit(op, "progress", value=p1, text=f"{label} 完成")

        opts = self._common_opts(self.active_url) | {
            "format": fmt_id,
            "paths": {"home": str(run_dir)},
            "outtmpl": "%(id)s.%(format_id)s.%(ext)s",
            "progress_hooks": [hook],
            "overwrites": True,
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.process_ie_result(copy.deepcopy(raw), download=True)
        except DownloadCancelled:
            raise
        except Exception as e:  # noqa: BLE001
            raise EngineError(friendly_error(f"{label}失败：{e}"), str(e))

        path = Path(state["path"]) if state["path"] else None
        if not path or not path.exists():
            candidates = sorted(
                [p for p in run_dir.iterdir() if p.is_file() and fmt_id in p.name],
                key=lambda p: p.stat().st_mtime,
            )
            path = candidates[-1] if candidates else None
        if not path or not path.exists():
            raise EngineError(f"{label}失败：没有生成文件。")
        return path

    @staticmethod
    def _source_audio_is_aac(combo: dict) -> bool:
        codec = (combo.get("a_codec") or "").lower()
        return codec.startswith("mp4a") or codec == "aac"

    def _encode(self, op, files: dict, output: Path, combo: dict, duration: int, title: str,
                mode: str = MODE_H265):
        """快速转码：只换视频编码（保持原分辨率/帧率），不做缩放，不指定码率目标。

        H.265：VideoToolbox(质量 60) / NVENC(constqp 24) → libx265 CRF 24 回退；
        H.264：VideoToolbox(质量 62) / NVENC(constqp 21) → libx264 CRF 21 回退。
        源音轨已是 AAC 时直接复制，否则转 AAC。
        """
        mode = normalize_mode(mode)
        vpath = files["video"]
        apath = files.get("audio")
        has_audio = bool(apath) or bool(combo.get("has_audio"))
        hdr = mode == MODE_H265 and bool(combo.get("hdr"))
        audio_kbps = 256 if (combo.get("a_channels") or 2) > 2 else 160
        copy_audio = has_audio and self._source_audio_is_aac(combo)

        cmd = [
            str(self.ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin",
            "-progress", "pipe:1", "-nostats", "-y",
            "-i", str(vpath),
        ]
        if apath:
            cmd += ["-i", str(apath)]
        cmd += ["-map", "0:v:0"]
        if apath:
            cmd += ["-map", "1:a:0"]
        elif has_audio:
            cmd += ["-map", "0:a:0?"]

        color = ["-color_primaries", "bt2020", "-color_trc", "smpte2084",
                 "-colorspace", "bt2020nc"] if hdr \
            else ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
        pix = "p010le" if hdr else "yuv420p"
        level = "H.265" if mode == MODE_H265 else "H.264"

        def build(codec: str) -> list[str]:
            c = list(cmd)
            if mode == MODE_H265:
                if codec == "libx265":
                    params = "log-level=error"
                    if hdr:
                        params += ":hdr-opt=1:repeat-headers=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc"
                    c += [
                        "-c:v", "libx265", "-preset", "fast", "-crf", "24",
                        "-profile:v", "main10" if hdr else "main",
                        "-x265-params", params,
                    ]
                elif codec == "hevc_nvenc":
                    c += [
                        "-c:v", "hevc_nvenc", "-preset", "p4", "-tune", "hq",
                        "-rc", "constqp", "-qp", "24",
                        "-profile:v", "main10" if hdr else "main",
                        "-spatial-aq", "1",
                    ]
                else:  # hevc_videotoolbox
                    c += [
                        "-c:v", "hevc_videotoolbox", "-allow_sw", "1", "-q:v", "60",
                        "-profile:v", "main10" if hdr else "main",
                    ]
                tag = "hvc1"
            else:
                if codec == "libx264":
                    c += [
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                        "-profile:v", "high",
                    ]
                elif codec == "h264_nvenc":
                    c += [
                        "-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq",
                        "-rc", "constqp", "-qp", "21",
                        "-profile:v", "high",
                    ]
                else:  # h264_videotoolbox
                    c += [
                        "-c:v", "h264_videotoolbox", "-allow_sw", "1", "-q:v", "62",
                        "-profile:v", "high",
                    ]
                tag = "avc1"
            c += ["-pix_fmt", pix, *color, "-fps_mode", "passthrough", "-tag:v", tag]
            if has_audio:
                if copy_audio:
                    c += ["-c:a", "copy"]
                else:
                    c += ["-c:a", "aac", "-b:a", f"{audio_kbps}k"]
            c += [
                "-movflags", "+faststart",
                "-metadata", f"title={title[:200]}",
                "-f", "mp4", str(output),
            ]
            return c

        if mode == MODE_H265:
            attempts = [("hevc_nvenc", "NVIDIA 硬件加速"), ("libx265", "软件编码")] if plat.IS_WIN \
                else [("hevc_videotoolbox", "硬件加速"), ("libx265", "软件编码")]
        else:
            attempts = [("h264_nvenc", "NVIDIA 硬件加速"), ("libx264", "软件编码")] if plat.IS_WIN \
                else [("h264_videotoolbox", "硬件加速"), ("libx264", "软件编码")]
        last_error: EngineError | None = None
        for i, (codec, label) in enumerate(attempts):
            try:
                self._run_ffmpeg(op, build(codec), duration, 0.66, 0.985,
                                 f"转码 {level} · {label}", last_error)
                return
            except EngineError as e:
                if self._cancel.is_set():
                    raise
                last_error = e
                if i < len(attempts) - 1:
                    nxt = "软件编码" if codec not in ("libx265", "libx264") else "备用方案"
                    self._emit(op, "status", text=f"{label}不可用，正在尝试{nxt}…")
        if last_error:
            raise last_error

    def _remux(self, op, files: dict, output: Path, combo: dict, duration: int, title: str, ext: str):
        """原格式模式：视频/音频流直接 copy，仅换封装容器，不重新编码。"""
        vpath = files["video"]
        apath = files.get("audio")
        has_audio = bool(apath) or bool(combo.get("has_audio"))
        cmd = [
            str(self.ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin",
            "-progress", "pipe:1", "-nostats", "-y",
            "-i", str(vpath),
        ]
        if apath:
            cmd += ["-i", str(apath)]
        cmd += ["-map", "0:v:0"]
        if apath:
            cmd += ["-map", "1:a:0"]
        elif has_audio:
            cmd += ["-map", "0:a:0?"]
        cmd += ["-c", "copy"]
        if ext == "mp4":
            if (combo.get("codec") or "").lower() in ("hev1", "hvc1", "hevc"):
                cmd += ["-tag:v", "hvc1"]
            cmd += ["-movflags", "+faststart"]
            mux = "mp4"
        elif ext == "webm":
            mux = "webm"
        else:
            mux = "matroska"
        cmd += ["-metadata", f"title={title[:200]}", "-f", mux, str(output)]
        self._run_ffmpeg(op, cmd, duration, 0.66, 0.985, "无损封装（不转码）")

    def _run_ffmpeg(self, op, cmd: list[str], duration: int, p0: float, p1: float, label: str,
                    prev_error: EngineError | None = None):
        log_path = (self._run_dir or self.tmp_root) / "ffmpeg.log"
        with open(log_path, "wb") as err:
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL,
                    bufsize=1, text=True, **plat.popen_kwargs(),
                )
            except Exception as e:  # noqa: BLE001
                raise EngineError(f"无法启动 ffmpeg：{e}", str(e))
            with self._proc_lock:
                self._proc = proc
            plat.assign_process(proc)
            RunRegistry.add_child(self.support_dir, proc.pid, self.ffmpeg)

            last = 0.0
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if self._cancel.is_set():
                        self._kill_proc()
                        raise Cancelled()
                    line = line.strip()
                    if not line or "=" not in line:
                        continue
                    key, _, val = line.partition("=")
                    if key in ("out_time_us", "out_time_ms"):
                        try:
                            sec = int(val) / 1_000_000
                        except ValueError:
                            continue
                        if duration:
                            frac = max(0.0, min(1.0, sec / duration))
                            now = time.time()
                            if now - last > 0.15:
                                last = now
                                self._emit(op, "progress", value=p0 + (p1 - p0) * frac,
                                           text=label, encode=True)
                    elif key == "progress" and val == "end":
                        self._emit(op, "progress", value=p1, text=f"{label} 完成")
                code = proc.wait()
            finally:
                with self._proc_lock:
                    if self._proc is proc:
                        self._proc = None
                RunRegistry.remove_child(self.support_dir, proc.pid)

            if self._cancel.is_set():
                raise Cancelled()
            if code != 0:
                tail = read_tail(log_path)
                msg = "转码失败。"
                if prev_error:
                    msg = "硬件与软件编码均失败，请查看详情。"
                raise EngineError(msg, tail or f"ffmpeg exited with {code}")

    def _kill_proc(self, force: bool = False):
        with self._proc_lock:
            proc = self._proc
        if not proc:
            return
        plat.terminate_process(proc, force=force)

    def _kill_aux(self):
        with self._proc_lock:
            procs = list(self._aux)
            self._aux.clear()
        for proc in procs:
            plat.terminate_process(proc, force=True)

    def _purge_temp(self):
        shutil.rmtree(self.tmp_root, ignore_errors=True)
        self.tmp_root.mkdir(parents=True, exist_ok=True)


# -------------------------------------------------------------------- 进程登记
class RunRegistry:
    """把派生的 ffmpeg pid 写盘，异常退出后下次启动可精确清理。"""

    _lock = threading.Lock()

    @staticmethod
    def _file(support: Path) -> Path:
        return support / "run.json"

    @staticmethod
    def _read(support: Path) -> dict:
        try:
            return json.loads(RunRegistry._file(support).read_text("utf-8"))
        except Exception:
            return {}

    @staticmethod
    def _write(support: Path, data: dict):
        path = RunRegistry._file(support)
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            os.replace(tmp, path)
        except Exception:
            pass

    @staticmethod
    def add_child(support: Path, pid: int, exe: Path | str | None = None):
        with RunRegistry._lock:
            RunRegistry._add_child(support, pid, exe)

    @staticmethod
    def _add_child(support: Path, pid: int, exe):
        data = RunRegistry._read(support)
        children = [c for c in (data.get("children") or []) if _child_pid(c) != pid]
        children.append({"pid": pid, "exe": str(exe or "")})
        data["children"] = children
        data["pid"] = os.getpid()
        RunRegistry._write(support, data)

    @staticmethod
    def remove_child(support: Path, pid: int):
        with RunRegistry._lock:
            RunRegistry._remove_child(support, pid)

    @staticmethod
    def _remove_child(support: Path, pid: int):
        data = RunRegistry._read(support)
        children = [c for c in (data.get("children") or []) if _child_pid(c) != pid]
        data["children"] = children
        RunRegistry._write(support, data)

    @staticmethod
    def clear(support: Path):
        with RunRegistry._lock:
            try:
                RunRegistry._file(support).unlink(missing_ok=True)
            except Exception:
                pass

    @staticmethod
    def cleanup_stale(support: Path):
        """杀掉上次异常退出残留的 ffmpeg，并清空临时目录。"""
        with RunRegistry._lock:
            RunRegistry._cleanup_stale(support)

    @staticmethod
    def _cleanup_stale(support: Path):
        data = RunRegistry._read(support)
        for child in data.get("children") or []:
            pid = _child_pid(child)
            exe = child.get("exe") if isinstance(child, dict) else ""
            if not pid or not exe:
                continue
            current = plat.pid_executable(pid)
            if not current:
                continue
            if os.path.normcase(os.path.realpath(current)) != os.path.normcase(os.path.realpath(exe)):
                continue  # PID 已被系统复用，绝不能误杀
            plat.terminate_pid(pid)
        try:
            RunRegistry._file(support).unlink(missing_ok=True)
        except Exception:
            pass
        tmp = support / "tmp"
        if tmp.exists():
            for child in tmp.iterdir():
                shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)


# -------------------------------------------------------------------- 辅助
def _child_pid(child) -> int:
    if isinstance(child, dict):
        try:
            return int(child.get("pid") or 0)
        except Exception:
            return 0
    try:
        return int(child)
    except Exception:
        return 0


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    i = 2
    while True:
        cand = path.with_name(f"{stem} ({i}){suffix}")
        if not cand.exists():
            return cand
        i += 1


def read_tail(path: Path, lines: int = 12) -> str:
    try:
        text = path.read_text("utf-8", errors="replace").strip()
        return "\n".join(text.splitlines()[-lines:])
    except Exception:
        return ""


def probe_media(ffprobe: Path, path: Path) -> dict | None:
    try:
        out = subprocess.run(
            [str(ffprobe), "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60,
            creationflags=0x08000000 if plat.IS_WIN else 0,
        )
        if out.returncode != 0:
            return None
        data = json.loads(out.stdout or "{}")
        streams = data.get("streams") or []
        video = next((s for s in streams if s.get("codec_type") == "video"), {})
        audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
        fmt = data.get("format") or {}
        return {
            "vcodec": video.get("codec_name"),
            "vtag": video.get("codec_tag_string"),
            "acodec": audio.get("codec_name"),
            "width": video.get("width"),
            "height": video.get("height"),
            "duration": float(fmt.get("duration") or 0),
            "format": fmt.get("format_name") or "",
            "size": int(fmt.get("size") or 0),
        }
    except Exception:
        return None
