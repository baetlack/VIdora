import hashlib
import json
import re
import subprocess
import threading
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from datetime import datetime
from glob import escape as glob_escape
from pathlib import Path
from tempfile import NamedTemporaryFile


PUBLISH_LOCK = threading.Lock()
RESERVED = set()
MEDIA_FIELDS = ("format_id", "ext", "width", "height", "fps", "vcodec", "acodec",
                "tbr", "abr", "asr", "audio_channels", "filesize", "dynamic_range")


def save_json(path, value):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def safe_name(value, limit=100):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    if re.match(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", value):
        value = "_" + value
    return value[:limit].rstrip(" .") or "视频"


NAMING_FIELDS = ("序号", "合集标题", "视频标题", "分P标题", "视频分区", "音质", "画质", "视频编码",
                 "视频发布时间", "avid", "bvid", "cid", "UP主ID", "UP主昵称")
NAMING_TOKEN = re.compile(r"\{([^{}]+)\}")


def naming_path(template, fallback, fields):
    if not template:
        return Path(fallback)
    components = []
    for part in template.split("/"):
        rendered = NAMING_TOKEN.sub(lambda match: str(fields.get(match[1]) or ""), part).strip(" .")
        if rendered:
            components.append(safe_name(rendered, 85))
    return Path(*components) if components else Path(fallback)


def media_naming_fields(info, formats):
    video = next((track for track in formats if track.get("vcodec") not in (None, "none")), {})
    audio = next((track for track in formats if track.get("acodec") not in (None, "none")), {})
    day = info.get("upload_date")
    match = re.search(r"(BV[0-9A-Za-z]+)", str(info.get("id") or ""))
    archive = next((re.fullmatch(r"bilibili (\d+)_part\d+", value)
                    for value in info.get("_old_archive_ids") or ()
                    if re.fullmatch(r"bilibili (\d+)_part\d+", value)), None)
    danmaku = (info.get("subtitles") or {}).get("danmaku") or []
    cid = re.fullmatch(r"https?://comment\.bilibili\.com/(\d+)\.xml",
                       danmaku[0].get("url", "")) if danmaku else None
    return {
        "视频标题": info.get("title"),
        "视频分区": "、".join(info.get("categories") or []),
        "音质": f'{audio["abr"]:g}kbps' if audio.get("abr") else audio.get("acodec"),
        "画质": f'{video["height"]}p' if video.get("height") else video.get("resolution"),
        "视频编码": video.get("vcodec"),
        "视频发布时间": datetime.strptime(day, "%Y%m%d").strftime("%Y-%m-%d") if day else "",
        "avid": info.get("aid") or (archive[1] if archive else None),
        "bvid": match[1] if match else "",
        "cid": info.get("cid") or (cid[1] if cid else None),
        "UP主ID": info.get("uploader_id"),
        "UP主昵称": info.get("uploader"),
    }


def subtitle_languages(info, preference):
    languages = [key for key in (info.get("subtitles") or {}) if key != "danmaku"]
    if preference == "全部可用字幕":
        return languages
    if preference != "中文":
        return [preference] if preference in languages else []
    for code in ("zh-hans", "zh-cn", "ai-zh", "zh", "zh-hant", "zh-tw", "zh-hk"):
        for language in languages:
            if language.lower().replace("_", "-") == code:
                return [language]
    return []


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"size": path.stat().st_size, "sha256": digest.hexdigest()}


def verified(folder, records):
    if not records:
        return False
    try:
        return all(record["size"] > 0 and fingerprint(folder / name) == record
                   for name, record in records.items())
    except OSError:
        return False


def ass_time(seconds):
    ticks = max(0, round(seconds * 100))
    return f"{ticks // 360000}:{ticks // 6000 % 60:02d}:{ticks // 100 % 60:02d}.{ticks % 100:02d}"


