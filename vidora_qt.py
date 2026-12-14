from dataclasses import asdict, replace
from pathlib import Path
from http.cookiejar import MozillaCookieJar
from importlib.metadata import version
import json
import os
import re
import subprocess
import sys
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

from PySide6.QtCore import QItemSelectionModel, QObject, QPoint, QRectF, QRunnable, QStringListModel, QThreadPool, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
    QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from vidora import STATE_PATH, Job, command, cookie_snapshot, describe, extract_links, is_youtube_url, probe, tracks
from vidora_bilibili_login import QRSession
from vidora_dependencies import dependency_rows
from vidora_download import (
    NAMING_FIELDS, NAMING_TOKEN, download, naming_path, read_json, safe_name, save_json,
)


STYLE = """
QWidget { background: #f5f7fa; color: #182538; font-size: 10pt; font-family: "Microsoft YaHei UI", "Segoe UI"; }
QFrame#sidebar { background: #152136; }
QFrame#sidebar QLabel { background: transparent; color: #f5f8ff; }
QFrame#sidebar QListWidget { background: transparent; border: none; color: #bdcadc; outline: none; }
QFrame#sidebar QListWidget::item { padding: 9px 10px; margin: 3px 0; border-radius: 8px; }
QFrame#sidebar QListWidget::item:hover { background: #24344f; }
QFrame#sidebar QListWidget::item:selected { background: #2a3c59; color: white; }
QLabel#brand { font-family: "Segoe UI"; font-size: 20pt; font-weight: 700; }
QLabel#heading { font-size: 20pt; font-weight: 700; }
QLabel#section { font-size: 11pt; font-weight: 650; }
QLabel#status { color: #586b82; font-size: 9pt; }
QFrame#card { background: #ffffff; border: 1px solid #e0e6ee; border-radius: 12px; }
QFrame#card QLabel, QFrame#card QCheckBox, QWidget#formatField { background: transparent; }
QPushButton { background: #fff; border: 1px solid #d8e0eb; border-radius: 7px; padding: 6px 11px; }
QPushButton:hover { background: #f3f7fc; border-color: #becde0; }
QPushButton:pressed { background: #e8eef7; }
QPushButton:focus { border-color: #4475cd; }
QPushButton#sectionTab { border-color: transparent; color: #4b5e77; padding: 5px 8px; }
QPushButton#sectionTab:hover { background: #f1f5fb; }
QPushButton#sectionTab:checked { background: #e9f1ff; color: #2455ac; font-weight: 650; }
QPushButton#primary { background: #285cc4; color: white; border-color: #285cc4; font-weight: 650; }
QPushButton#primary:hover { background: #214eab; }
QPushButton#primary:pressed { background: #1b428f; }
QPushButton:disabled, QPushButton#primary:disabled { color: #687a92; background: #eff3f8; border-color: #e3e9f1; }
QLineEdit, QComboBox { background: #f7f9fc; border: 1px solid #dce4ef; border-radius: 7px; padding: 5px 8px; }
QLineEdit:focus, QComboBox:focus { background: white; border-color: #4475cd; }
QComboBox { padding-right: 28px; }
QComboBox:hover { background: #f2f6fc; border-color: #b8c8dd; }
QComboBox:disabled { background: #f1f4f8; color: #7a899c; }
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: top right; width: 27px; border: none; }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QListView { background: #ffffff; border: 1px solid #d8e0eb; border-radius: 10px;
                     padding: 5px; outline: none; }
QComboBox QListView::item { min-height: 21px; padding: 2px 9px; border-radius: 6px; }
QComboBox QListView::item:hover { background: #f0f5fd; }
QComboBox QListView::item:selected { background: #e9f1ff; color: #214eab; }
QLineEdit#searchField { min-height: 22px; padding-left: 10px; }
QListView, QTableWidget { background: white; alternate-background-color: #f7f9fc; border: none; outline: none; }
QListView#episodeList { border: 1px solid #e7ecf3; border-radius: 7px; }
QListView#episodeList::item { padding: 6px 9px; }
QListView#episodeList::item:hover { background: #eef4fc; }
QListView#episodeList::item:selected, QTableWidget::item:selected { background: #e6efff; color: #1c4487; }
QHeaderView::section { background: #f0f4fa; color: #485e79; border: none; padding: 8px; font-weight: 600; }
QProgressBar { background: #edf2f9; border: none; border-radius: 5px; text-align: center; }
QProgressBar::chunk { background: #a8c4ff; border-radius: 5px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px 1px; }
QScrollBar::handle:vertical { background: #c4d0df; min-height: 24px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QMenu { background: white; border: 1px solid #d8e0eb; padding: 4px; }
QMenu::item { padding: 6px 22px; }
QMenu::item:selected { background: #e9f1ff; color: #214eab; }
"""


def navigation_icon(kind, color="#c2d5f3"):
    image = QPixmap(20, 20)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    if kind == "search":
        painter.drawEllipse(3, 3, 9, 9)
        painter.drawLine(11, 11, 16, 16)
    elif kind == "queue":
        painter.drawLine(10, 3, 10, 12)
        painter.drawLine(6, 8, 10, 12)
        painter.drawLine(10, 12, 14, 8)
        painter.drawLine(4, 15, 16, 15)
    elif kind == "settings":
        for y, x in ((5, 7), (10, 13), (15, 8)):
            painter.drawLine(3, y, 17, y)
            painter.setBrush(QColor("#152136"))
            painter.drawEllipse(x - 2, y - 2, 4, 4)
    else:
        for y in (5, 10, 15):
            painter.drawLine(3, y, 10, y)
        painter.drawLine(15, 15, 15, 5)
        painter.drawLine(12, 8, 15, 5)
        painter.drawLine(15, 5, 18, 8)
    painter.end()
    return QIcon(image)


YOUTUBE_BROWSERS = {
    "edge": "Microsoft Edge", "chrome": "Google Chrome", "firefox": "Mozilla Firefox",
    "brave": "Brave", "chromium": "Chromium", "opera": "Opera", "vivaldi": "Vivaldi",
}


def failure_reason(error):
    text = error.casefold()
    rules = (
        (("winerror 112", "errno 28", "no space left", "disk full", "磁盘空间不足"), "磁盘空间不足"),
        (("could not copy chrome cookie", "could not copy edge cookie", "database is locked"),
         "浏览器会话正在占用，可关闭浏览器后重试"),
        (("failed to decrypt with dpapi", "could not decrypt"), "无法解密浏览器会话"),
        (("permission denied", "access is denied", "winerror 5]", "拒绝访问"), "无法写入或读取文件"),
        (("cookies are no longer valid", "cookie has expired", "cookies expired", "cookies 已失效"), "Cookies 已失效"),
        (("does not look like a netscape", "failed to load cookies", "not a valid cookie", "cookies 文件"), "无法读取 Cookies"),
        (("premium only", "vip only", "members-only", "大会员", "会员专享"), "需要会员权限"),
        (("login required", "log in", "sign in", "需要登录", "登录后"), "需要登录"),
        (("requested format is not available", "no video formats found", "没有可用的视频格式"), "所选格式不可用"),
        (("http error 429", "http error 412", "too many requests", "请求过于频繁"), "站点限制了请求"),
        (("timed out", "timeout", "超时"), "连接或处理超时"),
        (("http error 403", "forbidden"), "站点拒绝访问（403）"),
        (("http error 404", "video is unavailable", "视频不存在", "已下架"), "资源不存在或已下架"),
        (("connection reset", "unable to connect", "getaddrinfo failed", "连接失败"), "网络连接失败"),
        (("ffmpeg not found", "ffprobe not found", "ffmpeg is not installed"), "缺少 FFmpeg 或 FFprobe"),
        (("error opening output", "error while muxing", "conversion failed"), "音视频合并或转换失败"),
    )
    for markers, reason in rules:
        if any(marker in text for marker in markers):
            return reason
    lines = [line.strip() for line in error.splitlines() if line.strip()]
    if not lines:
        return "没有返回错误详情"
    line = next((line for line in reversed(lines) if line.startswith("ERROR:")), lines[-1])
    reason = line.removeprefix("ERROR:").strip()
    if reason.startswith("[") and "]" in reason:
        reason = reason.split("]", 1)[1].strip()
    return reason or "没有返回错误详情"


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(str)


