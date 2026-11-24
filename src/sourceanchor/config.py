"""설정 읽기. 우선순위: 환경 변수 > 설정 파일 > 기본값."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULTS: dict = {
    # Obsidian
    "vault": "",
    "sa_dir": "14. SourceAnchor",
    "ledger_dir": ".sourceanchor",  # 기록과 원문 캐시. 점으로 시작하면 Obsidian에 보이지 않는다
    # Zotero
    "zotero_base": "http://localhost:23119",
    # 검색 출처 (키는 모두 선택. 없으면 해당 출처를 건너뛰거나 공용 한도로 쓴다)
    "s2_api_key": "",
    "openalex_api_key": "",
    "unpaywall_email": "",  # Unpaywall은 요청마다 이메일이 필요하다. 사용자가 직접 넣는다
    "sources": ["zotero", "semantic_scholar", "openalex"],
    # 분야 프로필: 우선할 학술지와 약어 사전. 내장 "navigation", 없음은 ""
    "field": "navigation",
    "max_pdf_mb": 40,
    # 스캔 PDF 문자 인식: "auto"면 OCRmyPDF가 설치돼 있을 때만 쓴다, "off"면 쓰지 않는다
    "ocr": "auto",
    "ocr_langs": "eng+kor",
    "papers_per_query": 10,
    # 워크플로우 정의: 이 단계가 모두 있어야 1회로 인정
    "stages": [
        {"id": "search", "label": "검색"},
        {"id": "collect", "label": "Zotero 수집"},
        {"id": "note", "label": "Obsidian 정리"},
        {"id": "output", "label": "산출"},
    ],
    "weekly_cap": 10,
    # 주간 일지
    "student_name": "",
    "course_weeks": {},
    "log_form_docx": "",
    "log_export_dir": "",
}

ENV_KEYS = {
    "SOURCEANCHOR_VAULT": "vault",
    "SOURCEANCHOR_DIR": "sa_dir",
    "SOURCEANCHOR_FIELD": "field",
    "SOURCEANCHOR_STUDENT_NAME": "student_name",
    "SOURCEANCHOR_LOG_FORM": "log_form_docx",
    "SOURCEANCHOR_LOG_DIR": "log_export_dir",
    "SEMANTIC_SCHOLAR_API_KEY": "s2_api_key",
    "S2_API_KEY": "s2_api_key",
    "OPENALEX_API_KEY": "openalex_api_key",
    "UNPAYWALL_EMAIL": "unpaywall_email",
    "ZOTERO_BASE": "zotero_base",
}


class ConfigError(RuntimeError):
    pass


@dataclass
class Config:
    raw: dict = field(default_factory=dict)
    source: str = "기본값"

    def __getattr__(self, name: str):
        try:
            return self.raw[name]
        except KeyError as e:  # pragma: no cover
            raise AttributeError(name) from e

    @property
    def vault_path(self) -> Path:
        return Path(self.raw["vault"])

    @property
    def sa_path(self) -> Path:
        return self.vault_path / self.raw["sa_dir"]

    @property
    def data_path(self) -> Path:
        return self.sa_path / self.raw["ledger_dir"]

    @property
    def stage_ids(self) -> list[str]:
        return [s["id"] for s in self.raw["stages"]]

    def stage_label(self, sid: str) -> str:
        for s in self.raw["stages"]:
            if s["id"] == sid:
                return s.get("label", sid)
        return sid


def config_candidates() -> list[Path]:
    c = []
    if os.environ.get("SOURCEANCHOR_CONFIG"):
        c.append(Path(os.environ["SOURCEANCHOR_CONFIG"]))
    c.append(PROJECT_ROOT / "sourceanchor.config.json")  # 저장소를 내려받아 쓰는 경우
    c.append(Path.home() / ".sourceanchor" / "config.json")  # uvx로 설치해 쓰는 경우
    return c


def load_config() -> Config:
    raw = json.loads(json.dumps(DEFAULTS))
    source = "기본값"
    for p in config_candidates():
        if p.is_file():
            user = json.loads(p.read_text(encoding="utf-8-sig"))
            for k, v in user.items():
                if k.startswith("_"):
                    continue
                raw[k] = v
            source = str(p)
            break
    used = []
    for env, key in ENV_KEYS.items():
        if os.environ.get(env):
            raw[key] = os.environ[env]
            used.append(env)
    if used:
        source += " + 환경 변수(" + ", ".join(used) + ")"
    return Config(raw=raw, source=source)


def require_vault(cfg: Config) -> Path:
    if not cfg.raw.get("vault"):
        raise ConfigError(
            "Obsidian 볼트 경로가 설정되지 않았습니다. Claude 설정의 env에 SOURCEANCHOR_VAULT를 넣거나, "
            "sourceanchor.config.json(저장소 폴더) 또는 ~/.sourceanchor/config.json의 \"vault\"에 볼트 폴더를 적으세요."
        )
    if not cfg.vault_path.is_dir():
        raise ConfigError(f"볼트 폴더가 없습니다: {cfg.vault_path}")
    return cfg.vault_path
