"""Zotero 로컬 API(읽기 전용)와 Better BibTeX JSON-RPC 접근."""

from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx


class ZoteroError(RuntimeError):
    pass


class Zotero:
    def __init__(self, base: str = "http://localhost:23119", timeout: float = 10.0):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self._cache: tuple[float, list[dict]] | None = None

    # ---- 저수준 ----
    def _get(self, path: str, **params):
        try:
            r = httpx.get(f"{self.base}{path}", params=params, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise ZoteroError(
                f"Zotero에 연결할 수 없습니다({self.base}). Zotero를 실행하고 "
                "설정 > 고급 > '이 컴퓨터의 다른 응용 프로그램이 Zotero와 통신하도록 허용'을 켜세요."
            ) from e
        if r.status_code != 200:
            raise ZoteroError(f"Zotero 로컬 API 응답 {r.status_code}: {path}")
        return r

    def _rpc(self, method: str, params: list):
        try:
            r = httpx.post(
                f"{self.base}/better-bibtex/json-rpc",
                json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1},
                timeout=self.timeout,
            )
            data = r.json()
        except Exception as e:  # BBT가 없을 수 있음
            raise ZoteroError("Better BibTeX JSON-RPC를 쓸 수 없습니다.") from e
        if "error" in data:
            raise ZoteroError(f"Better BibTeX 오류: {data['error']}")
        return data.get("result")

    # ---- 상태 ----
    def ping(self) -> dict:
        info = {"local_api": False, "bbt": False, "version": "", "items": 0}
        try:
            r = self._get("/api/users/0/items/top", limit=1)
            info["local_api"] = True
            info["version"] = r.headers.get("X-Zotero-Version", "")
            info["items"] = int(r.headers.get("Total-Results", 0))
        except ZoteroError as e:
            info["error"] = str(e)
            return info
        try:
            r = httpx.get(f"{self.base}/better-bibtex/cayw", params={"probe": "true"}, timeout=5)
            info["bbt"] = r.status_code == 200
        except httpx.HTTPError:
            pass
        return info

    # ---- 항목 ----
    def all_items(self, max_age: float = 30.0) -> list[dict]:
        if self._cache and time.time() - self._cache[0] < max_age:
            return self._cache[1]
        items: list[dict] = []
        start = 0
        while True:
            r = self._get("/api/users/0/items/top", format="json", limit=100, start=start)
            batch = r.json()
            items.extend(batch)
            total = int(r.headers.get("Total-Results", len(items)))
            start += len(batch)
            if not batch or start >= total:
                break
        self._cache = (time.time(), items)
        return items

    @staticmethod
    def citekey_of(item: dict) -> str:
        d = item.get("data", {})
        if d.get("citationKey"):
            return d["citationKey"]
        m = re.search(r"Citation Key:\s*(\S+)", d.get("extra") or "")
        return m.group(1) if m else ""

    def find(self, ref: str) -> dict | None:
        """citekey 또는 8자리 항목 키로 항목을 찾는다."""
        ref = ref.strip().lstrip("@")
        for it in self.all_items():
            if it.get("key") == ref or self.citekey_of(it) == ref:
                return it
        low = ref.lower()
        for it in self.all_items():
            if self.citekey_of(it).lower() == low:
                return it
        return None

    def suggest(self, ref: str, n: int = 5) -> list[str]:
        import difflib

        keys = [self.citekey_of(it) for it in self.all_items() if self.citekey_of(it)]
        return difflib.get_close_matches(ref, keys, n=n, cutoff=0.4)

    def collection_items(self, name_or_key: str) -> list[dict]:
        cols = self._get("/api/users/0/collections", format="json", limit=100).json()
        key = None
        for c in cols:
            if c["key"] == name_or_key or c["data"]["name"] == name_or_key:
                key = c["key"]
                break
        if key is None:
            for c in cols:
                if name_or_key.lower() in c["data"]["name"].lower():
                    key = c["key"]
                    break
        if key is None:
            names = ", ".join(c["data"]["name"] for c in cols)
            raise ZoteroError(f"컬렉션 '{name_or_key}'을 찾지 못했습니다. 있는 컬렉션: {names}")
        return [it for it in self.all_items() if key in it.get("data", {}).get("collections", [])]

    # ---- CSL 참고문헌 ----
    def bib(self, item_key: str, style: str, locale: str = "en-US") -> str:
        """Zotero의 CSL 처리기로 항목 하나의 참고문헌을 만든다. style은 CSL ID(ieee, apa, nature …)."""
        import html

        try:
            r = httpx.get(f"{self.base}/api/users/0/items", timeout=30,
                          params={"itemKey": item_key, "format": "bib", "style": style, "locale": locale})
        except httpx.HTTPError as e:
            raise ZoteroError(f"Zotero에 연결할 수 없습니다({self.base}).") from e
        if r.status_code != 200:
            raise ZoteroError(
                f"CSL 스타일 '{style}'을 쓸 수 없습니다. zotero.org/styles에서 스타일 ID를 확인하세요"
                "(예: ieee, apa, nature, elsevier-harvard, american-physics-society)."
            )
        text = html.unescape(re.sub(r"<[^>]+>", "", r.text))
        return re.sub(r"\s+", " ", text).strip()

    # ---- 첨부 PDF ----
    def pdf_paths(self, item: dict) -> list[Path]:
        paths: list[Path] = []
        ck = self.citekey_of(item)
        if ck:
            try:
                for att in self._rpc("item.attachments", [ck]) or []:
                    p = att.get("path")
                    if p and p.lower().endswith(".pdf") and Path(p).is_file():
                        paths.append(Path(p))
            except ZoteroError:
                pass
        if paths:
            return paths
        try:
            children = self._get(f"/api/users/0/items/{item['key']}/children", format="json").json()
        except ZoteroError:
            return paths
        for ch in children:
            d = ch.get("data", {})
            if d.get("itemType") == "attachment" and d.get("contentType") == "application/pdf":
                try:
                    url = self._get(f"/api/users/0/items/{ch['key']}/file/view/url").text.strip()
                    p = Path(unquote(urlparse(url).path).lstrip("/"))
                    if p.is_file():
                        paths.append(p)
                except ZoteroError:
                    continue
        return paths


def select_link(item: dict) -> str:
    return f"zotero://select/library/items/{item['key']}"
