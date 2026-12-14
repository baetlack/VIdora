import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from http.cookiejar import MozillaCookieJar
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

if not getattr(sys, "frozen", False):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

from vidora_download import (
    NAMING_FIELDS, NAMING_TOKEN, download, media_naming_fields, naming_path, read_json, safe_name, save_json,
)


STATE_PATH = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "VIdora" / "state.json"
CONTENT_TYPES = ("视频", "音频", "字幕", "封面", "弹幕")


def command(cookies, url=None, browser=None):
    if getattr(sys, "frozen", False):
        args = [sys.executable, "--vidora-yt-dlp"]
    else:
        args = [sys.executable, "-m", "yt_dlp"]
    args += ["--ignore-config", "--encoding", "utf-8", "--no-color", "--socket-timeout", "20"]
    if browser and url and is_youtube_url(url):
        args += ["--cookies-from-browser", browser]
    elif cookies:
        args += ["--cookies", cookies]
    if url and is_youtube_url(url):
        node = shutil.which("node")
        if node:
            args += ["--js-runtimes", f"node:{node}"]
    return args


@contextmanager
def cookie_snapshot(path):
    if not path:
        yield ""
        return
    with TemporaryDirectory(prefix="vidora-cookies-") as temporary:
        copy = Path(temporary) / "cookies.txt"
        shutil.copyfile(path, copy)
        yield str(copy)


def name_parts(items, playlist_title):
    unnamed = []
    for item in items:
        if item.get("title"):
            continue
        url = urlsplit(item["_vidora_url"])
        video = re.fullmatch(r"/video/(BV[0-9A-Za-z]+)/*", url.path)
        part = parse_qs(url.query).get("p", [""])[0]
        if url.hostname == "www.bilibili.com" and video and part.isascii() and part.isdecimal():
            unnamed.append((item, video[1], int(part)))

    # A multi-part upload exposes all part names in one response.
    if not unnamed:
        return
    video_id = unnamed[0][1]
    names = {}
    try:
        request = Request(
            "https://api.bilibili.com/x/player/pagelist?" + urlencode({"bvid": video_id}),
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"},
        )
        with urlopen(request, timeout=4) as response:
            names = {part["page"]: part["part"] for part in json.load(response).get("data") or []}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    for item, bvid, number in unnamed:
        name = names.get(number) if bvid == video_id else None
        item["title"] = f"P{number:02d} · {name or playlist_title or bvid}"


