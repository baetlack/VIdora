import re
import shutil
import subprocess


FFMPEG_DOWNLOAD = "https://ffmpeg.org/download.html#build-windows"
NODE_DOWNLOAD = "https://nodejs.org/en/download"
DENO_DOWNLOAD = "https://docs.deno.com/runtime/getting_started/installation/"


def executable_version(name, argument, pattern):
    executable = shutil.which(name)
    if not executable:
        return None, "未找到"
    try:
        result = subprocess.run(
            [executable, argument], capture_output=True, encoding="utf-8", errors="replace",
            timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None, "无法运行"
    match = re.search(pattern, result.stdout)
    if result.returncode or not match:
        return None, "无法识别版本"
    return match[1], ""


def dependency_rows():
    rows = []
    for program, purpose in (("ffmpeg", "合并音视频、转换媒体"), ("ffprobe", "读取、校验媒体流")):
        version, error = executable_version(program, "-version", rf"(?m)^{program} version\s+(\S+)")
        rows.append((program, version or error, bool(version), purpose, (("安装 FFmpeg 套件", FFMPEG_DOWNLOAD),)))

    found = []
    unavailable = []
    for program, pattern, minimum in (
        ("Node.js", r"(?m)^v(\d+\.\d+\.\d+)", (22, 0, 0)),
        ("Deno", r"(?m)^deno (\d+\.\d+\.\d+)", (2, 3, 0)),
    ):
        version, error = executable_version("node" if program == "Node.js" else "deno", "--version", pattern)
        if version and tuple(map(int, version.split("."))) >= minimum:
            found.append(f"{program} {version}")
        elif version or error != "未找到":
            unavailable.append(f"{program} {version} 版本过低" if version else f"{program} {error}")
    rows.append(("JavaScript 运行时", " / ".join(found) or "；".join(unavailable) or "未找到",
                 bool(found), "YouTube 完整解析，Node.js 或 Deno 二选一",
                 (("安装 Node.js", NODE_DOWNLOAD), ("安装 Deno", DENO_DOWNLOAD))))
    return rows
