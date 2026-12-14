"""Bilibili's browser QR sign-in flow."""
import json
from http.cookiejar import MozillaCookieJar
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener


PASSPORT = "https://passport.bilibili.com/x/passport-login/web/qrcode"
NAV = "https://api.bilibili.com/x/web-interface/nav"


def request_json(opener, url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"})
    with opener.open(request, timeout=10) as response:
        return json.load(response)


class QRSession:
    def __init__(self):
        self.cookies = MozillaCookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))
        self.key = ""

    def generate(self):
        response = request_json(self.opener, PASSPORT + "/generate")
        data = response.get("data") or {}
        url = data.get("url") or ""
        host = urlsplit(url).hostname or ""
        if response.get("code") != 0 or not data.get("qrcode_key") or not (
            urlsplit(url).scheme == "https" and host.endswith(".bilibili.com")
        ):
            raise RuntimeError("B 站未返回有效的登录二维码。")
        self.key = data["qrcode_key"]
        return url

    def poll(self):
        response = request_json(self.opener, PASSPORT + "/poll?" + urlencode({"qrcode_key": self.key}))
        if response.get("code") != 0:
            raise RuntimeError("B 站暂时无法查询扫码状态。")
        status = (response.get("data") or {}).get("code")
        if status == 0:
            nav = request_json(self.opener, NAV)
            if not (nav.get("data") or {}).get("isLogin"):
                raise RuntimeError("扫码已确认，但 B 站未验证到有效会话。请刷新二维码后重试。")
        if status not in (0, 86038, 86090, 86101):
            raise RuntimeError("B 站返回了未知的扫码状态。")
        return status

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            self.cookies.save(str(temporary), ignore_discard=True)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