class Worker(QRunnable):
    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.result.emit(self.operation(self.signals.progress.emit))
        except Exception as error:
            self.signals.error.emit(str(error))


def label(text, style=""):
    widget = QLabel(text)
    widget.setObjectName(style)
    return widget


def button(text, callback, primary=False):
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    widget.clicked.connect(callback)
    return widget


def card():
    widget = QFrame()
    widget.setObjectName("card")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(16, 12, 16, 12)
    layout.setSpacing(8)
    return widget, layout


class OptionCombo(QComboBox):
    def __init__(self):
        super().__init__()
        view = QListView()
        view.setMouseTracking(True)
        view.setMaximumHeight(285)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setView(view)
        self.setMaxVisibleItems(8)

    def showPopup(self):
        gap = 4
        anchor = self.mapToGlobal(QPoint(0, self.height() + gap))
        screen = self.screen().availableGeometry()
        available_below = screen.bottom() + 1 - anchor.y()
        place_below = available_below >= 36
        self.view().setMaximumHeight(min(285, available_below - 6) if place_below else 285)
        super().showPopup()
        popup = self.view().window()
        if not self.view().isVisible() or popup is self.window():
            return
        outline = QPainterPath()
        outline.addRoundedRect(QRectF(popup.rect()), 9, 9)
        popup.setMask(QRegion(outline.toFillPolygon().toPolygon()))
        x = max(screen.left(), min(anchor.x(), screen.right() + 1 - popup.width()))
        if place_below:
            popup.move(x, anchor.y())
        else:
            popup.move(x, max(screen.top(), anchor.y() - self.height() - 2 * gap - popup.height()))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = "#475e7a" if self.isEnabled() else "#8492a5"
        painter.setPen(QPen(QColor(color), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 14, self.height() // 2
        painter.drawLine(x - 4, y - 2, x, y + 2)
        painter.drawLine(x, y + 2, x + 4, y - 2)
        painter.end()


class CoverPreview(QLabel):
    def __init__(self):
        super().__init__()
        self.source = QPixmap()
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(110)

    def set_cover(self, pixmap):
        self.source = pixmap
        self.fit_cover()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_cover()

    def fit_cover(self):
        if self.source.isNull():
            self.clear()
            return
        width, height = max(1, self.width() - 4), self.height() - 4
        self.setPixmap(self.source.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))


def codec_family(codec):
    prefix = (codec or "").split(".", 1)[0]
    return {"avc1": "H.264", "avc3": "H.264", "hev1": "HEVC", "hvc1": "HEVC",
            "av01": "AV1", "vp09": "VP9"}.get(prefix, prefix or "未知编码")


def video_quality(track):
    resolution = track.get("resolution") or (f'{track["height"]}p' if track.get("height") else "")
    return " · ".join(value for value in (resolution, f'{track["fps"]:g} fps' if track.get("fps") else "",
                      track.get("dynamic_range") if track.get("dynamic_range") != "SDR" else "") if value)


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VIdora Qt")
        self.resize(1110, 720)
        self.setMinimumSize(780, 570)
        self.state_path = STATE_PATH.with_name("qt-state.json")
        legacy = read_json(STATE_PATH, {})
        self.state = read_json(self.state_path, {})
        self.dependencies_seen = self.state.get("dependencies_seen", False)
        self.dependency_dialog = None
        self.cookies = self.state.get("cookies", legacy.get("bilibili_cookies", ""))
        self.youtube_cookies = self.state.get("youtube_cookies", "")
        self.youtube_browser = self.state.get("youtube_browser", "")
        self.youtube_test_id = 0
        self.folder = self.state.get("folder") or next(iter(legacy.get("folders", [])), "") or str(
            (Path.home() / "Downloads" / "VIdora" if getattr(sys, "frozen", False)
             else Path(__file__).resolve().parent / "Downloads"))
        history = self.state.get("folders", legacy.get("folders", []))
        self.recent_folders = list(dict.fromkeys([self.folder, *history]))[:5]
        self.template = self.state.get("template", legacy.get("naming_template", ""))
        self.parallel = self.state.get("parallel", 1)
        if self.parallel not in (1, 2, 3):
            self.parallel = 1
        self.items = {}
        self.visible = []
        self.section = ""
        self.series_cover = None
        self.tasks = []
        self.parse_busy = False
        self.format_busy = False
        self.active = 0
        self.round_rows = set()
        self.checking_update = False
        self.installing_update = False
        self.latest_version = None
        self.shutdown_dialog = None
        self.queue_paused = self.state.get("queue_paused", False) or any(
            record["status"] in ("等待中", "下载中", "待继续") for record in self.state.get("tasks", [])
        )
        self.cover_cache = {}
        self.loading_covers = set()
        self.cover_url = None
        self.worker_signals = set()
        self.workers = QThreadPool(self)
        self.workers.setMaxThreadCount(3)
        self.download_workers = QThreadPool(self)
        self.download_workers.setMaxThreadCount(3)

        shell = QWidget()
        self.setCentralWidget(shell)
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(151)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(14, 20, 14, 14)
        sidebar_layout.addWidget(label("VIdora", "brand"))
        sidebar_layout.addSpacing(12)
        self.navigation = QListWidget()
        for title, glyph in (("解析", "search"), ("下载队列", "queue"), ("设置", "settings")):
            self.navigation.addItem(QListWidgetItem(navigation_icon(glyph), title))
        sidebar_layout.addWidget(self.navigation, 1)
        layout.addWidget(sidebar)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.build_parse()
        self.build_queue()
        self.build_settings()
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.setCurrentRow(0)
        for record in self.state.get("tasks", []):
            data = record["job"]
            job = Job(**{**data, "contents": tuple(data["contents"])})
            status = record["status"]
            self.add_task(job, "待继续" if status in ("等待中", "下载中") else status,
                          record.get("files", []), record.get("error", ""))
        self.update_queue_controls()
        QApplication.clipboard().dataChanged.connect(self.read_clipboard)
        if getattr(sys, "frozen", False) and not self.dependencies_seen:
            QTimer.singleShot(350, self, lambda: self.show_dependencies(first_launch=True))
        else:
            QTimer.singleShot(1000, self, lambda: self.check_update(automatic=True))

    def page(self, title):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(22, 17, 22, 15)
        layout.setSpacing(11)
        layout.addWidget(label(title, "heading"))
        self.pages.addWidget(widget)
        return layout

    def build_parse(self):
        page = self.page("解析视频")
        source, layout = card()
        row = QHBoxLayout()
        self.links = QLineEdit()
        self.links.setObjectName("searchField")
        self.links.setPlaceholderText("粘贴一个 B 站或 YouTube 视频链接")
        self.links.returnPressed.connect(self.parse)
        row.addWidget(self.links, 1)
        self.search_button = button("搜索", self.parse, True)
        row.addWidget(self.search_button)
        layout.addLayout(row)
        self.status = label("等待输入链接", "status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        page.addWidget(source)

        media, layout = card()
        header = QHBoxLayout()
        header.addWidget(label("内容列表", "section"))
        self.tabs = QHBoxLayout()
        header.addLayout(self.tabs)
        header.addStretch()
        self.section_menu = QMenu(self)
        self.more = QPushButton()
        self.more.setIcon(navigation_icon("sections", "#465a74"))
        self.more.setToolTip("查看全部分区")
        self.more.setAccessibleName("查看全部分区")
        self.more.setMenu(self.section_menu)
        self.more.hide()
        header.addWidget(self.more)
        layout.addLayout(header)
        self.model = QStringListModel()
        self.list = QListView()
        self.list.setObjectName("episodeList")
        self.list.setModel(self.model)
        self.list.setUniformItemSizes(True)
        self.list.setAlternatingRowColors(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.selectionModel().selectionChanged.connect(self.selection_changed)
        layout.addWidget(self.list, 1)
        footer = QHBoxLayout()
        self.selection = label("未选择条目", "status")
        footer.addWidget(self.selection)
        footer.addStretch()
        footer.addWidget(button("全选当前分区", self.list.selectAll))
        layout.addLayout(footer)
        body = QHBoxLayout()
        body.setSpacing(11)
        body.addWidget(media, 1)
        info, info_layout = card()
        info_layout.addWidget(label("媒体信息", "section"))
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(4)
        metrics = QHBoxLayout()
        metrics.setSpacing(9)
        self.media_values = {}
        self.video = OptionCombo()
        self.audio = OptionCombo()
        self.codec = OptionCombo()
        format_rows = {"画质": self.video, "音质": self.audio, "编码": self.codec}
        for combo in format_rows.values():
            combo.setMinimumContentsLength(5)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for name in ("时长", "大小", "画质", "编码", "音质"):
            if name in ("画质", "音质"):
                form.addRow(name, format_rows[name])
                continue
            value = label("")
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            value.setFixedHeight(value.fontMetrics().height() + 2)
            self.media_values[name] = value
            if name in format_rows:
                field = QWidget()
                field_layout = QVBoxLayout(field)
                field_layout.setContentsMargins(0, 0, 0, 0)
                field_layout.setSpacing(2)
                field_layout.addWidget(format_rows[name])
                field_layout.addWidget(value)
                form.addRow(name, field)
            else:
                metric = QHBoxLayout()
                metric.setSpacing(6)
                metric.addWidget(label(name, "status"))
                metric.addWidget(value, 1)
                metrics.addLayout(metric, 1)
        self.cover = CoverPreview()
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setStyleSheet("background:#f0f4fa; border:1px solid #e1e8f2; border-radius:8px;")
        self.cover.setAccessibleName("视频封面")
        info_layout.addWidget(self.cover, 1)
        info_layout.addLayout(metrics)
        info_layout.addLayout(form)
        info_footer = QHBoxLayout()
        info_footer.addStretch()
        self.details_button = button("解析媒体信息", self.inspect_formats)
        info_footer.addWidget(self.details_button)
        info_layout.addLayout(info_footer)
        body.addWidget(info, 1)
        page.addLayout(body, 1)

        options, layout = card()
        row = QHBoxLayout()
        self.contents = {}
        for name in ("视频", "音频", "字幕", "封面", "弹幕"):
            check = QCheckBox(name)
            check.setChecked(name in ("视频", "音频"))
            self.contents[name] = check
            row.addWidget(check)
        row.addStretch()
        self.enqueue_button = button("加入队列", self.enqueue, True)
        self.enqueue_button.setEnabled(False)
        row.addWidget(self.enqueue_button)
        layout.addLayout(row)
        subtitle_row = QHBoxLayout()
        subtitle_row.addWidget(label("字幕语言"))
        self.subtitle_language = OptionCombo()
        self.subtitle_language.addItems(["中文", "全部可用字幕"])
        subtitle_row.addWidget(self.subtitle_language)
        subtitle_row.addStretch()
        subtitle_row.addWidget(button("更改保存目录", self.choose_folder))
        layout.addLayout(subtitle_row)
        self.contents["字幕"].toggled.connect(self.subtitle_language.setEnabled)
        self.subtitle_language.setEnabled(False)
        self.video.currentIndexChanged.connect(self.update_codecs)
        self.codec.currentIndexChanged.connect(self.update_media_info)
        self.audio.currentIndexChanged.connect(self.update_media_info)
        self.selection_changed()
        page.addWidget(options)

    def build_queue(self):
        page = self.page("下载队列")
        panel, layout = card()
        toolbar = QHBoxLayout()
        self.pause_button = button("暂停派发", self.pause)
        self.resume_button = button("继续下载", self.resume)
        self.retry_button = button("重试全部失败项", self.retry)
        self.pause_button.setToolTip("当前任务完成后停止派发新任务")
        for control in (self.pause_button, self.resume_button, self.retry_button):
            toolbar.addWidget(control)
        toolbar.addStretch()
        self.shutdown_option = QCheckBox("全部成功后关机")
        toolbar.addWidget(self.shutdown_option)
        toolbar.addWidget(button("打开保存目录", self.open_folder))
        layout.addLayout(toolbar)
        self.queue_status = label("", "status")
        layout.addWidget(self.queue_status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["任务", "状态", "进度", "速度"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 206)
        self.table.setColumnWidth(2, 118)
        self.table.setColumnWidth(3, 112)
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.cellDoubleClicked.connect(self.task_details)
        layout.addWidget(self.table, 1)
        page.addWidget(panel, 1)

    def build_settings(self):
        page = self.page("设置")
        panel, layout = card()
        form = QFormLayout()
        folder_row = QHBoxLayout()
        self.folder_field = OptionCombo()
        self.folder_field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.folder_field.setMinimumContentsLength(20)
        self.folder_field.addItems(self.recent_folders)
        self.folder_field.currentTextChanged.connect(self.remember_folder)
        folder_row.addWidget(self.folder_field, 1)
        folder_row.addWidget(button("选择", self.choose_folder))
        form.addRow("保存目录", folder_row)

        self.parallel_field = OptionCombo()
        self.parallel_field.addItems(["1", "2", "3"])
        self.parallel_field.setCurrentText(str(self.parallel))
        self.parallel_field.currentTextChanged.connect(self.change_parallel)
        form.addRow("同时下载", self.parallel_field)

        template_row = QHBoxLayout()
        self.template_label = label(self.template or "默认命名", "status")
        self.template_label.setWordWrap(True)
        template_row.addWidget(self.template_label, 1)
        template_row.addWidget(button("编辑模板", self.edit_template))
        form.addRow("文件命名", template_row)

        self.cookies_field = QLineEdit(self.cookies)
        self.youtube_cookies_field = QLineEdit()
        self.youtube_cookies_field.setPlaceholderText("默认匿名")
        account_rows = (
            ("B 站登录", self.cookies_field, (
                button("扫码登录", self.open_qr_login, True),
                button("导入文件", self.choose_cookies),
                button("测试", self.test_cookies),
                button("清除", self.clear_cookies),
            )),
            ("YouTube 登录", self.youtube_cookies_field, (
                button("从浏览器读取", self.choose_youtube_browser, True),
                button("导入文件", self.choose_youtube_cookies),
                button("测试", self.test_youtube_login),
                button("清除", self.clear_youtube_cookies),
            )),
        )
        widths = [max(control.sizeHint().width() for control in column)
                  for column in zip(*(controls for _, _, controls in account_rows))]
        for name, field, controls in account_rows:
            row = QHBoxLayout()
            field.setReadOnly(True)
            row.addWidget(field, 1)
            for control, width in zip(controls, widths):
                control.setFixedWidth(width)
                row.addWidget(control)
            form.addRow(name, row)
        self.show_youtube_login()
        self.settings_banner = label("", "status")
        self.settings_banner.setWordWrap(True)
        self.settings_banner.hide()
        form.addRow("", self.settings_banner)
        layout.addLayout(form)
        updates = QHBoxLayout()
        self.version_label = label(f"yt-dlp {version('yt-dlp')}")
        updates.addWidget(self.version_label)
        updates.addStretch()
        updates.addWidget(button("检查依赖", self.show_dependencies))
        updates.addWidget(button("检查更新", self.check_update))
        layout.addLayout(updates)
        self.clipboard = QCheckBox("自动解析剪贴板中的视频链接")
        self.clipboard.setChecked(self.state.get("clipboard", True))
        self.clipboard.toggled.connect(self.persist)
        layout.addWidget(self.clipboard)
        page.addWidget(panel)
        page.addStretch()

    def launch(self, operation, done, error, progress=None, pool=None):
        worker = Worker(operation)
        signals = worker.signals
        self.worker_signals.add(signals)

        def complete(callback, value):
            self.worker_signals.discard(signals)
            callback(value)

        queued = Qt.ConnectionType.QueuedConnection
        signals.result.connect(lambda value: complete(done, value), queued)
        signals.error.connect(lambda value: complete(error, value), queued)
        if progress:
            signals.progress.connect(progress, queued)
        (pool if pool is not None else self.workers).start(worker)

    def read_clipboard(self):
        if self.clipboard.isChecked():
            urls = extract_links(QApplication.clipboard().text(), youtube=True)
            if urls:
                self.links.setText(urls[0])
                if len(urls) == 1:
                    self.parse()

    def parse(self):
        if self.parse_busy or self.installing_update:
            return
        urls = extract_links(self.links.text(), youtube=True)
        if len(urls) != 1:
            self.status.setText("请每次输入一个有效的 B 站或 YouTube 链接。")
            return
        self.parse_busy = True
        self.search_button.setEnabled(False)
        self.status.setText("正在搜索视频和分区…")
        url = urls[0]
        cookies, browser = self.login_for(url)

        def failed(error):
            self.status.setText((error.strip().splitlines() or ["搜索失败"])[-1][:220])
            self.parse_busy = False
            self.search_button.setEnabled(True)

        self.launch(lambda _: probe(url, cookies, browser=browser), self.parsed_items, failed)

    def parsed_items(self, items):
        self.items.clear()
        self.series_cover = next((item["_series_cover"] for item in items if item.get("_series_cover")), None)
        self.cover_cache.clear()
        self.section = ""
        for item in items:
            group = item.get("_section") or item.get("_browse_section") or "普通视频"
            self.items.setdefault(group, {})[item["_vidora_url"]] = item
        self.parse_busy = False
        self.search_button.setEnabled(True)
        sections = sorted(self.items, key=lambda value: value != "正片")
        while self.tabs.count():
            self.tabs.takeAt(0).widget().deleteLater()
        self.section_menu.clear()
        self.more.setVisible(len(sections) > 1)
        self.section = self.section if self.section in sections else sections[0]
        for name in sections[:3]:
            tab = button(name, lambda _, value=name: self.switch(value))
            tab.setObjectName("sectionTab")
            tab.setCheckable(True)
            tab.setChecked(name == self.section)
            self.tabs.addWidget(tab)
        for name in sections:
            self.section_menu.addAction(name, lambda value=name: self.switch(value))
        self.switch(self.section)
        if len(self.visible) == 1 and not self.series_cover:
            self.list.setCurrentIndex(self.model.index(0))
        self.status.setText(f"已解析 {sum(map(len, self.items.values()))} 项 · {len(sections)} 个分区")

    def switch(self, name):
        selected = {item["_vidora_url"] for item in self.selected()} if name == self.section else set()
        self.section = name
        for index in range(self.tabs.count()):
            tab = self.tabs.itemAt(index).widget()
            tab.setChecked(tab.text() == name)
        self.more.setToolTip(name)
        self.visible = list(self.items[name].values())
        self.model.setStringList([item.get("title") or item.get("id") or item["_vidora_url"] for item in self.visible])
        for index, item in enumerate(self.visible):
            if item["_vidora_url"] in selected:
                self.list.selectionModel().select(self.model.index(index), QItemSelectionModel.SelectionFlag.Select)
        self.selection_changed()

    def selected(self):
        return [self.visible[index.row()] for index in self.list.selectedIndexes() if index.row() < len(self.visible)]

    def selection_changed(self, *_):
        items = self.selected()
        self.selection.setText(f"已选 {len(items)} / {len(self.visible)} 项 · {self.section}" if self.visible else "未选择条目")
        self.enqueue_button.setText(f"加入队列 · {len(items)} 项" if items else "加入队列")
        self.enqueue_button.setEnabled(bool(items))
        youtube = bool(items) and all(is_youtube_url(item["_vidora_url"]) for item in items)
        self.contents["弹幕"].setEnabled(not youtube)
        self.contents["弹幕"].setToolTip("YouTube 不提供 B 站弹幕" if youtube else "")
        self.details_button.setEnabled(bool(items) and not self.format_busy and not self.installing_update)
        languages = sorted({lang for entry in items for lang in (entry.get("subtitles") or {})
                            if lang != "danmaku"})
        previous_language = self.subtitle_language.currentText()
        self.subtitle_language.clear()
        self.subtitle_language.addItems(["中文", "全部可用字幕", *languages])
        self.subtitle_language.setCurrentIndex(max(0, self.subtitle_language.findText(previous_language)))
        item = items[0] if len(items) == 1 else None
        self.video_formats = tracks(item, True) if item and item.get("_media_info") else []
        audio_formats = tracks(item, False) if item and item.get("_media_info") else []
        self.video.blockSignals(True)
        self.audio.blockSignals(True)
        self.video.clear()
        self.audio.clear()
        title = "自动最佳" if item and item.get("_media_info") else ""
        self.video.addItem(title, None)
        self.audio.addItem(title, None)
        for quality in dict.fromkeys(video_quality(track) or "未知画质" for track in self.video_formats):
            self.video.addItem(quality, quality)
        for track in audio_formats:
            parts = (f'{track["abr"]:g} kbps' if track.get("abr") else "",
                     track.get("acodec"), f'{track["asr"] / 1000:g} kHz' if track.get("asr") else "")
            self.audio.addItem(" · ".join(part for part in parts if part) or track["format_id"], track)
            self.audio.setItemData(self.audio.count() - 1, describe(track), Qt.ItemDataRole.ToolTipRole)
        self.video.blockSignals(False)
        self.audio.blockSignals(False)
        self.update_codecs(preserve=False)

    def update_codecs(self, _index=None, *, preserve=True):
        previous = self.codec.currentText() if preserve else ""
        quality = self.video.currentData()
        candidates = [track for track in self.video_formats
                      if quality is None or (video_quality(track) or "未知画质") == quality]
        by_codec = {}
        for track in candidates:
            by_codec.setdefault(codec_family(track.get("vcodec")), track)
        self.codec.blockSignals(True)
        self.codec.clear()
        self.codec.addItem("自动" if self.video.currentText() else "", candidates[0] if quality and candidates else None)
        for name, track in by_codec.items():
            self.codec.addItem(name, track)
            self.codec.setItemData(self.codec.count() - 1, describe(track), Qt.ItemDataRole.ToolTipRole)
        self.codec.setCurrentIndex(max(0, self.codec.findText(previous)))
        self.codec.blockSignals(False)
        self.update_media_info()

    def update_media_info(self, *_):
        for widget in self.media_values.values():
            widget.clear()
            widget.setToolTip("")
        items = self.selected()
        item = items[0] if len(items) == 1 else {}
        info = item.get("_media_info")
        url = item.get("_episode_cover") if item else self.series_cover
        if item and not url and not (item.get("_browse_section") == "正片" or item.get("_section")):
            url = (info or {}).get("thumbnail") or item.get("thumbnail")
        self.show_cover(url)
        if not info:
            return
        chosen = info.get("requested_formats") or [info]
        video = self.codec.currentData() or next((f for f in chosen if f.get("vcodec") not in (None, "none")), {})
        audio = self.audio.currentData() or next((f for f in chosen if f.get("acodec") not in (None, "none")), {})
        if not self.audio.currentData() and video.get("acodec") not in (None, "none"):
            audio = video
        streams = [video] if video is audio else [stream for stream in (video, audio) if stream]
        duration = info.get("duration")
        sizes = [stream.get("filesize") or stream.get("filesize_approx")
                 or (stream["tbr"] * duration * 125 if stream.get("tbr") and duration else None)
                 for stream in streams]
        if sizes and all(sizes):
            prefix = "约 " if any(not stream.get("filesize") for stream in streams) else ""
            self.media_values["大小"].setText(f"{prefix}{sum(sizes) / 1048576:.1f} MiB")
        if info.get("duration") is not None:
            seconds = int(info["duration"])
            self.media_values["时长"].setText(f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}")
        codecs = [f"{name} {codec}" for name, codec in (("视频", video.get("vcodec")),
                  ("音频", audio.get("acodec"))) if codec and codec != "none"]
        codec_summary = " / ".join(codecs)
        self.media_values["编码"].setText(codec_summary)
        self.media_values["编码"].setToolTip(codec_summary)

    def show_cover(self, url):
        if url and url.startswith("//"):
            url = "https:" + url
        if self.cover_url == url:
            return
        self.cover_url = url
        self.cover.set_cover(QPixmap())
        self.cover.setToolTip("")
        if not url or urlsplit(url).scheme not in ("https", "http"):
            return
        if url in self.cover_cache:
            self.cover.set_cover(self.cover_cache[url])
            return
        if url in self.loading_covers:
            return
        self.loading_covers.add(url)

        def fetch(_):
            request = Request(url, headers={"User-Agent": "Mozilla/5.0",
                                            "Referer": "https://www.bilibili.com/"})
            limit = 4 * 1024 * 1024
            with urlopen(request, timeout=8) as response:
                data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError("封面图片过大")
            return data

        def failed(_):
            self.loading_covers.discard(url)
            if self.cover_url == url:
                self.cover.setToolTip("封面加载失败")

        def display(data):
            pixmap = QPixmap()
            if not pixmap.loadFromData(data):
                failed(None)
                return
            self.loading_covers.discard(url)
            preview = pixmap.scaled(640, 440, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
            self.cover_cache[url] = preview
            if self.cover_url == url:
                self.cover.set_cover(preview)

        self.launch(fetch, display, failed)

    def inspect_formats(self):
        if self.installing_update:
            return
        items = self.selected()
        if not items:
            return
        pending = [item for item in items if not item.get("_media_info")
                   or item.get("_format_login") != self.login_for(item["_vidora_url"])]
        if not pending:
            return
        self.format_busy = True
        self.details_button.setEnabled(False)
        self.status.setText(f"正在查询 {len(pending)} 项格式")
        requests = [(item, self.login_for(item["_vidora_url"])) for item in pending]

        def query(progress):
            results = []
            for index, (item, login) in enumerate(requests, 1):
                try:
                    info = probe(item["_vidora_url"], login[0], details=True, browser=login[1])[0]
                    results.append((item, info, login))
                except Exception:
                    pass
                progress(f"格式查询 {index} / {len(pending)}")
            return results

        def done(results):
            for item, info, login in results:
                item["_format_login"] = login
                item["formats"] = info["formats"]
                item["subtitles"] = info.get("subtitles") or {}
                item["_media_info"] = info
            self.format_busy = False
            self.selection_changed()
            self.status.setText(f"格式查询完成 · 成功 {len(results)} / {len(pending)}")

        def failed(error):
            self.format_busy = False
            self.selection_changed()
            self.status.setText(error)
        self.launch(query, done, failed, self.status.setText)

    def enqueue(self):
        contents = tuple(name for name, enabled in self.contents.items() if enabled.isEnabled() and enabled.isChecked())
        if not contents:
            self.status.setText("请勾选至少一种下载内容。")
            return
        video, audio = self.codec.currentData(), self.audio.currentData()
        selector = "bv*+ba/b"
        if "视频" not in contents:
            selector = audio["format_id"] if audio else "ba"
        elif "音频" not in contents:
            if video and video.get("acodec") not in (None, "none"):
                self.status.setText("仅视频时请选择纯视频格式。")
                return
            selector = video["format_id"] if video else "bv"
        elif video:
            selector = video["format_id"]
            if video.get("acodec") in (None, "none"):
                selector += "+" + (audio["format_id"] if audio else "ba")
            elif audio:
                self.status.setText("请选择纯视频格式来搭配指定音轨。")
                return
        elif audio:
            selector = "bv+" + audio["format_id"]
        for item in self.selected():
            title = item.get("title") or item.get("id") or item["_vidora_url"]
            folder = Path(self.folder)
            if item.get("_group"):
                folder /= safe_name(item["_group"], 80)
            fields = {"序号": item.get("_number"), "合集标题": item.get("_group"),
                      "分P标题": item.get("_part_title")}
            if item.get("_video_title"):
                fields["视频标题"] = item["_video_title"]
            cookies, browser = self.login_for(item["_vidora_url"])
            job = Job(title, item["_vidora_url"], selector, str(folder), cookies, contents, self.subtitle_language.currentText(),
                      safe_name(item.get("_stem") or title), self.template, fields, item.get("_episode_cover"),
                      browser_cookies=browser)
            self.add_task(job, "待继续" if self.queue_paused else "等待中")
        self.persist()
        self.navigation.setCurrentRow(1)
        self.start_download()

    def add_task(self, job, status, files=None, error=""):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(job.title))
        self.table.setItem(row, 1, QTableWidgetItem(status))
        self.table.setItem(row, 3, QTableWidgetItem(""))
        bar = QProgressBar()
        bar.setValue(100 if files else 0)
        self.table.setCellWidget(row, 2, bar)
        self.tasks.append({"job": job, "status": status, "files": files or [], "error": error or ""})
        self.set_task(row, status)

    def queue_count(self):
        count = sum(task["status"] in ("等待中", "下载中", "待继续") for task in self.tasks)
        self.navigation.item(1).setText(f"下载队列  {count}" if count else "下载队列")

    def set_task(self, row, status):
        self.tasks[row]["status"] = status
        cell = self.table.item(row, 1)
        color = "#ae342f" if status == "失败" else (
            "#24735f" if status.startswith(("已完成", "已跳过")) else "#465a74"
        )
        cell.setForeground(QColor(color))
        if status == "失败":
            error = self.tasks[row]["error"]
            summary = f"失败 · {failure_reason(error)}"
            cell.setText(summary)
            cell.setToolTip(summary + "\n双击查看完整错误详情")
        else:
            cell.setText(status)
            cell.setToolTip("")
        self.queue_count()
        self.update_queue_controls()

    def update_queue_controls(self):
        waiting = sum(task["status"] in ("等待中", "待继续") for task in self.tasks)
        failed = sum(task["status"] == "失败" for task in self.tasks)
        self.pause_button.setEnabled(not self.queue_paused and bool(self.active or waiting))
        self.resume_button.setEnabled(self.queue_paused)
        self.retry_button.setEnabled(bool(failed))
        status = "派发已暂停 · 当前任务会继续" if self.queue_paused and self.active else (
            "派发已暂停" if self.queue_paused else (f"正在下载 {self.active} 项" if self.active else "队列就绪")
        )
        self.queue_status.setText(f"{status} · {waiting} 项待下载 · {failed} 项失败")

    def start_download(self):
        if self.queue_paused or self.installing_update:
            return
        waiting = (row for row, task in enumerate(self.tasks) if task["status"] == "等待中")
        for row in waiting:
            if self.active >= self.parallel:
                break
            self.start_task(row)

    def start_task(self, row):
        if self.shutdown_dialog:
            self.shutdown_dialog.reject()
        self.round_rows.add(row)
        self.active += 1
        self.set_task(row, "下载中")
        job = self.tasks[row]["job"]

        def run(progress):
            with cookie_snapshot(job.cookies) as snapshot:
                return download(replace(job, cookies=snapshot), lambda cookies: command(cookies, job.url, job.browser_cookies), progress)

        self.launch(run, lambda result: self.finish(row, *result),
                    lambda error: self.finish(row, [], "失败", error),
                    lambda value: self.progress(row, value), pool=self.download_workers)

    def progress(self, row, value):
        phase, _, transfer = value.partition("\t")
        percent, _, speed = transfer.partition("\t")
        self.table.item(row, 1).setText(phase)
        self.table.item(row, 1).setForeground(QColor("#2455ac"))
        self.table.item(row, 3).setText(speed if speed not in ("NA", "Unknown", "Unknown B/s") else "")
        bar = self.table.cellWidget(row, 2)
        try:
            amount = round(float(percent.rstrip("%")))
        except ValueError:
            bar.setRange(0, 0)
        else:
            bar.setRange(0, 100)
            bar.setValue(amount)

    def finish(self, row, files, status, error=""):
        self.active -= 1
        self.tasks[row].update(files=files, error=error)
        self.set_task(row, status)
        self.table.item(row, 3).setText("")
        bar = self.table.cellWidget(row, 2)
        bar.setRange(0, 100)
        bar.setValue(100 if files else 0)
        bar.setFormat("%p%")
        self.persist()
        self.start_download()
        if not self.active and not any(task["status"] in ("等待中", "待继续") for task in self.tasks):
            shutdown = self.shutdown_option.isChecked() and self.round_rows and all(
                self.tasks[index]["status"].startswith(("已完成", "已跳过"))
                and " · 无" not in self.tasks[index]["status"] for index in self.round_rows
            )
            self.round_rows.clear()
            self.shutdown_option.setChecked(False)
            if shutdown:
                self.confirm_shutdown()

    def confirm_shutdown(self):
        dialog = QMessageBox(self)
        self.shutdown_dialog = dialog
        dialog.setWindowTitle("关机倒计时")
        dialog.setStandardButtons(QMessageBox.StandardButton.Cancel)
        timer = QTimer(dialog)
        seconds = 30

        def next_second():
            nonlocal seconds
            if seconds == 0:
                dialog.accept()
                try:
                    subprocess.Popen(["shutdown.exe", "/s", "/t", "0"], creationflags=subprocess.CREATE_NO_WINDOW)
                except OSError as error:
                    self.queue_status.setText(f"无法关机：{error}")
                return
            dialog.setText(f"本轮下载全部成功，{seconds} 秒后关机。")
            seconds -= 1

        def finished(_):
            timer.stop()
            self.shutdown_dialog = None
            dialog.deleteLater()

        dialog.finished.connect(finished)
        timer.timeout.connect(next_second)
        next_second()
        dialog.open()
        timer.start(1000)

    def pause(self):
        self.queue_paused = True
        for row, task in enumerate(self.tasks):
            if task["status"] == "等待中":
                self.set_task(row, "待继续")
        self.update_queue_controls()
        self.persist()

    def resume(self):
        self.queue_paused = False
        for row, task in enumerate(self.tasks):
            if task["status"] == "待继续":
                self.set_task(row, "等待中")
        self.update_queue_controls()
        self.persist()
        self.start_download()

    def retry(self):
        status = "待继续" if self.queue_paused else "等待中"
        for row, task in enumerate(self.tasks):
            if task["status"] != "失败":
                continue
            task["error"] = ""
            bar = self.table.cellWidget(row, 2)
            bar.reset()
            bar.setValue(0)
            bar.setFormat("%p%")
            self.set_task(row, status)
        self.persist()
        self.start_download()

    def task_details(self, row, _):
        task = self.tasks[row]
        if task["status"] == "失败":
            dialog = QMessageBox(self)
            dialog.setWindowTitle("下载失败")
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.setText(failure_reason(task["error"]))
            dialog.setInformativeText(task["job"].title)
            if task["error"]:
                dialog.setDetailedText(task["error"])
            dialog.exec()
        elif task["files"]:
            self.open_path(Path(task["files"][0]).parent)

    def open_path(self, folder):
        try:
            os.startfile(folder)
        except OSError as error:
            QMessageBox.warning(self, "无法打开目录", str(error))

    def open_folder(self):
        try:
            Path(self.folder).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            QMessageBox.warning(self, "无法创建目录", str(error))
            return
        self.open_path(self.folder)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择保存目录", self.folder)
        if folder:
            self.remember_folder(folder)

    def remember_folder(self, folder):
        if not folder:
            return
        self.folder = str(Path(folder))
        normalized = os.path.normcase(self.folder)
        self.recent_folders = [self.folder] + [
            old for old in self.recent_folders if os.path.normcase(str(Path(old))) != normalized
        ][:4]
        self.folder_field.blockSignals(True)
        self.folder_field.clear()
        self.folder_field.addItems(self.recent_folders)
        self.folder_field.blockSignals(False)
        self.persist()

    def change_parallel(self, value):
        self.parallel = int(value)
        self.persist()
        self.start_download()

    def edit_template(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("文件命名模板")
        dialog.resize(500, 290)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("点击字段插入模板。用 / 建立子目录。"))
        field = QLineEdit(self.template)
        field.setPlaceholderText("留空使用默认命名")
        layout.addWidget(field)
        for offset in range(0, len(NAMING_FIELDS), 5):
            row = QHBoxLayout()
            for name in NAMING_FIELDS[offset:offset + 5]:
                row.addWidget(button(name, lambda _, key=name: field.insert("{" + key + "}")))
            row.addStretch()
            layout.addLayout(row)
        tools = QHBoxLayout()
        for name, value in (("子目录 /", "/"), ("横杠 -", " - "), ("下划线 _", "_"), ("空格", " ")):
            tools.addWidget(button(name, lambda _, text=value: field.insert(text)))
        tools.addStretch()
        tools.addWidget(button("恢复默认", field.clear))
        layout.addLayout(tools)
        preview = label("", "status")
        preview.setWordWrap(True)
        layout.addWidget(preview)
        example = {name: f"〔{name}〕" for name in NAMING_FIELDS}
        example.update({"序号": "P002", "视频标题": "示例视频", "分P标题": "第二集",
                        "画质": "1080p", "视频编码": "avc1", "音质": "128kbps"})

        def refresh(value):
            path = naming_path(value.strip(), "P002 - 第二集", example)
            preview.setText(f"示例：{path}.mp4")

        def save():
            value = field.text().strip()
            if any(name not in NAMING_FIELDS for name in NAMING_TOKEN.findall(value)):
                QMessageBox.warning(dialog, "文件命名", "请使用窗口中的可选字段。")
                return
            self.template = value
            self.template_label.setText(value or "默认命名")
            self.persist()
            dialog.accept()

        field.textChanged.connect(refresh)
        refresh(field.text())
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        actions.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        actions.accepted.connect(save)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        dialog.exec()

    def open_qr_login(self):
        try:
            import qrcode
        except ImportError:
            QMessageBox.warning(self, "扫码登录", "缺少二维码组件，请重新运行 VIdora-Qt.cmd。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("B 站扫码登录")
        dialog.setMinimumWidth(305)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("用哔哩哔哩 App 扫码并确认登录"))
        image = label("")
        image.setFixedSize(250, 250)
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(image, alignment=Qt.AlignmentFlag.AlignHCenter)
        note = label("正在准备二维码…", "status")
        note.setWordWrap(True)
        layout.addWidget(note)
        actions = QHBoxLayout()
        refresh = QPushButton("刷新二维码")
        actions.addWidget(refresh)
        actions.addStretch()
        actions.addWidget(button("取消", dialog.reject))
        layout.addLayout(actions)
        timer = QTimer(dialog)
        timer.setInterval(1800)
        session = None

        def valid(current):
            return current is session and dialog.isVisible()

        def failed(current, error):
            if valid(current):
                timer.stop()
                refresh.setEnabled(True)
                note.setText(error or "连接 B 站失败，请刷新后重试。")

        def poll():
            timer.stop()
            current = session
            if not valid(current):
                return

            def complete(status):
                if not valid(current):
                    return
                if status == 0:
                    path = self.state_path.with_name("bilibili-login.cookies.txt")
                    try:
                        current.save(path)
                    except OSError as error:
                        failed(current, f"无法保存 B 站登录状态：{error}")
                        return
                    self.cookies = str(path)
                    self.cookies_field.setText(self.cookies)
                    self.persist()
                    self.settings_feedback("B 站扫码登录成功，下次打开仍可使用。", "success")
                    dialog.accept()
                elif status == 86038:
                    failed(current, "二维码已过期，请刷新。")
                else:
                    note.setText("已扫码，请在手机上确认。" if status == 86090 else "等待扫码…")
                    timer.start()

            self.launch(lambda _: current.poll(), complete, lambda error: failed(current, error))

        def generate():
            nonlocal session
            timer.stop()
            image.clear()
            refresh.setEnabled(False)
            note.setText("正在准备二维码…")
            current = session = QRSession()

            def display(url):
                if not valid(current):
                    return
                qr = qrcode.QRCode(border=4)
                qr.add_data(url)
                qr.make(fit=True)
                matrix = qr.get_matrix()
                size = len(matrix)
                scale = max(1, 245 // size)
                pixmap = QPixmap(size * scale, size * scale)
                pixmap.fill(Qt.GlobalColor.white)
                painter = QPainter(pixmap)
                for row, values in enumerate(matrix):
                    for column, dark in enumerate(values):
                        if dark:
                            painter.fillRect(column * scale, row * scale, scale, scale, Qt.GlobalColor.black)
                painter.end()
                image.setPixmap(pixmap)
                refresh.setEnabled(True)
                note.setText("等待扫码…")
                timer.start()

            self.launch(lambda _: current.generate(), display, lambda error: failed(current, error))

        refresh.clicked.connect(generate)
        timer.timeout.connect(poll)
        def closed(_):
            nonlocal session
            session = None
            timer.stop()
            self.qr_dialog = None

        dialog.finished.connect(closed)
        dialog.setModal(True)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()
        # Retain the dialog until Qt finishes its asynchronous QR requests.
        self.qr_dialog = dialog
        generate()

    def login_for(self, url):
        if not is_youtube_url(url):
            return self.cookies, None
        return ("", self.youtube_browser) if self.youtube_browser else (self.youtube_cookies, None)

    def show_youtube_login(self):
        browser, _, profile = self.youtube_browser.partition(":")
        name = YOUTUBE_BROWSERS.get(browser, browser)
        if profile:
            name += f" · {profile}"
        self.youtube_cookies_field.setText(f"浏览器 · {name}" if browser else self.youtube_cookies)

    def settings_feedback(self, message, tone="info"):
        colors = {"info": ("#edf4ff", "#285897"), "success": ("#eaf7f0", "#205f46"),
                  "error": ("#fff1eb", "#8a3d21")}
        background, foreground = colors[tone]
        self.settings_banner.setStyleSheet(
            f"background:{background}; color:{foreground}; border-radius:6px; padding:6px 8px;"
        )
        self.settings_banner.setText(message)
        self.settings_banner.show()

    def choose_youtube_browser(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("从浏览器读取 YouTube 登录")
        layout = QVBoxLayout(dialog)
        hint = label("先在你选择的浏览器里登录 YouTube。")
        layout.addWidget(hint)
        form = QFormLayout()
        browser = OptionCombo()
        for argument, name in YOUTUBE_BROWSERS.items():
            browser.addItem(name, argument)
        existing, _, profile_name = self.youtube_browser.partition(":")
        browser.setCurrentIndex(max(0, browser.findData(existing)))
        profile = QLineEdit(profile_name)
        profile.setPlaceholderText("留空使用默认配置")
        form.addRow("浏览器", browser)
        form.addRow("配置文件", profile)
        layout.addLayout(form)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Save).setText("保存并测试")
        actions.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.youtube_browser = browser.currentData()
        name = profile.text().strip()
        if name:
            self.youtube_browser += ":" + name
        self.show_youtube_login()
        self.persist()
        self.test_youtube_login(saved=True)

    def choose_youtube_cookies(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 YouTube Cookies", "", "Cookies 文件 (*.txt);;所有文件 (*)")
        if path:
            self.youtube_cookies = path
            self.youtube_browser = ""
            self.show_youtube_login()
            self.persist()
            self.test_youtube_login(saved=True)

    def clear_youtube_cookies(self):
        self.youtube_test_id += 1
        self.youtube_cookies = ""
        self.youtube_browser = ""
        self.show_youtube_login()
        self.persist()
        self.settings_feedback("已清除 YouTube 登录配置，当前使用匿名模式。")

    def choose_cookies(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 Cookies", "", "Cookies 文件 (*.txt);;所有文件 (*)")
        if path:
            self.cookies = path
            self.cookies_field.setText(path)
            self.persist()

    def clear_cookies(self):
        managed = self.state_path.with_name("bilibili-login.cookies.txt")
        try:
            managed.unlink(missing_ok=True)
        except OSError as error:
            self.settings_feedback(f"无法清除扫码会话：{error}", "error")
            return
        self.cookies = ""
        self.cookies_field.clear()
        self.persist()
        self.settings_feedback("已清除 B 站登录配置，当前使用匿名模式。")

    def test_youtube_login(self, _checked=False, *, saved=False):
        # Watch Later requires authentication. Request only the playlist ID.
        url = "https://www.youtube.com/playlist?list=WL"
        cookies, browser = self.login_for(url)
        self.youtube_test_id += 1
        test_id = self.youtube_test_id
        if not cookies and not browser:
            self.settings_feedback("YouTube 当前使用匿名模式。")
            return
        prefix = "配置已保存，" if saved else ""
        self.settings_feedback(f"{prefix}正在测试 YouTube 登录状态…")

        def check(_):
            with cookie_snapshot(cookies) as snapshot:
                result = subprocess.run(
                    command(snapshot, url, browser) + [
                        "--flat-playlist", "--playlist-items", "1", "--print", "playlist:id", "--", url,
                    ],
                    capture_output=True, encoding="utf-8", errors="replace", timeout=35,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or "无法访问稍后观看列表")
            return "WL" in result.stdout.splitlines()

        def complete(valid):
            if test_id != self.youtube_test_id:
                return
            if valid:
                self.settings_feedback("YouTube 登录已验证。", "success")
            else:
                self.settings_feedback("未能确认 YouTube 登录，请检查所选浏览器或配置文件。", "error")

        def failed(error):
            if test_id != self.youtube_test_id:
                return
            reason = failure_reason(error)
            if browser and reason == "无法解密浏览器会话":
                name = YOUTUBE_BROWSERS.get(browser.partition(":")[0], "所选浏览器")
                reason = (f"yt-dlp 无法解密 {name} 的会话。可在 Firefox 登录 YouTube 后读取 Firefox，"
                          "或使用「导入文件」。")
            self.settings_feedback(f"YouTube 登录测试失败：{reason}", "error")

        self.launch(check, complete, failed)

    def test_cookies(self):
        path = self.cookies
        if not path:
            self.settings_feedback("B 站当前使用匿名模式。")
            return
        self.settings_feedback("正在测试 B 站登录状态…")

        def check(_):
            jar = MozillaCookieJar(path)
            jar.load(ignore_discard=True)
            request = Request("https://api.bilibili.com/x/web-interface/nav",
                              headers={"User-Agent": "Mozilla/5.0"})
            with build_opener(HTTPCookieProcessor(jar)).open(request, timeout=10) as response:
                return bool((json.load(response).get("data") or {}).get("isLogin"))

        self.launch(check, lambda valid: self.settings_feedback(
            "B 站登录已验证。" if valid else "B 站未识别到有效登录状态。",
            "success" if valid else "error"),
            lambda error: self.settings_feedback(f"B 站登录测试失败：{error}", "error"))

    def show_dependencies(self, _checked=False, *, first_launch=False):
        if self.dependency_dialog:
            self.dependency_dialog.raise_()
            self.dependency_dialog.activateWindow()
            return
        dialog = QDialog(self)
        self.dependency_dialog = dialog
        dialog.setWindowTitle("运行依赖检查")
        dialog.resize(670, 285)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("便携版外部依赖", "section"))
        table = QTableWidget(3, 4)
        table.setHorizontalHeaderLabels(["依赖", "检测结果", "用途", "安装入口"])
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.setColumnWidth(0, 122)
        table.setColumnWidth(1, 140)
        table.setColumnWidth(3, 185)
        table.verticalHeader().setDefaultSectionSize(38)
        layout.addWidget(table)
        notice = label("", "status")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        actions = QHBoxLayout()
        actions.addStretch()
        recheck = QPushButton("重新检查")
        actions.addWidget(recheck)
        actions.addWidget(button("关闭", dialog.accept))
        layout.addLayout(actions)

        def finished(_):
            self.dependency_dialog = None
            if first_launch:
                self.dependencies_seen = True
                self.persist()
                QTimer.singleShot(300, self, lambda: self.check_update(automatic=True))
            dialog.deleteLater()

        def check():
            recheck.setEnabled(False)
            notice.setText("正在检查系统 PATH 下的工具…")

            def done(rows):
                if self.dependency_dialog is not dialog:
                    return
                for row, (name, status, ready, purpose, links) in enumerate(rows):
                    for column, text in enumerate((name, status, purpose)):
                        item = QTableWidgetItem(text)
                        item.setToolTip(text)
                        if column == 1:
                            item.setForeground(QColor("#24735f" if ready else "#aa4630"))
                        table.setItem(row, column, item)
                    if ready:
                        table.removeCellWidget(row, 3)
                        continue
                    holder = QWidget()
                    buttons = QHBoxLayout(holder)
                    buttons.setContentsMargins(2, 2, 2, 2)
                    for title, url in links:
                        buttons.addWidget(button(title, lambda _, target=url: QDesktopServices.openUrl(QUrl(target))))
                    table.setCellWidget(row, 3, holder)
                notice.setText("依赖检查全部通过。" if all(row[2] for row in rows) else
                               "缺少的工具请按用途安装，并加入系统 PATH。安装后重启 VIdora 再检查。")
                recheck.setEnabled(True)

            def failed(error):
                if self.dependency_dialog is dialog:
                    notice.setText(f"依赖检查失败：{error}")
                    recheck.setEnabled(True)

            self.launch(lambda _: dependency_rows(), done, failed)

        dialog.finished.connect(finished)
        recheck.clicked.connect(check)
        dialog.open()
        check()

    def check_update(self, _checked=False, *, automatic=False):
        if self.checking_update or self.installing_update:
            return
        if self.latest_version and not automatic:
            self.offer_update()
            return
        self.checking_update = True
        if not automatic:
            self.settings_feedback("正在检查更新…")

        def check(_):
            with urlopen("https://pypi.org/pypi/yt-dlp/json", timeout=8) as response:
                return json.load(response)["info"]["version"]

        def done(latest):
            self.checking_update = False
            current = version("yt-dlp")
            if (re.fullmatch(r"\d+(?:\.\d+)+", latest)
                    and tuple(map(int, latest.split("."))) > tuple(map(int, current.split(".")))):
                self.latest_version = latest
                self.version_label.setText(f"yt-dlp {current} · 有更新")
                self.offer_update()
            elif not automatic:
                self.settings_feedback(f"yt-dlp {current} 已是最新版。")

        def failed(error):
            self.checking_update = False
            if not automatic:
                self.settings_feedback(f"检查更新失败：{error}", "error")

        self.launch(check, done, failed)

    def offer_update(self):
        if self.active or self.parse_busy or self.format_busy:
            self.settings_feedback("有新版可用，等解析和下载结束后可点击检查更新。")
            return
        latest = self.latest_version
        if getattr(sys, "frozen", False):
            self.settings_feedback(f"可用版本 {latest}。便携版的 yt-dlp 随应用包更新。")
            return
        if QMessageBox.question(self, "yt-dlp 更新", f"安装新版 {latest}？") != QMessageBox.StandardButton.Yes:
            return
        self.installing_update = True
        self.settings_feedback("正在更新 yt-dlp…")

        def install(_):
            result = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", f"yt-dlp=={latest}", "yt-dlp-ejs"],
                                    capture_output=True, encoding="utf-8", errors="replace",
                                    timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or result.stdout.strip())

        def finish(error=None):
            self.installing_update = False
            if error:
                self.settings_feedback(f"更新失败：{error}", "error")
            else:
                self.latest_version = None
                self.version_label.setText(f"yt-dlp {latest}")
                self.settings_feedback("更新已安装。", "success")
            self.start_download()

        self.launch(install, lambda _: finish(), finish)

    def persist(self, *_):
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            save_json(self.state_path, {
                "folder": self.folder, "folders": self.recent_folders, "parallel": self.parallel,
                "cookies": self.cookies, "youtube_cookies": self.youtube_cookies, "youtube_browser": self.youtube_browser,
                "template": self.template,
                "clipboard": self.clipboard.isChecked(), "queue_paused": self.queue_paused,
                "dependencies_seen": self.dependencies_seen,
                "tasks": [{**task, "job": asdict(task["job"])} for task in self.tasks],
            })
        except OSError as error:
            self.status.setText(f"无法保存设置：{error}")

    def closeEvent(self, event):
        if self.worker_signals or self.checking_update:
            QMessageBox.information(self, "任务正在运行", "请等待当前解析或下载结束后再关闭。")
            event.ignore()
            return
        if self.shutdown_dialog:
            self.shutdown_dialog.reject()
        self.persist()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
