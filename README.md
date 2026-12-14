# VIdora

VIdora 是面向 Windows x64 的桌面下载工具，支持 B 站视频、合集和番剧分区，以及 YouTube 单视频和播放列表。

本项目的代码、界面和文档由 OpenAI Codex 根据开发者的需求和反馈生成并迭代。

## 核心思路

先列出可下载条目，再按需解析时长、大小、画质、音质和编码。yt-dlp 负责解析和下载，FFmpeg 按需合并音视频。队列支持暂停派发、失败重试和重启后手动继续。

B 站支持扫码和导入 Cookies。YouTube 默认匿名，可按需读取浏览器会话或导入 Cookies。

## 环境与依赖

| 项目 | 说明 |
| --- | --- |
| 适用系统 | Windows x64 |
| 开发环境 | Windows 11 x64、PowerShell、Python 3.12.5 |
| 界面与打包 | PySide6 Essentials、Qt Widgets、PyInstaller |
| 便携包内置 | Python、Qt、yt-dlp、yt-dlp-ejs、qrcode |
| 外部依赖 | FFmpeg、FFprobe。YouTube 完整解析需要 Node.js 或 Deno，二选一 |

## 使用便携版

1. 完整解压 Windows x64 便携包，双击 VIdora.exe。将 _internal 文件夹保留在旁边。
2. 首次启动会检查外部依赖。按提示安装并加入系统 PATH，重启后可在「设置 → 检查依赖」复查。
3. 粘贴链接并点击「搜索」。选择条目后可查询媒体信息、指定格式，再加入下载队列。

## 从源码运行与构建

安装 Python 3.12，在项目目录先运行 setup.cmd，再运行 VIdora-Qt.cmd。便携版使用以下命令构建，产物位于 dist/VIdora。

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller VIdora.spec
```
