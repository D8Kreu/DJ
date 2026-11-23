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
    "pt_dir": "13. PaperTrail",
    "lit_dirs": ["2. Paper Review/서머리", "3. Zotero"],
    "lit_stub_dir": "3. Zotero",
    "manuscript_dir": "7. Paper Work",
    # Zotero
    "zotero_base": "http://localhost:23119",
    # 워크플로우 정의: 이 단계가 모두 있어야 1회로 인정
    "stages": [
        {"id": "search", "label": "검색"},
        {"id": "collect", "label": "Zotero 수집"},
        {"id": "note", "label": "Obsidian 정리"},
        {"id": "output", "label": "산출·검증"},
    ],
    "weekly_cap": 10,
    # 주간 일지
    "student_name": "",
    "course_weeks": {},  # {"2026-11-23": "12주차"} 처럼 그 주 월요일 -> 주차 이름
    "log_form_docx": "",
    "log_export_dir": "",
    # 기록 장부(ledger.json)를 두는 폴더. pt_dir 아래. 점(.)으로 시작하면 Obsidian에 보이지 않고 Obsidian Sync로 동기화되지 않는다
    "ledger_dir": ".papertrail",
    # 결과 파일 폴더의 별칭. {"pod": "C:/data/pod"} 로 두면 "pod:results/a.csv" 처럼 쓸 수 있어 컴퓨터가 바뀌어도 기록이 유효하다
    "data_roots": {},
    # 투고 대상 학술지 프로필. 내장: "generic"(공통 점검만), "jant", "jpnt". 직접 만든 프로필 이름도 쓸 수 있다
    "journal": "generic",
    # 학술지 약어 (jpnt 스타일에서만 쓴다. JANT는 학술지 이름을 풀어 쓴다)
    "journal_abbrev": {
        "Journal of Positioning, Navigation, and Timing": "JPNT",
        "GPS Solutions": "GPS Solut.",
        "Advances in Space Research": "Adv. Space Res.",
        "Journal of Geodesy": "J. Geod.",
    },
}


# 환경 변수 → 설정 키. 설정 파일 없이 Claude 설정의 "env"만으로 쓸 수 있게 한다
ENV_KEYS = {
    "PAPERTRAIL_VAULT": "vault",
    "PAPERTRAIL_DIR": "pt_dir",
    "PAPERTRAIL_JOURNAL": "journal",
    "PAPERTRAIL_JOURNAL_STYLE": "journal",  # 0.1 이름(호환용)
    "PAPERTRAIL_STUDENT_NAME": "student_name",
    "PAPERTRAIL_LOG_FORM": "log_form_docx",
    "PAPERTRAIL_LOG_DIR": "log_export_dir",
    "PAPERTRAIL_LEDGER_DIR": "ledger_dir",
    "ZOTERO_BASE": "zotero_base",
}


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
    def pt_path(self) -> Path:
        return self.vault_path / self.raw["pt_dir"]

    @property
    def stage_ids(self) -> list[str]:
        return [s["id"] for s in self.raw["stages"]]

    def resolve_path(self, s: str) -> str:
        """'별칭:상대경로'를 실제 경로로 바꾼다. 별칭이 아니면 그대로 돌려준다."""
        name, sep, rest = str(s).strip().partition(":")
        roots = self.raw.get("data_roots") or {}
        if sep and len(name) > 1 and name in roots:
            return str(Path(roots[name]) / rest.lstrip("/\\"))
        return str(s).strip()

    def alias_path(self, s: str) -> str:
        """실제 경로가 data_roots 아래에 있으면 '별칭:상대경로'로 바꾼다(기록에 저장할 때 쓴다)."""
        real = Path(self.resolve_path(s))
        for name, root in (self.raw.get("data_roots") or {}).items():
            if len(name) < 2:
                continue
            try:
                return f"{name}:{real.resolve().relative_to(Path(root).resolve()).as_posix()}"
            except (ValueError, OSError):
                continue
        return str(s).strip()

    def stage_label(self, stage_id: str) -> str:
        for s in self.raw["stages"]:
            if s["id"] == stage_id:
                return s.get("label", stage_id)
        return stage_id


def load_config() -> Config:
    raw = json.loads(json.dumps(DEFAULTS))  # 깊은 복사
    source = "기본값"
    candidates = []
    if os.environ.get("PAPERTRAIL_CONFIG"):
        candidates.append(Path(os.environ["PAPERTRAIL_CONFIG"]))
    candidates.append(PROJECT_ROOT / "papertrail.config.json")  # 저장소를 내려받아 쓰는 경우
    candidates.append(Path.home() / ".papertrail" / "config.json")  # uvx로 설치해 쓰는 경우
    for p in candidates:
        if p.is_file():
            user = json.loads(p.read_text(encoding="utf-8-sig"))
            for k, v in user.items():
                if k.startswith("_"):
                    continue
                if isinstance(v, dict) and isinstance(raw.get(k), dict) and k != "course_weeks":
                    raw[k].update(v)
                else:
                    raw[k] = v
            source = str(p)
            break
    if raw.get("journal_style"):  # 0.1 설정 파일 호환
        raw["journal"] = raw.pop("journal_style")
    used = []
    for env, key in ENV_KEYS.items():
        if os.environ.get(env):
            raw[key] = os.environ[env]
            used.append(env)
    if os.environ.get("PAPERTRAIL_DATA_ROOTS"):  # "pod=C:/data/pod;sim=D:/sim"
        for part in os.environ["PAPERTRAIL_DATA_ROOTS"].split(";"):
            name, sep, path = part.partition("=")
            if sep and name.strip() and path.strip():
                raw["data_roots"][name.strip()] = path.strip()
        used.append("PAPERTRAIL_DATA_ROOTS")
    if used:
        source += " + 환경 변수(" + ", ".join(used) + ")"
    return Config(raw=raw, source=source)


class ConfigError(RuntimeError):
    pass


def require_vault(cfg: Config) -> Path:
    if not cfg.raw.get("vault"):
        raise ConfigError(
            "Obsidian 볼트 경로가 설정되지 않았습니다. Claude 설정의 env에 PAPERTRAIL_VAULT를 지정하거나, "
            "papertrail.config.json(저장소 폴더) 또는 ~/.papertrail/config.json의 \"vault\"에 볼트 폴더 경로를 적으세요."
        )
    if not cfg.vault_path.is_dir():
        raise ConfigError(f"볼트 폴더가 없습니다: {cfg.vault_path}. 경로를 확인하세요.")
    return cfg.vault_path
