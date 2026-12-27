from pathlib import Path

from app import main as main_module


def test_source_data_dir_stays_inside_project(monkeypatch, tmp_path):
    monkeypatch.delenv("SERVER_HEALTH_DATA_DIR", raising=False)
    monkeypatch.delattr(main_module.sys, "frozen", raising=False)
    assert main_module.resolve_data_dir(tmp_path) == tmp_path / "data"


def test_frozen_data_dir_uses_local_app_data(monkeypatch, tmp_path):
    monkeypatch.delenv("SERVER_HEALTH_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(main_module.sys, "frozen", True, raising=False)
    assert main_module.resolve_data_dir(Path("unused")) == tmp_path / "ServerHealthAI"


def test_data_dir_environment_overrides_frozen_default(monkeypatch, tmp_path):
    configured = tmp_path / "configured-data"
    monkeypatch.setenv("SERVER_HEALTH_DATA_DIR", str(configured))
    monkeypatch.setattr(main_module.sys, "frozen", True, raising=False)
    assert main_module.resolve_data_dir(Path("unused")) == configured


def test_frozen_resources_are_under_app_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(main_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(main_module.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert main_module.resolve_app_dir() == tmp_path / "app"
