"""다른 컴퓨터에서 쓰기: 환경 변수만으로 설정, 결과 폴더 별칭."""

from __future__ import annotations

from test_core import env  # noqa: F401


def test_env_only_config(tmp_path, monkeypatch):
    from papertrail_mcp import config

    vault = tmp_path / "v"
    vault.mkdir()
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path / "nowhere")  # 저장소 설정 파일 없음
    monkeypatch.setattr(config.Path, "home", lambda: tmp_path / "nohome")  # 홈 설정 파일 없음
    monkeypatch.delenv("PAPERTRAIL_CONFIG", raising=False)
    monkeypatch.setenv("PAPERTRAIL_VAULT", str(vault))
    monkeypatch.setenv("PAPERTRAIL_JOURNAL_STYLE", "jpnt")
    monkeypatch.setenv("PAPERTRAIL_DATA_ROOTS", f"pod={tmp_path / 'data'}; sim = {tmp_path / 'sim'}")
    cfg = config.load_config()
    assert cfg.vault_path == vault and cfg.journal_style == "jpnt"
    assert set(cfg.data_roots) == {"pod", "sim"}
    assert "PAPERTRAIL_VAULT" in cfg.source
    assert config.require_vault(cfg) == vault


def test_home_config_is_found(tmp_path, monkeypatch):
    from papertrail_mcp import config

    home = tmp_path / "home"
    (home / ".papertrail").mkdir(parents=True)
    (home / ".papertrail" / "config.json").write_text('{"vault": "X:/vault", "weekly_cap": 7}', encoding="utf-8")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path / "nowhere")
    monkeypatch.setattr(config.Path, "home", lambda: home)
    for k in ("PAPERTRAIL_CONFIG", "PAPERTRAIL_VAULT"):
        monkeypatch.delenv(k, raising=False)
    cfg = config.load_config()
    assert cfg.raw["vault"] == "X:/vault" and cfg.weekly_cap == 7


def test_data_root_alias_survives_moving_computers(env, monkeypatch):  # noqa: F811
    """한 컴퓨터에서 등록한 데이터 근거가, 결과 폴더 위치가 다른 컴퓨터에서도 검증된다."""
    import json
    import shutil

    from papertrail_mcp import server as s
    from papertrail_mcp.config import load_config
    from papertrail_mcp.store import Ledger

    tmp = env["tmp"]
    pc1 = tmp / "pc1" / "results"
    pc1.mkdir(parents=True)
    shutil.copy(env["csv"], pc1 / "summary.csv")
    cfg_path = tmp / "cfg.json"
    base = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg_path.write_text(json.dumps({**base, "data_roots": {"pod": str(tmp / "pc1")}}), encoding="utf-8")

    s.pt_init_vault()
    assert "0.939744929756407" in s.pt_data_lookup(file="pod:results/summary.csv", column="sigma_SISRE_max_m", filter={"h_km": "500"})
    # 절대 경로로 줘도 기록에는 별칭으로 저장된다
    out = s.pt_claim_add(manuscript="원고", statement="최댓값 0.940 m", source_kind="data", value="0.940",
                         data_file=str(pc1 / "summary.csv"), column="sigma_SISRE_max_m", filter={"h_km": "500"})
    assert "검증됨" in out
    assert Ledger(load_config()).claims["C-001"]["source"]["file"] == "pod:results/summary.csv"

    # 다른 컴퓨터: 같은 자료가 다른 위치에 있다
    pc2 = tmp / "pc2"
    shutil.move(str(tmp / "pc1"), str(pc2))
    cfg_path.write_text(json.dumps({**base, "data_roots": {"pod": str(pc2)}}), encoding="utf-8")
    assert "검증됨 1" in s.pt_claim_verify()

    # 별칭 설정이 없는 컴퓨터에서는 파일이 없다고 정직하게 알린다
    cfg_path.write_text(json.dumps(base), encoding="utf-8")
    assert "검증 오류 1" in s.pt_claim_verify()