def render_danmaku(xml_path, ass_path):
    comments = []
    for element in ET.parse(xml_path).getroot().iter("d"):
        fields = element.get("p", "").split(",")
        try:
            start, mode, color = float(fields[0]), int(fields[1]), int(fields[3])
        except (IndexError, ValueError):
            continue
        if 0 <= start < 1_000_000 and mode in (1, 4, 5, 6) and element.text:
            comments.append((start, mode, color, element.text))
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,42,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lanes = {1: [0] * 12, 4: [0] * 5, 5: [0] * 5}
    with ass_path.open("w", encoding="utf-8") as output:
        output.write(header)
        for start, mode, color, text in sorted(comments):
            pool = lanes[1 if mode == 6 else mode]
            lane = min(range(len(pool)), key=pool.__getitem__)
            if pool[lane] > start:
                continue
            duration = 7 if mode in (1, 6) else 4
            pool[lane] = start + duration
            text = text.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
            text = " ".join(text.splitlines())
            y = 35 + lane * 48
            if mode in (1, 6):
                ends = (1920, -max(120, len(text) * 44))
                left, right = ends if mode == 1 else ends[::-1]
                position = fr"\move({left},{y},{right},{y})"
            else:
                y = 1030 - lane * 48 if mode == 4 else y
                position = fr"\an8\pos(960,{y})"
            bgr = (color & 255) << 16 | (color & 65280) | (color >> 16 & 255)
            output.write(f"Dialogue: 0,{ass_time(start)},{ass_time(start + duration)},Default,,0,0,0,,"
                         + "{" + position + fr"\c&H{bgr:06X}&" + "}" + text + "\n")


def fetch_episode_cover(url, folder):
    if url.startswith("//"):
        url = "https:" + url
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("无效的分集封面地址。")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"})
    limit = 12 * 1024 * 1024
    with urlopen(request, timeout=15) as response:
        data = response.read(limit + 1)
    if data.startswith(b"\xff\xd8"):
        ext = "jpg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        ext = "webp"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        ext = "gif"
    else:
        raise RuntimeError("分集封面返回的内容不是可识别的图片。")
    if len(data) > limit:
        raise RuntimeError("分集封面超过 12 MiB。")
    path = folder / f"payload.{ext}"
    path.write_bytes(data)
    return path