def enrich_bangumi(items, playlist, source_url):
    kind = playlist.get("extractor_key")
    if kind not in ("BiliBiliBangumiSeason", "BiliBiliBangumiMedia"):
        return

    def fetch(endpoint, **params):
        request = Request(
            f"https://api.bilibili.com/{endpoint}?" + urlencode(params),
            headers={"User-Agent": "Mozilla/5.0", "Referer": source_url},
        )
        try:
            with urlopen(request, timeout=5) as response:
                result = json.load(response).get("result")
            return result if isinstance(result, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    if kind == "BiliBiliBangumiMedia":
        episode_id = next((str(item["id"]) for item in items
                           if re.fullmatch(r"[0-9]+", str(item.get("id") or ""))), None)
        if not episode_id:
            return
        # yt-dlp puts the media ID, rather than the season ID, in this playlist.
        details = fetch("pgc/view/web/season", ep_id=episode_id)
        season_id = str(details.get("season_id") or "")
    else:
        season_id = str(playlist.get("id") or "")
        if not re.fullmatch(r"[0-9]+", season_id):
            return
        details = fetch("pgc/view/web/season", season_id=season_id)

    payloads = []
    if re.fullmatch(r"[0-9]+", season_id):
        payloads.append(fetch("pgc/web/season/section", season_id=season_id))
    payloads.append(details)
    series_cover = next((data["cover"] for data in reversed(payloads) if data.get("cover")), None)
    by_id = {}
    extra_sections = {}
    for result in payloads:
        main = (result.get("main_section") or {}).get("episodes") or result.get("episodes") or []
        by_id.update({str(episode.get("id")): episode for episode in main})
        current_sections = {}
        for section in result.get("section") or []:
            title = section.get("title") or "附加内容"
            if section.get("episodes"):
                current_sections.setdefault(title, []).extend(section["episodes"])
        # The page's season detail takes precedence for sections it publishes.
        extra_sections.update(current_sections)

    def label(episode, main_episode=False):
        number = str(episode.get("title") or "").strip()
        title = str(episode.get("long_title") or "").strip()
        if main_episode and number.isascii() and number.isdecimal():
            number = f"第 {number} 话"
        return " · ".join(dict.fromkeys(part for part in (number, title) if part))

    for item in items:
        item["_browse_section"] = "正片"
        episode = by_id.get(str(item.get("id")))
        if episode:
            item["_episode_cover"] = episode.get("cover")
            item["title"] = label(episode, main_episode=True) or item.get("title")

    for section_name, episodes in extra_sections.items():
        seen_ids = set()
        seen_urls = set()
        index = 0
        for episode in episodes:
            episode_id = str(episode.get("id") or "")
            video_url = episode.get("share_url") or episode.get("link") or ""
            if not is_bili_url(video_url):
                bvid = str(episode.get("bvid") or "")
                if re.fullmatch(r"BV[0-9A-Za-z]+", bvid):
                    video_url = f"https://www.bilibili.com/video/{bvid}"
                elif episode_id.isascii() and episode_id.isdecimal():
                    video_url = f"https://www.bilibili.com/bangumi/play/ep{episode_id}"
                else:
                    continue
            if (episode_id and episode_id in seen_ids) or video_url in seen_urls:
                continue
            seen_ids.add(episode_id)
            seen_urls.add(video_url)
            index += 1
            items.append({"id": episode_id, "_vidora_url": video_url, "_section": section_name,
                          "_original_index": index, "_episode_cover": episode.get("cover"), "title": label(episode) or f"条目 {index}"})
    for item in items:
        item["_series_cover"] = series_cover


def name_collection(items, playlist, source_url):
    kind = playlist.get("extractor_key")
    match = re.fullmatch(r"(\d+)_(\d+)", str(playlist.get("id") or ""))
    if not match or kind not in ("BilibiliCollectionList", "BilibiliSeriesList"):
        return
    missing = {}
    for item in items:
        video = re.fullmatch(r"/video/(BV[0-9A-Za-z]+)/?", urlsplit(item["_vidora_url"]).path)
        if video and not item.get("title"):
            missing[video[1]] = item
    if not missing:
        return
    mid, sid = match.groups()
    if kind == "BilibiliCollectionList":
        endpoint = "x/polymer/web-space/seasons_archives_list"
        params = {"mid": mid, "season_id": sid, "page_size": 30}
        page_key = "page_num"
    else:
        endpoint = "x/series/archives"
        params = {"mid": mid, "series_id": sid, "ps": 30}
        page_key = "pn"

    page = 1
    while missing:
        params[page_key] = page
        request = Request("https://api.bilibili.com/" + endpoint + "?" + urlencode(params),
                          headers={"User-Agent": "Mozilla/5.0", "Referer": source_url})
        try:
            with urlopen(request, timeout=5) as response:
                data = json.load(response)["data"]
            archives = data["archives"]
            paging = data["page"]
            size = paging.get("page_size") or paging["size"]
            total = paging["total"]
        except (OSError, ValueError, KeyError, TypeError):
            return
        for archive in archives:
            bvid, title = archive.get("bvid"), archive.get("title")
            if title and bvid in missing:
                missing.pop(bvid)["title"] = title
        if not archives or page * size >= total:
            break
        page += 1


def is_bili_url(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return parsed.scheme in ("http", "https") and parsed.username is None and (
            host in ("b23.tv", "bilibili.com") or host.endswith(".bilibili.com")
        )
    except ValueError:
        return False


def is_youtube_url(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return parsed.scheme in ("http", "https") and parsed.username is None and (
            host in ("youtu.be", "youtube.com") or host.endswith(".youtube.com")
        )
    except ValueError:
        return False


def extract_links(text, *, youtube=False):
    candidates = re.findall(r"""https?://[^\s<>"'，。；！？、（）【】《》]+""", text, re.IGNORECASE)
    links = (value.rstrip(".,;!?)］]}") for value in candidates)
    return list(dict.fromkeys(url for url in links if is_bili_url(url) or (youtube and is_youtube_url(url))))


def probe(url, cookies, details=False, *, browser=None):
    youtube = is_youtube_url(url)
    if not (is_bili_url(url) or youtube):
        raise ValueError("请输入完整的 B 站或 YouTube 链接。")
    options = ["--no-playlist"] if details else ["--yes-playlist", "--flat-playlist"]
    with cookie_snapshot(cookies) as snapshot:
        result = subprocess.run(
            command(snapshot, url, browser) + options + (["--list-subs"] if details else []) + ["--dump-single-json", "--", url],
            timeout=90,
            capture_output=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "yt-dlp 解析失败")
    data = json.loads(result.stdout.strip().splitlines()[-1])
    entries = data.get("entries") if "entries" in data else [data]
    items = []
    for original_index, item in enumerate(entries or [], 1):
        if item and (item.get("formats") or not details):
            item_url = item.get("webpage_url") or item.get("url") or (url if "entries" not in data else None)
            if youtube and "entries" in data and not is_youtube_url(item_url or ""):
                video_id = str(item.get("id") or "")
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    item_url = f"https://www.youtube.com/watch?v={video_id}"
            if not item_url or urlsplit(item_url).scheme not in ("http", "https"):
                continue
            item["_vidora_url"] = item_url
            if "entries" in data:
                item["_original_index"] = original_index
            items.append(item)
    if not items:
        raise RuntimeError("没有找到可用的视频条目或格式。")
    if not details:
        if "entries" not in data:
            part = parse_qs(urlsplit(items[0]["_vidora_url"]).query).get("p", [""])[0]
            title = items[0].get("title") or ""
            if part.isascii() and part.isdecimal():
                number = int(part)
                group, separator, part_name = title.rpartition(f" p{number:02d} ")
                if separator and group:
                    items[0]["_group"] = group
                    items[0]["_stem"] = f"P{number:03d} - {part_name or group}"
        name_parts(items, data.get("title"))
        if "entries" in data:
            name_collection(items, data, url)
            enrich_bangumi(items, data, url)
            group = data.get("title") or data.get("id") or "合集"
            for index, item in enumerate(items, 1):
                part = parse_qs(urlsplit(item["_vidora_url"]).query).get("p", [""])[0]
                number = item.get("playlist_index") or item.get("_original_index") or index
                title = item.get("title") or item.get("id") or "视频"
                if part.isascii() and part.isdecimal() and title.startswith(f"P{int(part):02d} · "):
                    number = int(part)
                    title = title.split(" · ", 1)[1]
                    number = f"P{number:03d}"
                else:
                    number = f"{number:03d}"
                item["_group"] = group
                section = item.get("_section")
                item["_stem"] = f"{section} - {number} - {title}" if section else f"{number} - {title}"
                item["_number"] = number
                if str(number).startswith("P"):
                    item["_part_title"] = title
                    item["_video_title"] = group
    return items


def tracks(item, video):
    key = "vcodec" if video else "acodec"
    return [f for f in reversed(item.get("formats") or []) if f.get("format_id")
            and f.get(key) not in (None, "none")
            and (video or f.get("vcodec") == "none")]


def describe(f):
    size = f.get("filesize") or f.get("filesize_approx")
    return " · ".join(str(value) for value in (
        f["format_id"], f.get("format_note"), f.get("resolution"),
        f'{f["fps"]} fps' if f.get("fps") else None,
        f.get("ext"), f.get("vcodec"), f.get("acodec"),
        f'{f["tbr"]:g} kb/s' if f.get("tbr") else None,
        f'{"约 " if not f.get("filesize") else ""}{size / 1048576:.1f} MiB' if size else None,
    ) if value and value != "none")


@dataclass(frozen=True)
class Job:
    title: str
    url: str
    selector: str
    folder: str
    cookies: str
    contents: tuple[str, ...]
    language: str
    stem: str
    naming_template: str = ""
    naming_fields: dict | None = None
    episode_cover: str | None = None
    browser_cookies: str | None = None


class App:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.state = read_json(STATE_PATH, {})
        self.naming_template = self.state.get("naming_template", "")
        self.active_jobs = set()
        self.processes = set()
        self.process_lock = threading.Lock()
        self.closing = False
        self.checking_update = False
        self.job_status = {}
        self.job_files = {}
        self.run_keys = set()
        self.updating = False
        self.available_update = None
        self.recent_folders = self.state.get("folders", [])[:5]
        self.parallel = tk.StringVar(value=str(self.state.get("parallel", 1)))
        self.shutdown_after = tk.BooleanVar(value=False)
        self.content = {kind: tk.BooleanVar(value=kind in ("视频", "音频")) for kind in CONTENT_TYPES}
        self.language = tk.StringVar(value="中文")
        self.items, self.jobs, self.failures = [], {}, {}
        self.visible_items = []
        self.section = tk.StringVar()
        root.title("VIdora · B 站下载器")
        width = min(1120, max(840, root.winfo_screenwidth() - 80))
        height = min(800, max(620, root.winfo_screenheight() - 100))
        root.geometry(f"{width}x{height}")
        root.minsize(840, 620)
        self.configure_styles()

        panel = ttk.Frame(root, style="Page.TFrame", padding=(20, 14, 20, 10))
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=3, minsize=230)
        panel.rowconfigure(3, weight=2, minsize=110)

        header = ttk.Frame(panel, style="Page.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(header, text="VIdora", style="Brand.TLabel").pack(side="left")
        ttk.Label(header, text="B 站下载器", style="PageMuted.TLabel").pack(side="left", padx=14)
        self.update_label = tk.StringVar(value=f"yt-dlp {version('yt-dlp')}")
        ttk.Button(header, text="设置", command=self.open_settings).pack(side="right")

        self.parse_queue = queue.Queue()
        self.parsing = set()
        self.parsed = set()
        self.listed_urls = set()
        self.parse_errors = {}
        self.clipboard_text = None
        self.auto_clipboard = tk.BooleanVar(value=self.state.get("auto_clipboard", True))
        self.status = tk.StringVar(value="粘贴 B 站链接开始")
        source = ttk.Frame(panel, style="Card.TFrame", padding=(12, 8))
        source.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        source.columnconfigure(0, weight=1)
        ttk.Label(source, text="视频链接", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 5))
        self.links = tk.Text(source, height=2, wrap="word", font=("Segoe UI", 10),
                             relief="flat", padx=8, pady=5, bg="#f7f9fc", fg="#19283a",
                             insertbackground="#19283a", highlightthickness=1,
                             highlightbackground="#d5dfec", highlightcolor="#315ad8")
        self.links.grid(row=1, column=0, sticky="ew")
        ttk.Button(source, text="批量解析", command=self.inspect,
                   style="Primary.TButton").grid(row=1, column=1, sticky="ns", padx=(10, 0))
        self.parse_errors_button = ttk.Button(source, text="查看解析失败",
                                              command=self.show_parse_errors, state="disabled")
        self.parse_errors_button.grid(row=2, column=1, sticky="e", pady=(4, 0))
        self.links.bind("<Control-Return>", lambda _: (self.inspect(), "break")[1])

        default_folder = Path(__file__).resolve().parent / "Downloads"
        self.folder = tk.StringVar(value=self.recent_folders[0] if self.recent_folders else str(default_folder))
        self.cookies = tk.StringVar(value=self.state.get("bilibili_cookies", ""))
        self.format_batch_remaining = 0
        self.format_batch_failed = 0

        workspace = ttk.Frame(panel, style="Page.TFrame")
        workspace.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        workspace.columnconfigure(0, weight=1, minsize=270)
        workspace.columnconfigure(1, weight=1, minsize=370)
        workspace.rowconfigure(0, weight=1)

        media = ttk.Frame(workspace, style="Card.TFrame", padding=(12, 8))
        media.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        media.rowconfigure(1, weight=1, minsize=48)
        media.columnconfigure(0, weight=1)
        media_header = ttk.Frame(media, style="Card.TFrame")
        media_header.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        ttk.Label(media_header, text="视频与分 P", style="Section.TLabel").pack(side="left")
        self.section_strip = tk.Canvas(media_header, width=1, height=33, bg="#ffffff", highlightthickness=0)
        self.section_tabs = ttk.Frame(self.section_strip, style="Card.TFrame")
        self.section_strip.create_window(0, 0, window=self.section_tabs, anchor="nw")
        self.section_tabs.bind("<Configure>", lambda _: self.section_strip.configure(
            scrollregion=self.section_strip.bbox("all")))
        self.section_buttons = {}

        list_frame = ttk.Frame(media, style="Card.TFrame")
        list_frame.grid(row=1, column=0, sticky="nsew")
        self.entries = tk.Listbox(list_frame, selectmode="extended", exportselection=False, height=3,
                                  font=("Segoe UI", 10), relief="flat", highlightthickness=1,
                                  highlightbackground="#d5dfec", highlightcolor="#315ad8",
                                  bg="#f7f9fc", fg="#19283a", selectbackground="#dce7ff", selectforeground="#162955")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.entries.yview)
        self.entries.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.entries.pack(side="left", fill="both", expand=True)
        self.entries.bind("<<ListboxSelect>>", self.show_formats)
        media_footer = ttk.Frame(media, style="Card.TFrame")
        media_footer.grid(row=2, column=0, sticky="ew", pady=(5, 0))
        ttk.Label(media_footer, text="Ctrl / Shift 多选", style="CardMuted.TLabel").pack(side="left")
        ttk.Button(media_footer, text="全选", command=self.select_all).pack(side="right")
        self.section_menu = tk.Menu(media_header, tearoff=False)
        self.section_icon = tk.PhotoImage(master=root, width=22, height=16)
        ink = "#455974"
        for y in (3, 7, 11):
            self.section_icon.put(ink, to=(2, y, 12, y + 2))
        self.section_icon.put(ink, to=(16, 4, 18, 13))
        for row in range(3):
            self.section_icon.put(ink, to=(16 - row, 2 + row, 18 + row, 3 + row))
        self.section_more = ttk.Button(media_header, image=self.section_icon,
                                       command=self.open_section_menu)


        options = ttk.Frame(workspace, style="Card.TFrame", padding=(12, 8))
        options.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        options.columnconfigure(1, weight=1)
        ttk.Label(options, text="下载选项", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.detail_button = ttk.Button(options, text="查询音视频格式", command=self.inspect_formats)
        self.detail_button.grid(row=0, column=1, columnspan=2, sticky="e")
        self.video = ttk.Combobox(options, state="readonly", width=24)
        self.audio = ttk.Combobox(options, state="readonly", width=24)
        for row, label, widget in ((1, "视频格式", self.video), (2, "音频格式", self.audio)):
            ttk.Label(options, text=label, style="Card.TLabel").grid(row=row, column=0, sticky="w", padx=(0, 9))
            widget.grid(row=row, column=1, columnspan=2, sticky="ew", pady=2)
        content_row = ttk.Frame(options, style="Card.TFrame")
        content_row.grid(row=3, column=0, columnspan=3, sticky="w", pady=(3, 1))
        for kind, enabled in self.content.items():
            ttk.Checkbutton(content_row, text=kind, variable=enabled,
                            style="Card.TCheckbutton").pack(side="left", padx=(0, 5))
        ttk.Label(options, text="字幕语言", style="Card.TLabel").grid(row=4, column=0, sticky="w")
        self.language_field = ttk.Combobox(options, textvariable=self.language, state="readonly",
                                           values=("中文", "全部可用字幕"), width=16)
        self.language_field.grid(row=4, column=1, columnspan=2, sticky="ew", pady=2)
        ttk.Label(options, text="保存目录", style="Card.TLabel").grid(row=5, column=0, sticky="w")
        self.folder_field = ttk.Combobox(options, textvariable=self.folder, values=self.recent_folders, width=20)
        self.folder_field.grid(row=5, column=1, sticky="ew", pady=2)
        self.folder_field.bind("<<ComboboxSelected>>", self.select_folder)
        ttk.Button(options, text="文件命名", command=self.open_naming).grid(
            row=5, column=2, sticky="e", padx=(6, 0))
        ttk.Button(options, text="选择", command=self.choose_folder).grid(row=5, column=2, padx=(6, 0))
        ttk.Button(options, text="加入下载队列", command=self.enqueue, style="Primary.TButton").grid(
            row=6, column=1, columnspan=2, sticky="e", pady=(4, 0))
        self.show_formats()

        queue_panel = ttk.Frame(panel, style="Card.TFrame", padding=(12, 7))
        queue_panel.grid(row=3, column=0, sticky="nsew")
        queue_panel.rowconfigure(1, weight=1)
        queue_panel.columnconfigure(0, weight=1)
        toolbar = ttk.Frame(queue_panel, style="Card.TFrame")
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        ttk.Label(toolbar, text="下载队列", style="Section.TLabel").pack(side="left", padx=(0, 12))
        ttk.Button(toolbar, text="继续下载", command=self.resume).pack(side="left", padx=(0, 5))
        ttk.Button(toolbar, text="重试失败项", command=self.retry).pack(side="left")
        ttk.Button(toolbar, text="打开保存目录", command=self.open_folder).pack(side="right")
        ttk.Checkbutton(toolbar, text="全部成功后关机", variable=self.shutdown_after,
                        style="Card.TCheckbutton").pack(side="right", padx=8)
        self.tasks = ttk.Treeview(queue_panel, columns=("status",), show="tree headings", height=3)
        self.tasks.heading("#0", text="下载任务")
        self.tasks.heading("status", text="状态")
        self.tasks.column("#0", minwidth=230, width=400)
        self.tasks.column("status", minwidth=150, width=255, stretch=False)
        self.tasks.tag_configure("even", background="#ffffff")
        self.tasks.tag_configure("odd", background="#f4f7fc")
        self.tasks.grid(row=1, column=0, sticky="nsew")
        queue_scroll = ttk.Scrollbar(queue_panel, orient="vertical", command=self.tasks.yview)
        queue_scroll.grid(row=1, column=1, sticky="ns")
        self.tasks.configure(yscrollcommand=queue_scroll.set)
        self.tasks.bind("<Double-1>", self.details)
        ttk.Label(panel, textvariable=self.status, style="PageMuted.TLabel").grid(
            row=4, column=0, sticky="ew", pady=(6, 0))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.restore_jobs()
        self.update_timer = root.after(500, lambda: self.check_update(automatic=True))
        threading.Thread(target=self.parse_worker, daemon=True).start()
        self.poll_timer = root.after(75, self.poll)
        self.clipboard_timer = root.after(500, self.read_clipboard)

    def configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.root.configure(background="#eef3fa")
        style.configure(".", font=("Segoe UI", 9), foreground="#19283a")
        style.configure("Page.TFrame", background="#eef3fa")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("Brand.TLabel", background="#eef3fa", foreground="#19346f",
                        font=("Segoe UI", 24, "bold"))
        style.configure("PageMuted.TLabel", background="#eef3fa", foreground="#455974")
        style.configure("Card.TLabel", background="#ffffff")
        style.configure("CardMuted.TLabel", background="#ffffff", foreground="#455974")
        style.configure("Section.TLabel", background="#ffffff", font=("Segoe UI", 11, "bold"))
        style.configure("Card.TCheckbutton", background="#ffffff")
        style.map("Card.TCheckbutton", background=[("active", "#f4f7fc")])
        style.configure("TButton", padding=(8, 3), background="#eef3fa", bordercolor="#d5dfec")
        style.map("TButton", background=[("pressed", "#dce7ff"), ("active", "#e3ecfc")])
        style.configure("Primary.TButton", background="#315ad8", foreground="#ffffff",
                        bordercolor="#254ac3", padding=(12, 5))
        style.map("Primary.TButton", background=[("pressed", "#2343a9"), ("active", "#284fc6")])
        style.configure("TCombobox", fieldbackground="#f7f9fc", background="#eef3fa", bordercolor="#d5dfec")
        style.map("TCombobox", fieldbackground=[("readonly", "#f7f9fc")],
                  selectforeground=[("readonly", "#19283a")], selectbackground=[("readonly", "#f7f9fc")])
        style.configure("Treeview", rowheight=25, fieldbackground="#ffffff", bordercolor="#d5dfec")
        style.configure("Treeview.Heading", background="#eef3fa", font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", "#dce7ff")], foreground=[("selected", "#162955")])

    def open_settings(self):
        existing = getattr(self, "settings_window", None)
        if existing and existing.winfo_exists():
            existing.lift()
            existing.focus_set()
            return
        window = tk.Toplevel(self.root)
        self.settings_window = window
        window.title("VIdora 设置")
        window.transient(self.root)
        window.minsize(470, 255)
        body = ttk.Frame(window, style="Page.TFrame", padding=14)
        body.pack(fill="both", expand=True)
        tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True)

        general = ttk.Frame(tabs, style="Card.TFrame", padding=16)
        downloads = ttk.Frame(tabs, style="Card.TFrame", padding=16)
        account = ttk.Frame(tabs, style="Card.TFrame", padding=16)
        updates = ttk.Frame(tabs, style="Card.TFrame", padding=16)
        for page, title in ((general, "常规"), (downloads, "下载"),
                            (account, "账号"), (updates, "更新")):
            tabs.add(page, text=title, padding=(4, 4))

        ttk.Checkbutton(general, text="自动解析剪贴板中的 B 站链接",
                        variable=self.auto_clipboard, command=self.persist,
                        style="Card.TCheckbutton").pack(anchor="w")

        downloads.columnconfigure(1, weight=1)
        ttk.Label(downloads, text="保存目录", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(downloads, textvariable=self.folder, style="CardMuted.TLabel",
                  wraplength=260).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Button(downloads, text="更改", command=lambda: self.choose_folder(window)).grid(row=0, column=2)
        ttk.Label(downloads, text="同时下载", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=10)
        parallel = ttk.Combobox(downloads, textvariable=self.parallel, state="readonly",
                                values=("1", "2", "3"), width=4)
        parallel.grid(row=1, column=1, sticky="w", padx=8)
        parallel.bind("<<ComboboxSelected>>", self.change_parallel)
        ttk.Button(downloads, text="编辑文件命名模板", command=lambda: self.open_naming(window)).grid(
            row=2, column=0, columnspan=2, sticky="w")

        ttk.Label(account, text="B 站 Cookies 文件（留空为匿名）",
                  style="Card.TLabel").pack(anchor="w")
        entry = ttk.Entry(account, textvariable=self.cookies)
        entry.pack(fill="x", pady=8)
        entry.bind("<FocusOut>", lambda _: self.persist())
        actions = ttk.Frame(account, style="Card.TFrame")
        actions.pack(fill="x")
        for label, action in (("选择文件", self.choose_cookies), ("测试", self.test_cookies),
                              ("清除", self.clear_cookies)):
            ttk.Button(actions, text=label, command=action).pack(side="left", padx=(0, 6))
        ttk.Label(account, textvariable=self.status, style="CardMuted.TLabel",
                  wraplength=390).pack(anchor="w", pady=(8, 0))

        ttk.Label(updates, textvariable=self.update_label, style="Section.TLabel").pack(anchor="w")
        ttk.Label(updates, text="启动时检查，安装前会询问。", style="CardMuted.TLabel").pack(
            anchor="w", pady=(6, 10))
        ttk.Button(updates, text="检查更新", command=self.check_update).pack(anchor="w")
        ttk.Label(updates, textvariable=self.status, style="CardMuted.TLabel",
                  wraplength=390).pack(anchor="w", pady=(8, 0))

        def close_settings():
            self.persist()
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close_settings)
        ttk.Button(body, text="完成", command=close_settings).pack(anchor="e", pady=(10, 0))

    def naming_context(self, item):
        fields = {
            "序号": item.get("_number"),
            "合集标题": item.get("_group"),
            "分P标题": item.get("_part_title"),
        }
        if item.get("_video_title"):
            fields["视频标题"] = item["_video_title"]
        return fields

    def open_naming(self, parent=None):
        window = tk.Toplevel(self.root)
        window.title("文件命名")
        window.transient(parent or self.root)
        window.grab_set()
        frame = ttk.Frame(window, style="Card.TFrame", padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="文件命名格式", style="Section.TLabel").pack(anchor="w")
        template = tk.StringVar(value=self.naming_template)
        preview = tk.StringVar()
        entry = ttk.Entry(frame, textvariable=template, width=64)
        fields = ttk.Frame(frame, style="Card.TFrame")
        fields.pack(fill="x", pady=(8, 4))

        def insert(value):
            if entry.selection_present():
                entry.delete("sel.first", "sel.last")
            entry.insert("insert", value)
            entry.focus_set()

        for index, label in enumerate(NAMING_FIELDS):
            ttk.Button(fields, text=label, command=lambda name=label: insert("{" + name + "}")).grid(
                row=index // 5, column=index % 5, sticky="ew", padx=2, pady=2)
        for column in range(5):
            fields.columnconfigure(column, weight=1)
        separators = ttk.Frame(frame, style="Card.TFrame")
        separators.pack(fill="x", pady=(0, 5))
        for label, value in (("子目录 /", "/"), ("横杠 -", " - "), ("下划线 _", "_"),
                             ("空格", " "), ("清空", "")):
            action = (lambda: template.set("")) if not value else (lambda token=value: insert(token))
            ttk.Button(separators, text=label, command=action).pack(side="left", padx=(0, 4))
        entry.pack(fill="x")
        ttk.Label(frame, textvariable=preview, wraplength=490, style="CardMuted.TLabel").pack(
            anchor="w", pady=(8, 10))
        actions = ttk.Frame(frame, style="Card.TFrame")
        actions.pack(fill="x")

        selected = self.entries.curselection()
        item = self.visible_items[selected[0]] if selected else {}
        fallback = safe_name(item.get("_stem") or item.get("title") or "示例视频")
        video_index, audio_index = self.video.current(), self.audio.current()
        formats = []
        if video_index > 0:
            formats.append(self.video_tracks[video_index - 1])
        if audio_index > 0:
            formats.append(self.audio_tracks[audio_index - 1])
        examples = media_naming_fields(item, formats)
        examples.update(self.naming_context(item))
        examples["视频标题"] = examples.get("视频标题") or "示例视频"

        def refresh(*_):
            fields = {name: examples.get(name) or f"〔{name}〕"
                      for name in NAMING_FIELDS}
            path = naming_path(template.get().strip(), fallback, fields)
            preview.set(f"预览：{path}.扩展名\n〔字段〕在下载时填入，取不到时留空。")

        def apply():
            value = template.get().strip()
            if any(name not in NAMING_FIELDS for name in NAMING_TOKEN.findall(value)):
                messagebox.showerror("文件命名", "请使用上方的字段按钮插入字段。", parent=window)
                return
            self.naming_template = value
            self.persist()
            window.destroy()

        ttk.Button(actions, text="恢复默认", command=lambda: template.set("")).pack(side="left")
        ttk.Button(actions, text="保存", style="Primary.TButton", command=apply).pack(side="right")
        ttk.Button(actions, text="取消", command=window.destroy).pack(side="right", padx=6)
        template.trace_add("write", refresh)
        refresh()
        entry.focus_set()

    def persist(self):
        data = {
            "naming_template": self.naming_template,
            "auto_clipboard": self.auto_clipboard.get(),
            "folders": self.recent_folders,
            "parallel": int(self.parallel.get()),
            "bilibili_cookies": self.cookies.get().strip(),
            "jobs": [{"job": asdict(job), "status": self.job_status[key],
                      "files": self.job_files.get(key, []), "error": self.failures.get(key)}
                     for key, job in self.jobs.items()],
        }
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            save_json(STATE_PATH, data)
        except OSError as error:
            self.status.set(f"无法保存设置与队列：{error}")

    def restore_jobs(self):
        for entry in self.state.get("jobs", []):
            status = entry["status"]
            if status in ("排队中", "下载中"):
                status = "待继续"
            snapshot = entry["job"]
            key = self.add_job(Job(**{**snapshot, "contents": tuple(snapshot["contents"])}), status)
            self.job_files[key] = entry.get("files", [])
            if entry.get("error"):
                self.failures[key] = entry["error"]

    def add_job(self, job, status):
        stripe = "odd" if len(self.jobs) % 2 else "even"
        key = self.tasks.insert("", "end", text=job.title, values=(status,), tags=(stripe,))
        self.jobs[key] = job
        self.job_status[key] = status
        return key

    def close(self):
        if self.updating:
            messagebox.showinfo("正在更新", "请等待 yt-dlp 更新完成。")
            return
        if self.active_jobs:
            if not messagebox.askyesno("关闭 VIdora", "关闭后未完成任务会保留，下次可手动继续。确定关闭？"):
                return
            # Workers own their child processes and exit them when closing is requested.
            with self.process_lock:
                self.closing = True
                processes = tuple(self.processes)
            for process in processes:
                try:
                    process.terminate()
                except OSError:
                    pass
            self.root.after(100, self.wait_to_close)
            return
        self.persist()
        for timer in (self.update_timer, self.clipboard_timer, self.poll_timer):
            self.root.after_cancel(timer)
        self.root.destroy()

    def wait_to_close(self):
        if self.active_jobs:
            self.root.after(100, self.wait_to_close)
        else:
            self.close()

    def remember_folder(self, folder):
        value = str(folder)
        self.recent_folders = [value] + [previous for previous in self.recent_folders
                                         if os.path.normcase(previous) != os.path.normcase(value)]
        self.recent_folders = self.recent_folders[:5]
        self.folder_field["values"] = self.recent_folders

    def choose_folder(self, parent=None):
        path = filedialog.askdirectory(parent=parent or self.root)
        if path:
            self.folder.set(path)
            self.remember_folder(Path(path).resolve())
            self.persist()

    def select_folder(self, _event):
        self.remember_folder(self.output_folder())
        self.persist()

    def choose_cookies(self):
        path = filedialog.askopenfilename(parent=self.settings_window, filetypes=[("Cookies 文本", "*.txt"), ("所有文件", "*")])
        if path:
            self.cookies.set(path)
            self.persist()

    def clear_cookies(self):
        self.cookies.set("")
        self.persist()

    def test_cookies(self):
        path = self.cookies.get().strip()
        if not path:
            self.status.set("当前使用匿名模式。")
            return
        self.status.set("正在测试 B 站登录状态…")

        def run():
            try:
                jar = MozillaCookieJar(path)
                jar.load(ignore_discard=True)
                request = Request("https://api.bilibili.com/x/web-interface/nav",
                                  headers={"User-Agent": "Mozilla/5.0"})
                with build_opener(HTTPCookieProcessor(jar)).open(request, timeout=10) as response:
                    logged_in = json.load(response).get("data", {}).get("isLogin")
                status = "B 站 Cookies 有效。" if logged_in else "B 站未识别到有效登录状态。"
            except (OSError, ValueError) as error:
                status = f"Cookies 测试失败：{error}"
            self.events.put(("notice", status))

        threading.Thread(target=run, daemon=True).start()

    def open_folder(self):
        try:
            path = self.output_folder()
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(path)
        except (OSError, ValueError) as error:
            messagebox.showerror("无法打开目录", str(error))

    def output_folder(self):
        value = self.folder.get().strip()
        if not value:
            raise ValueError("请填写保存目录。")
        return Path(value).expanduser().resolve()

    def read_clipboard(self):
        self.clipboard_timer = self.root.after(500, self.read_clipboard)
        if not self.auto_clipboard.get():
            self.clipboard_text = None
            return
        try:
            value = self.root.clipboard_get()
        except tk.TclError:
            value = ""
        if value != self.clipboard_text:
            self.clipboard_text = value
            links = extract_links(value)
            if links:
                known = set(extract_links(self.links.get("1.0", "end-1c")))
                for url in links:
                    if url not in known:
                        prefix = "\n" if self.links.get("1.0", "end-1c").strip() else ""
                        self.links.insert("end", prefix + url)
                self.queue_links(links)

    def inspect(self):
        links = extract_links(self.links.get("1.0", "end-1c"))
        if not links:
            self.status.set("请粘贴至少一个完整的 B 站链接。")
            return
        self.queue_links(links)

    def queue_links(self, links):
        if self.updating:
            return
        cookies = self.cookies.get().strip()
        added = False
        for url in links:
            key = (url, cookies)
            if key in self.parsing or key in self.parsed:
                continue
            self.parsing.add(key)
            self.parse_queue.put(key)
            added = True
        if added:
            self.status.set(f"待解析 {len(self.parsing)} 个链接，结果会逐条显示。")
        elif not self.parsing:
            self.status.set("这些链接已经解析。")

    def parse_worker(self):
        while True:
            key = self.parse_queue.get()
            try:
                self.events.put(("probe", (key, probe(*key), None)))
            except Exception as error:
                self.events.put(("probe", (key, [], str(error))))
            finally:
                self.parse_queue.task_done()

    def show_parse_errors(self):
        lines = [f"{url}\n{error}" for (url, _), error in self.parse_errors.items()]
        messagebox.showerror("链接解析失败", "\n\n".join(lines))

    @staticmethod
    def item_section(item):
        return item.get("_section") or item.get("_browse_section") or "普通视频"

    def refresh_sections(self):
        sections = list(dict.fromkeys(self.item_section(item) for item in self.items))
        sections.sort(key=lambda name: name != "正片")
        if sections and self.section.get() not in sections:
            self.section.set(sections[0])
        has_sections = any(name != "普通视频" for name in sections)
        if has_sections and not self.section_strip.winfo_manager():
            self.section_strip.pack(side="left", fill="x", expand=True, padx=6)
            self.section_more.pack(side="right")
        if has_sections and list(self.section_buttons) != sections:
            self.section_menu.delete(0, "end")
            for button in self.section_buttons.values():
                button.destroy()
            self.section_buttons.clear()
            for name in sections:
                button = ttk.Button(self.section_tabs, text=name, command=lambda value=name: self.switch_section(value))
                button.pack(side="left", padx=(0, 3))
                self.section_buttons[name] = button
                self.section_menu.add_radiobutton(label=name, value=name, variable=self.section,
                                                  command=lambda value=name: self.switch_section(value))
        self.switch_section(self.section.get())

    def open_section_menu(self):
        x = self.section_more.winfo_rootx() + self.section_more.winfo_width()
        y = self.section_more.winfo_rooty() + self.section_more.winfo_height()
        self.section_menu.update_idletasks()
        self.section_menu.tk_popup(x - self.section_menu.winfo_reqwidth(), y)

    def switch_section(self, name):
        self.section.set(name)
        for label, button in self.section_buttons.items():
            button.configure(style="Primary.TButton" if label == name else "TButton")
        selected = self.section_buttons.get(name)
        if selected:
            self.section_tabs.update_idletasks()
            total = self.section_tabs.winfo_width()
            viewport = self.section_strip.winfo_width()
            if total > viewport:
                start = self.section_strip.canvasx(0)
                left, right = selected.winfo_x(), selected.winfo_x() + selected.winfo_width()
                if left < start or right > start + viewport:
                    self.section_strip.xview_moveto(max(0, min(left, total - viewport)) / total)
        self.update_visible_items()

    def update_visible_items(self):
        items = [item for item in self.items if self.item_section(item) == self.section.get()]
        if items[:len(self.visible_items)] != self.visible_items:
            self.entries.delete(0, "end")
            self.visible_items = []
        for item in items[len(self.visible_items):]:
            self.entries.insert("end", item.get("title") or item.get("id") or item["_vidora_url"])
        self.visible_items = items
        if items and not self.entries.curselection():
            self.entries.selection_set(0)
            self.show_formats()

    def select_all(self):
        self.entries.selection_set(0, "end")
        self.show_formats()

    def show_formats(self, _event=None):
        selected = self.entries.curselection()
        item = self.visible_items[selected[0]] if len(selected) == 1 else None
        available = bool(selected) and self.format_batch_remaining == 0
        self.detail_button.state(["!disabled"] if available else ["disabled"])
        self.video_tracks = tracks(item, True) if item else []
        self.audio_tracks = tracks(item, False) if item else []
        self.show_languages(selected)
        for widget, label, formats in (
            (self.video, "自动选择最佳视频", self.video_tracks),
            (self.audio, "自动选择音频", self.audio_tracks),
        ):
            widget["values"] = [label, *map(describe, formats)]
            widget.current(0)

    def show_languages(self, selected):
        languages = sorted({code for index in selected for code in (self.visible_items[index].get("subtitles") or {})
                            if code != "danmaku"})
        values = ("中文", "全部可用字幕", *languages)
        self.language_field["values"] = values
        if self.language.get() not in values:
            self.language.set("中文")

    def inspect_formats(self):
        selected = self.entries.curselection()
        if not selected or self.format_batch_remaining or self.updating:
            return
        cookies = self.cookies.get().strip()
        items = [self.visible_items[index] for index in selected]
        pending = [item for item in items if not item.get("formats")
                   or item.get("_format_profile") != cookies]
        if not pending:
            self.status.set(f"所选 {len(items)} 项的格式已可查看。")
            return
        self.format_batch_remaining = len(pending)
        self.format_batch_failed = 0
        self.detail_button.state(["disabled"])
        self.status.set(f"正在查询音视频格式 · 剩余 {len(pending)} 项")

        def run():
            for item in pending:
                try:
                    result, = probe(item["_vidora_url"], cookies, details=True)
                    self.events.put(("formats", (item, cookies, result, None)))
                except Exception as error:
                    self.events.put(("formats", (item, cookies, None, str(error))))

        threading.Thread(target=run, daemon=True).start()

    def enqueue(self):
        selected = self.entries.curselection()
        if not selected:
            self.status.set("请先选择要下载的视频。")
            return
        try:
            folder = self.output_folder()
            folder.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as error:
            messagebox.showerror("无法创建目录", str(error))
            return
        contents = tuple(kind for kind, enabled in self.content.items() if enabled.get())
        if not contents:
            self.status.set("请至少勾选一种下载内容。")
            return
        if {"视频", "音频"}.issubset(contents) and (not shutil.which("ffmpeg") or not shutil.which("ffprobe")):
            messagebox.showerror("缺少 FFmpeg", "请把 ffmpeg 和 ffprobe 加入 PATH。")
            return
        video, audio = self.video.current(), self.audio.current()
        selector = "bv*+ba/b"
        if "视频" not in contents:
            selector = self.audio_tracks[audio - 1]["format_id"] if audio > 0 else "ba"
        elif "音频" not in contents:
            selector = self.video_tracks[video - 1]["format_id"] if video > 0 else "bv"
            if video > 0 and self.video_tracks[video - 1].get("acodec") not in (None, "none"):
                messagebox.showinfo("视频格式", "请选择纯视频格式，或将视频格式恢复为自动。")
                return
        elif video > 0:
            fmt = self.video_tracks[video - 1]
            selector = fmt["format_id"]
            if fmt.get("acodec") in (None, "none"):
                selector += "+" + self.audio_tracks[audio - 1]["format_id"] if audio > 0 else "+ba"
            elif audio > 0:
                messagebox.showinfo("音频选择", "该视频格式已内含音频。请选择一条纯视频格式来搭配指定音轨。")
                return
        elif audio > 0:
            selector = "bv+" + self.audio_tracks[audio - 1]["format_id"]
        self.remember_folder(folder)
        for index in selected:
            item = self.visible_items[index]
            title = item.get("title") or str(item.get("id") or item["_vidora_url"])
            target = folder / safe_name(item["_group"], 80) if item.get("_group") else folder
            job = Job(title, item["_vidora_url"], selector, str(target), self.cookies.get().strip(),
                      contents, self.language.get(), safe_name(item.get("_stem") or title),
                      self.naming_template, self.naming_context(item) if self.naming_template else None)
            if any(existing == job and self.job_status[key] in ("排队中", "下载中", "待继续")
                   for key, existing in self.jobs.items()):
                continue
            key = self.add_job(job, "排队中")
            self.run_keys.add(key)
        self.persist()
        self.dispatch()

    def set_status(self, key, value):
        self.job_status[key] = value
        self.tasks.item(key, values=(value,))

    def retry(self):
        keys = [key for key in self.tasks.selection() if key in self.failures]
        if not keys:
            self.status.set("请选择失败的任务。")
        self.requeue(keys)

    def resume(self):
        self.requeue([key for key, status in self.job_status.items() if status == "待继续"])

    def requeue(self, keys):
        for key in keys:
            self.failures.pop(key, None)
            self.set_status(key, "排队中")
            self.run_keys.add(key)
        self.persist()
        self.dispatch()

    def details(self, _event):
        for key in self.tasks.selection():
            if key in self.failures:
                messagebox.showerror("下载失败", self.failures[key])
                break
            if self.job_files.get(key):
                try:
                    os.startfile(Path(self.job_files[key][0]).parent)
                except OSError as error:
                    messagebox.showerror("无法打开目录", str(error))
                break

    def change_parallel(self, _event=None):
        self.persist()
        self.dispatch()

    def dispatch(self):
        if self.closing or self.updating:
            return
        for key, status in self.job_status.items():
            if len(self.active_jobs) >= int(self.parallel.get()):
                break
            if status != "排队中":
                continue
            self.active_jobs.add(key)
            self.set_status(key, "下载中")
            threading.Thread(target=self.worker, args=(key, self.jobs[key]), daemon=True).start()

    def launch(self, args, **options):
        with self.process_lock:
            if self.closing:
                raise RuntimeError("应用正在关闭。")
            process = subprocess.Popen(args, **options)
            self.processes.add(process)
            return process

    def worker(self, key, job):
        try:
            with cookie_snapshot(job.cookies) as snapshot:
                paths, status = download(replace(job, cookies=snapshot), command,
                                         lambda value: self.events.put(("task", (key, value.replace("\t", " · ")))),
                                         launch=self.launch)
            self.events.put(("download_done", (key, paths, status)))
        except Exception as error:
            self.events.put(("download_failed", (key, [], str(error))))

    def finish_download(self, kind, key, paths, value):
        self.active_jobs.discard(key)
        with self.process_lock:
            self.processes = {process for process in self.processes if process.poll() is None}
        if self.closing:
            self.set_status(key, "待继续")
        elif kind == "download_failed":
            self.failures[key] = value
            self.set_status(key, "失败 · 双击查看原因")
        else:
            self.job_files[key] = paths
            self.set_status(key, value)
        self.persist()
        self.dispatch()
        if not self.active_jobs and self.run_keys and not self.closing:
            failures = any(key in self.failures or " · 无" in self.job_status[key] for key in self.run_keys)
            self.run_keys.clear()
            self.status.set("本轮下载已结束，有失败任务。" if failures else "本轮下载完成。")
            shutdown = self.shutdown_after.get() and not failures
            self.shutdown_after.set(False)
            if shutdown:
                self.countdown_to_shutdown()

    def countdown_to_shutdown(self):
        window = tk.Toplevel(self.root)
        window.title("关机倒计时")
        window.transient(self.root)
        label = ttk.Label(window, padding=16)
        label.pack()

        def cancel():
            window.destroy()
            self.status.set("已取消关机。")

        ttk.Button(window, text="取消关机", command=cancel).pack(pady=8)
        window.protocol("WM_DELETE_WINDOW", cancel)

        def tick(seconds):
            if not window.winfo_exists():
                return
            if self.active_jobs or self.updating:
                cancel()
            elif seconds:
                label["text"] = f"本轮任务全部成功，{seconds} 秒后关机。"
                self.root.after(1000, tick, seconds - 1)
            else:
                window.destroy()
                result = subprocess.run(["shutdown.exe", "/s", "/t", "0"],
                                        creationflags=subprocess.CREATE_NO_WINDOW, check=False)
                self.status.set("正在关机。" if not result.returncode else "无法关机。")

        tick(30)

    def check_update(self, automatic=False):
        if self.closing or self.checking_update or self.updating:
            return
        if self.available_update and not automatic:
            self.offer_update(self.available_update)
            return
        self.checking_update = True

        def run():
            try:
                with urlopen("https://pypi.org/pypi/yt-dlp/json", timeout=8) as response:
                    latest = json.load(response)["info"]["version"]
                self.events.put(("update_check", (automatic, latest, None)))
            except (OSError, ValueError, KeyError) as error:
                self.events.put(("update_check", (automatic, None, str(error))))

        threading.Thread(target=run, daemon=True).start()

    def offer_update(self, latest):
        if self.closing or self.active_jobs or self.parsing or self.format_batch_remaining:
            self.status.set("请在解析和下载结束后更新 yt-dlp。")
            return
        if not messagebox.askyesno("yt-dlp 更新", f"发现新版本 {latest}。现在安装吗？"):
            return
        self.updating = True
        self.status.set("正在更新 yt-dlp…")

        def run():
            try:
                result = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", f"yt-dlp=={latest}"],
                                        capture_output=True, encoding="utf-8", errors="replace", timeout=180,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                error = None if result.returncode == 0 else result.stderr.strip() or result.stdout.strip()
            except (OSError, subprocess.TimeoutExpired) as exception:
                error = str(exception)
            self.events.put(("update_done", (latest, error)))

        threading.Thread(target=run, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "probe":
                    parse_key, items, error = payload
                    self.parsing.discard(parse_key)
                    if error:
                        self.parse_errors[parse_key] = error
                    else:
                        self.parsed.add(parse_key)
                        self.parse_errors.pop(parse_key, None)
                    self.parse_errors_button.state(["!disabled"] if self.parse_errors else ["disabled"])
                    for item in items:
                        url = item["_vidora_url"]
                        listing = (self.item_section(item), url)
                        if listing in self.listed_urls:
                            continue
                        self.listed_urls.add(listing)
                        item["_format_profile"] = parse_key[1]
                        self.items.append(item)
                    self.refresh_sections()
                    self.status.set(
                        f"已列出 {len(self.items)} 项 · 剩余 {len(self.parsing)} 个链接 · 失败 {len(self.parse_errors)} 个"
                    )
                elif kind == "formats":
                    item, cookies, info, error = payload
                    self.format_batch_remaining -= 1
                    self.format_batch_failed += int(error is not None)
                    if info:
                        item["formats"] = info["formats"]
                        item["subtitles"] = info.get("subtitles") or {}
                        item["_format_profile"] = cookies
                    selected = self.entries.curselection()
                    if info and len(selected) == 1 and self.visible_items[selected[0]] is item:
                        self.show_formats()
                    self.detail_button.state(
                        ["!disabled"] if selected and not self.format_batch_remaining else ["disabled"]
                    )
                    if self.format_batch_remaining:
                        self.status.set(f"正在查询音视频格式 · 剩余 {self.format_batch_remaining} 项")
                    else:
                        self.show_languages(selected)
                        failures = self.format_batch_failed
                        self.status.set(f"格式查询完成 · 失败 {failures} 项" if failures
                                        else "格式查询完成。单选任一条目可查看格式。")
                    if error and not self.format_batch_remaining and len(selected) == 1 and self.visible_items[selected[0]] is item:
                        messagebox.showerror("格式查询失败", error)
                elif kind == "task":
                    key, value = payload
                    self.tasks.item(key, values=(value,))
                elif kind in ("download_done", "download_failed"):
                    self.finish_download(kind, *payload)
                elif kind == "notice":
                    self.status.set(payload)
                elif kind == "update_check":
                    automatic, latest, error = payload
                    self.checking_update = False
                    current = version("yt-dlp")
                    if (latest and re.fullmatch(r"\d+(?:\.\d+)+", latest)
                            and tuple(map(int, latest.split("."))) > tuple(map(int, current.split(".")))):
                        self.available_update = latest
                        self.update_label.set(f"yt-dlp {current} · 有更新")
                        self.offer_update(latest)
                    elif not automatic:
                        self.status.set(f"检查更新失败：{error}" if error else f"yt-dlp {current} 已是最新版。")
                elif kind == "update_done":
                    latest, error = payload
                    self.updating = False
                    if error:
                        messagebox.showerror("更新失败", error)
                    else:
                        self.available_update = None
                        self.update_label.set(f"yt-dlp {latest}")
                        self.status.set(f"已更新到 yt-dlp {latest}。")
                    self.dispatch()
        except queue.Empty:
            pass
        self.poll_timer = self.root.after(75, self.poll)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
