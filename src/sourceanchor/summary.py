"""공부 노트의 '한 장 요약' 이미지: Claude가 그린 SVG를 검사해 저장하고, PNG로 렌더링해 공부 노트에 끼워 넣는다.

이미지 내용(문장·수치)은 Claude가 공부 노트에서 원문과 대조한 것만 쓴다. 이 모듈은 파일을 안전하게 저장하고
보이게 만드는 일만 한다. PNG 렌더링은 설치된 Edge/Chrome의 headless 스크린샷을 쓰고, 없으면 SVG를 그대로 넣는다.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .config import Config

WIDTH, HEIGHT = 1600, 1120  # 권장 캔버스(가로형). SVG의 width/height가 있으면 그것을 따른다.

GUIDE = (
    "가로 1600×1120, 흰 배경, 글꼴 'Malgun Gothic','Apple SD Gothic Neo','Noto Sans KR',sans-serif. "
    "맨 위 제목 띠(주제 + 한 줄 정의). 1행: 무엇을 하나(개념 그림) · 왜 필요한가 · 핵심 수치/식. "
    "2행: 핵심 흐름이나 구조(단계 상자와 화살표). 3행: 조건·비교 · 방법 · 한계 · 내 연구 연결 카드. "
    "맨 아래 출처 줄(약어 = 논문). 모든 수치 옆에 (약어 p.N)을 붙이고, 공부 노트에서 원문과 대조한 것만 쓴다. "
    "실제 데이터가 아닌 그림(곡선 모양·위성 배치 등)은 '개념도'라고 적는다. 글자는 14px 이상, 한 줄 26자 안팎에서 tspan으로 줄을 나눈다."
)

_BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
_WHICH = ["msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"]
_SVG_NS = "{http://www.w3.org/2000/svg}"


def check_svg(svg: str) -> tuple[int, int]:
    """SVG가 그림 한 장으로 안전한지 확인하고 (가로, 세로)를 돌려준다. 문제가 있으면 ValueError."""
    s = svg.strip()
    if not s.startswith("<svg"):
        raise ValueError("SVG는 '<svg'로 시작해야 합니다(XML 선언·HTML 없이 그림 하나만).")
    if len(s) > 400_000:
        raise ValueError("SVG가 너무 큽니다(400 KB 초과). 장식을 줄이세요.")
    try:
        root = ET.fromstring(s)
    except ET.ParseError as e:
        raise ValueError(f"SVG를 XML로 읽지 못했습니다: {e}") from e
    if root.tag not in (f"{_SVG_NS}svg", "svg"):
        raise ValueError("맨 바깥 요소가 <svg>가 아닙니다.")
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in ("script", "foreignobject", "iframe"):
            raise ValueError(f"<{tag}>는 쓸 수 없습니다. 도형·글자만으로 그리세요.")
        for k, v in el.attrib.items():
            name = k.split("}")[-1].lower()
            if name.startswith("on"):
                raise ValueError(f"이벤트 속성({name})은 쓸 수 없습니다.")
            if name == "href" and re.match(r"\s*(https?:|data:|file:|javascript:)", v, re.I):
                raise ValueError("외부 링크·내장 파일(href)은 쓸 수 없습니다. 같은 SVG 안의 #id만 참조하세요.")
    return _size(root)


def _num(v: str | None) -> float | None:
    m = re.match(r"\s*([0-9.]+)\s*(px)?\s*$", v or "")
    return float(m.group(1)) if m else None


def _size(root: ET.Element) -> tuple[int, int]:
    w, h = _num(root.get("width")), _num(root.get("height"))
    if not (w and h) and root.get("viewBox"):
        parts = root.get("viewBox", "").replace(",", " ").split()
        if len(parts) == 4:
            w, h = float(parts[2]), float(parts[3])
    return int(w or WIDTH), int(h or HEIGHT)


def browser_path(cfg: Config) -> str:
    """PNG 렌더링에 쓸 브라우저. 설정의 'browser'가 먼저, 없으면 흔한 설치 위치와 PATH에서 찾는다."""
    want = str(cfg.raw.get("browser") or "").strip()
    if want:
        return want if Path(want).is_file() else ""
    for p in _BROWSERS:
        if Path(p).is_file():
            return p
    for name in _WHICH:
        if found := shutil.which(name):
            return found
    return ""


def render_png(cfg: Config, svg_path: Path, png_path: Path, size: tuple[int, int], scale: int = 2) -> str:
    """headless 브라우저로 SVG를 PNG로 찍는다. 성공하면 '', 실패하면 이유."""
    exe = browser_path(cfg)
    if not exe:
        return "Edge/Chrome을 찾지 못했습니다(설정 'browser'에 실행 파일 경로를 적으면 씁니다)"
    w, h = size
    # 브라우저가 끝난 뒤에도 잠깐 프로필 캐시 파일을 잡고 있어 Windows에서 지우기가 실패할 수 있다.
    # PNG는 이미 만들어졌으므로 정리 실패로 작업 전체를 멈추지 않는다.
    with tempfile.TemporaryDirectory(prefix="sa-render-", ignore_cleanup_errors=True) as prof:
        out = Path(prof) / "shot.png"
        cmd = [exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
               f"--force-device-scale-factor={scale}", f"--window-size={w},{h}",
               f"--user-data-dir={prof}", f"--screenshot={out}", svg_path.resolve().as_uri()]
        try:
            subprocess.run(cmd, capture_output=True, timeout=90, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"브라우저 실행 실패: {e}"
        # Windows의 Edge는 실행 파일이 곧바로 끝나고 다른 프로세스가 그림을 쓴다. 파일이 다 써질 때까지 기다린다.
        deadline, last = time.monotonic() + 60, -1
        while time.monotonic() < deadline:
            size_now = out.stat().st_size if out.is_file() else -1
            if size_now > 1000 and size_now == last:
                break
            last = size_now
            time.sleep(0.5)
        else:
            return "브라우저가 60초 안에 PNG를 만들지 못했습니다"
        shutil.copyfile(out, png_path)
    return ""


def embed(note: Path, image_name: str, svg_name: str) -> bool:
    """공부 노트의 '한눈에 보기'(첫 [!abstract] 칸) 바로 아래, 없으면 제목 아래에 이미지를 넣는다. 이미 있으면 그대로 둔다."""
    text = note.read_text(encoding="utf-8")
    if f"![[{image_name}]]" in text:
        return False
    block = [f"![[{image_name}]]",
             "*한 장 요약. 수치와 쪽 번호는 이 노트에서 원문과 대조한 것만 썼다."
             + (f" 원본(고칠 수 있는 파일): [[{svg_name}]]*" if svg_name != image_name else "*"), ""]
    lines = text.split("\n")
    at = None
    for i, ln in enumerate(lines):
        if ln.startswith("> [!abstract]"):
            j = i + 1
            while j < len(lines) and lines[j].startswith(">"):
                j += 1
            at = j
            break
    if at is None:
        at = next((i + 1 for i, ln in enumerate(lines) if ln.startswith("# ")), 0)
    # 끼워 넣는 자리 앞뒤로 빈 줄 하나씩
    lines[at:at] = ([""] if at and lines[at - 1].strip() else []) + block
    note.write_text("\n".join(lines), encoding="utf-8")
    return True