def download(job, command, progress, launch=subprocess.Popen):
    progress("正在获取媒体信息")
    base = command(job.cookies) + ["--no-playlist"]
    media = any(kind in job.contents for kind in ("视频", "音频"))
    selection = ["-f", job.selector] if media else []
    with launch(
        base + selection + ["--list-subs", "--dump-single-json", "--", job.url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise RuntimeError("确认下载信息超时。") from None
        if process.returncode or not stdout.strip():
            raise RuntimeError(stderr.strip() or "无法确认下载信息。")
    # --list-subs can emit a text table before the JSON.
    info = json.loads(stdout.strip().splitlines()[-1])
    identity = [info.get(key) for key in ("extractor_key", "id", "title", "duration", "timestamp", "uploader_id")]
    formats = info.get("requested_formats") or [info]
    identity += [[{key: track.get(key) for key in MEDIA_FIELDS} for track in formats] if media else []]
    fields = media_naming_fields(info, formats if media else [])
    fields.update(job.naming_fields or {})
    relative = naming_path(job.naming_template, job.stem, fields)
    folder = Path(job.folder) / relative.parent
    folder.mkdir(parents=True, exist_ok=True)
    requested = {}
    if media:
        requested["media"] = []
    notes = []
    if "字幕" in job.contents:
        languages = subtitle_languages(info, job.language)
        requested.update({f"sub:{language}": ["--write-subs", "--sub-langs", re.escape(language)] for language in languages})
        if not languages:
            notes.append("无所选字幕")
    episode_cover = job.episode_cover
    if "封面" in job.contents:
        if episode_cover or info.get("thumbnail"):
            requested["cover"] = ["--write-thumbnail"]
        else:
            notes.append("无封面")
    if "弹幕" in job.contents:
        if "danmaku" in (info.get("subtitles") or {}):
            requested["chat"] = ["--write-subs", "--sub-langs", "danmaku"]
        else:
            notes.append("无弹幕")
    if not requested:
        raise RuntimeError("、".join(notes) or "没有可下载的内容。")

    # Reserve a name until publishing completes. The lock is only held for disk bookkeeping.
    with PUBLISH_LOCK:
        index = 1
        while True:
            stem = relative.name if index == 1 else f"{relative.name} ({index})"
            manifest = folder / (stem + ".vidora.json")
            record = read_json(manifest, {})
            if record.get("identity") == identity and isinstance(record.get("artifacts"), dict) and manifest not in RESERVED:
                break
            if manifest not in RESERVED and not any(folder.glob(glob_escape(stem) + ".*")):
                record = {"identity": identity, "artifacts": {}}
                break
            index += 1
        RESERVED.add(manifest)
    try:
        result_paths = []
        changed = False
        stage_key = hashlib.sha256(json.dumps([stem, identity], ensure_ascii=False).encode("utf-8")).hexdigest()
        stage = folder / ".vidora-staging" / stage_key
        for kind, options in requested.items():
            existing = record["artifacts"].get(kind, {})
            cover_matches = kind != "cover" or record.get("episode_cover") == episode_cover
            if cover_matches and verified(folder, existing):
                result_paths.extend(str(folder / name) for name in existing)
                continue
            if kind == "media":
                phase = "正在下载视频" if "视频" in job.contents else "正在下载音频"
            elif kind == "cover":
                phase = "正在下载封面"
            elif kind == "chat":
                phase = "正在下载弹幕"
            else:
                phase = "正在下载字幕"
            progress(phase)
            output_dir = stage / hashlib.sha256(kind.encode("utf-8")).hexdigest()[:16]
            output_dir.mkdir(parents=True, exist_ok=True)
            args = base + [
                "--newline", "--progress", "--progress-delta", "0.4",
                "--progress-template", "download:V_PROGRESS %(info.vcodec)s|%(progress._percent_str)s|%(progress._speed_str)s",
                "--progress-template", "postprocess:V_POST %(progress.postprocessor)s %(progress.status)s",
                "--windows-filenames", "--continue", "--no-overwrites", "-P", str(output_dir), "-o", "payload.%(ext)s",
            ]
            if kind == "media":
                exact = "+".join(track["format_id"] for track in formats)
                args += ["-f", exact, "--merge-output-format", "mp4/mkv", "--no-simulate",
                         "--print", "after_move:V_DONE %(filepath)s"]
            else:
                args += ["--skip-download", *options]
            args += ["--", job.url]
            if kind == "cover" and episode_cover:
                files = [fetch_episode_cover(episode_cover, output_dir)]
            else:
                tail = []
                media_output = None
                with launch(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, encoding="utf-8", errors="replace",
                                      creationflags=subprocess.CREATE_NO_WINDOW) as process:
                    for line in process.stdout:
                        line = line.strip()
                        if line.startswith("V_PROGRESS "):
                            codec, separator, transfer = line[11:].partition("|")
                            if separator and kind == "media":
                                phase = "正在下载音频" if codec == "none" else (
                                    "正在下载视频" if codec not in ("", "NA") else phase)
                            if separator:
                                percent, _, speed = transfer.partition("|")
                                progress(f"{phase}\t{percent.strip()}\t{speed.strip()}")
                        elif line.casefold() == "v_post merger started":
                            progress("正在合并音视频")
                        elif line.startswith("V_DONE "):
                            media_output = Path(line[7:])
                        elif line:
                            tail = (tail + [line])[-12:]
                    if process.wait():
                        raise RuntimeError("\n".join(tail) or "下载失败")
                files = [path for path in output_dir.glob("payload.*")
                         if path.is_file() and path.stat().st_size
                         and not re.search(r"\.(?:part(?:-Frag\d+)?|ytdl|temp)$", path.name)]
            if kind == "media":
                files = [media_output] if media_output in files else []
            if kind == "chat":
                xml = next((path for path in files if path.suffix == ".xml"), None)
                if xml is None:
                    raise RuntimeError("未下载到可转换的 XML 弹幕。")
                ass = output_dir / "payload.ass"
                progress("正在转换弹幕")
                render_danmaku(xml, ass)
                files = [ass]
            if not files:
                raise RuntimeError("\n".join(tail) or "未找到输出文件。")
            records = {}
            for source in files:
                suffix = source.name.removeprefix("payload")
                target = folder / (stem + suffix)
                collision = 2
                while target.exists():
                    target = folder / f"{stem} ({collision}){suffix}"
                    collision += 1
                digest = fingerprint(source)
                source.rename(target)
                records[target.name] = digest
                result_paths.append(str(target))
            record["artifacts"][kind] = records
            if kind == "cover":
                record["episode_cover"] = episode_cover
            save_json(manifest, record)
            changed = True
            for path in output_dir.iterdir():
                if path.is_file():
                    path.unlink()
            output_dir.rmdir()
        if stage.exists() and not any(stage.iterdir()):
            stage.rmdir()
        if stage.parent.exists():
            with PUBLISH_LOCK:
                try:
                    stage.parent.rmdir()
                except OSError:
                    pass
        label = "已完成" if changed else "已跳过 · 已验证文件"
        return result_paths, label + (" · " + "、".join(notes) if notes else "")
    finally:
        with PUBLISH_LOCK:
            RESERVED.discard(manifest)
