"""Background map tiles for the local map view, fetched by the server.

The browser only talks to this loopback server, so the page keeps its strict
``default-src 'self'`` policy and the V-World key never reaches page source, logs or Git.

Key lookup order: ``INFRAAI_VWORLD_KEY`` environment variable, then the ``vworld_key`` entry
of the local map config (``--map-config``, default ``~/.config/infraai/map.json``). Without
a key only the OpenStreetMap street map is offered.

Licences (checked 2026-12, docs/planning/public-sewer-data.md):
- 브이월드 배경지도 WMTS (국토교통부 공간정보 오픈플랫폼): 공공누리 제1유형, 출처 표시, 무료,
  인증키 필요. 화면 표출 용도로 쓰며 영상 자체를 내려받아 재배포하지 않는다.
- OpenStreetMap 타일: ODbL 출처 표시, 타일 사용 정책상 대량 수집·선다운로드 금지.
"""
import json
import os
import threading
import urllib.error
import urllib.request
from collections import OrderedDict
from pathlib import Path

USER_AGENT = "infraAI-local-workbench/0.1 (+https://github.com/Park-chul1/infraAI)"
VWORLD = "https://api.vworld.kr/req/wmts/1.0.0/{key}/{layer}/{z}/{y}/{x}.{ext}"
PROVIDERS = {
    "vworld-satellite": {"label": "위성영상 (브이월드)", "layer": "Satellite", "ext": "jpeg",
                         "min_zoom": 6, "max_zoom": 19, "needs_key": True, "mime": "image/jpeg",
                         "attribution": "배경지도: 국토교통부 브이월드 위성영상 (공공누리 제1유형)"},
    "vworld-hybrid": {"label": "지명·도로 겹침 (브이월드)", "layer": "Hybrid", "ext": "png",
                      "min_zoom": 6, "max_zoom": 19, "needs_key": True, "mime": "image/png", "overlay": True,
                      "attribution": "국토교통부 브이월드 하이브리드 (공공누리 제1유형)"},
    "vworld-base": {"label": "일반지도 (브이월드)", "layer": "Base", "ext": "png",
                    "min_zoom": 6, "max_zoom": 19, "needs_key": True, "mime": "image/png",
                    "attribution": "배경지도: 국토교통부 브이월드 (공공누리 제1유형)"},
    "osm": {"label": "OpenStreetMap", "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "min_zoom": 0, "max_zoom": 19, "needs_key": False, "mime": "image/png",
            "attribution": "© OpenStreetMap contributors (ODbL)"},
}
DEFAULT_CONFIG = Path.home() / ".config/infraai/map.json"


def load_config(path=None):
    """Return {'vworld_key': str|None, 'vworld_referer': str|None}. Never logged."""
    config = {}
    path = Path(path) if path else DEFAULT_CONFIG
    if path.is_file():
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"지도 설정 파일을 읽을 수 없습니다: {path}") from exc
        if not isinstance(config, dict):
            raise ValueError(f"지도 설정 파일은 JSON 객체여야 합니다: {path}")
    key = os.environ.get("INFRAAI_VWORLD_KEY") or config.get("vworld_key")
    return {"vworld_key": key.strip() if isinstance(key, str) and key.strip() else None,
            "vworld_referer": config.get("vworld_referer")}


def _fetch(url, headers, timeout=10):
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.headers.get_content_type(), response.read(4 * 1024 * 1024)


class TileProxy:
    def __init__(self, config=None, fetch=_fetch, cache_size=2000):
        self.config = config or {"vworld_key": None}
        self._fetch = fetch
        self._cache = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()

    def providers(self):
        has_key = bool(self.config.get("vworld_key"))
        result = []
        for name, p in PROVIDERS.items():
            result.append({"id": name, "label": p["label"], "min_zoom": p["min_zoom"], "max_zoom": p["max_zoom"],
                           "overlay": p.get("overlay", False), "attribution": p["attribution"],
                           "available": has_key or not p["needs_key"],
                           "reason": None if has_key or not p["needs_key"] else
                           "브이월드 인증키가 없습니다. INFRAAI_VWORLD_KEY 또는 지도 설정 파일에 넣으세요."})
        return {"providers": result,
                "default": "vworld-satellite" if has_key else "osm"}

    def _url(self, provider, z, x, y):
        p = PROVIDERS[provider]
        if p["needs_key"]:
            return VWORLD.format(key=self.config["vworld_key"], layer=p["layer"], z=z, y=y, x=x, ext=p["ext"])
        return p["url"].format(z=z, x=x, y=y)

    def tile(self, provider, z, x, y):
        """Return (status, content_type, bytes). Raises KeyError for unknown provider."""
        p = PROVIDERS[provider]
        if p["needs_key"] and not self.config.get("vworld_key"):
            return 503, "application/json", "브이월드 인증키가 설정되지 않았습니다.".encode()
        if not (p["min_zoom"] <= z <= p["max_zoom"] and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            return 404, "application/json", "타일 범위 밖입니다.".encode()
        key = (provider, z, x, y)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return (200,) + self._cache[key]
        headers = {"User-Agent": USER_AGENT}
        if p["needs_key"] and self.config.get("vworld_referer"):
            headers["Referer"] = self.config["vworld_referer"]
        try:
            status, content_type, data = self._fetch(self._url(provider, z, x, y), headers)
        except urllib.error.HTTPError as error:
            return 502, "application/json", f"배경지도 서버 응답 {error.code}".encode()
        except (OSError, ValueError):
            # The URL holds the key: do not echo the exception text.
            return 502, "application/json", "배경지도 서버에 연결할 수 없습니다.".encode()
        if status != 200 or not content_type.startswith("image/"):
            return 502, "application/json", "배경지도 서버가 이미지를 보내지 않았습니다(인증키·등록 도메인 확인).".encode()
        with self._lock:
            self._cache[key] = (content_type, data)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return 200, content_type, data
