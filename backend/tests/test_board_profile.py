"""Phase 1：板卡 profile 的加载、导入与凭据解析。

需求（见 docs/platform_profile_plan.md Phase 1）：
- boards/<name>.yaml 与项目 profile 用同一套深合并（项目 profile 的 oracles 与板卡 oracles 叠加）
- 参考 skill 的 board_profile.yaml 能原样导入，字段映射到我们的 schema
- 凭据回落：board.password 优先，为空则用 SSH 配置的板端密码；
  middle.password 优先，为空则用 SSH 配置的跳板机密码
- 导入结果为 boards/<name>.yaml 的规范格式，写完后可被 validate_file 校验通过
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml

from app.core import profile_schema, test_profile
from app.core.test_case import SSHConfig


@pytest.fixture()
def tmp_profiles(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_board_")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", d)
    monkeypatch.setattr(test_profile, "PROFILES_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _write(root: str, rel: str, data) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            yaml.safe_dump(data, f, allow_unicode=True)


REFERENCE_BOARD_PROFILE = """\
board:
  name: "新石器 Hirain BowNeo"
  host: "nvidia@192.168.100.30"
  password: "nvidia"
  workdir: "~/cbn"
  board_type: "linux"
  platform_config: "MIXGROUP_HIRAINBOWNEO_CPHY"

middle:
  use_middle: false
  user: "tstj"
  host: "10.10.134.116"
  port: "10022"
  password: "123"
  dir: "~/test/lgl/zhiji/6521/0514/new1"
  txt_dir: "~/test/lgl/zhiji/6521/0514/new1/txt"

components:
  deserializer: "MAX96712"
  serializer: "MAX96717"
  power: "MAX20087"
  sensors_available: ["IMX728"]
  drv_sos:
    - "libnvsipl_devblk_drv_imx728.so"
    - "libnvsipl_devblk_campwr_max20087_fusa.so"

usable_mask_positions: [3]

mask_positions:
  3:
    usable_links: [0, 1, 2, 3]
    sensor: "IMX728"
    serializer: "MAX96717"
    deserializer: "MAX96712"
  1: {status: "unavailable", note: "Master start failed. status: 6"}
"""


# ---------- 板卡层加载 ----------

def test_load_board_layer(tmp_profiles):
    _write(tmp_profiles, "boards/imx728.yaml", {"name": "imx728", "board": {"host": "nvidia@1.2.3.4"}})
    board = test_profile.load_board("boards/imx728.yaml")
    assert board["name"] == "imx728"
    assert board["board"]["host"] == "nvidia@1.2.3.4"


def test_load_board_missing_returns_empty(tmp_profiles):
    assert test_profile.load_board("boards/nope.yaml") == {}
    assert test_profile.load_board("") == {}


def test_load_board_rejects_escape(tmp_profiles):
    assert test_profile.load_board("../etc/passwd.yaml") == {}


def test_project_profile_applies_board_oracles(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults", "oracles": {"fps": {"tolerance": 0.2}}})
    _write(tmp_profiles, "boards/b1.yaml", {
        "name": "b1",
        "oracles": {"fps": {"tolerance": 0.05, "stable_min": 25}},
        "board": {"host": "nvidia@1.2.3.4"},
    })
    _write(tmp_profiles, "projects/p1.yaml", {
        "name": "p1",
        "board": "boards/b1.yaml",
        "oracles": {"duration": {"min_seconds": 3600}},
    })

    prof = test_profile.load_profile("projects/p1.yaml")
    assert prof["oracles"]["fps"]["tolerance"] == 0.05      # 板卡覆盖默认
    assert prof["oracles"]["fps"]["stable_min"] == 25
    assert prof["oracles"]["duration"]["min_seconds"] == 3600  # 项目层生效
    assert prof["board"]["host"] == "nvidia@1.2.3.4"
    assert prof["board_name"] == "b1"


def test_project_without_board_unchanged(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults"})
    _write(tmp_profiles, "projects/p1.yaml", {"name": "p1"})
    prof = test_profile.load_profile("projects/p1.yaml")
    assert prof["name"] == "p1"
    assert "board" not in prof


# ---------- 凭据回落 ----------

def _ssh(**kw) -> SSHConfig:
    return SSHConfig(**kw)


def test_board_password_preferred(tmp_profiles):
    board = {"board": {"host": "nvidia@1.2.3.4", "password": "board-pw"}}
    cred = profile_schema.resolve_board_credentials(board, _ssh(password="ssh-pw"))
    assert cred["host"] == "1.2.3.4"
    assert cred["username"] == "nvidia"
    assert cred["password"] == "board-pw"
    assert cred["password_source"] == "board"


def test_board_password_falls_back_to_ssh(tmp_profiles):
    board = {"board": {"host": "nvidia@1.2.3.4"}}
    cred = profile_schema.resolve_board_credentials(board, _ssh(password="ssh-pw", username="x"))
    assert cred["password"] == "ssh-pw"
    assert cred["password_source"] == "ssh"


def test_blank_password_treated_as_unset(tmp_profiles):
    board = {"board": {"host": "nvidia@1.2.3.4", "password": "  "}}
    cred = profile_schema.resolve_board_credentials(board, _ssh(password="ssh-pw"))
    assert cred["password"] == "ssh-pw"
    assert cred["password_source"] == "ssh"


def test_board_host_overrides_ssh_host(tmp_profiles):
    board = {"board": {"host": "nvidia@1.2.3.4"}}
    cred = profile_schema.resolve_board_credentials(board, _ssh(host="9.9.9.9", username="root", port=2222))
    assert cred["host"] == "1.2.3.4"
    assert cred["username"] == "nvidia"
    assert cred["port"] == 22          # 板卡未写端口 → 默认 22（不沿用 SSH 端口）
    assert cred["host_source"] == "board"


def test_board_without_host_uses_ssh(tmp_profiles):
    cred = profile_schema.resolve_board_credentials({}, _ssh(host="10.0.0.5", username="root", port=2222))
    assert cred["host"] == "10.0.0.5"
    assert cred["username"] == "root"
    assert cred["port"] == 2222
    assert cred["host_source"] == "ssh"


def test_middle_credentials_fall_back_independently(tmp_profiles):
    board = {
        "board": {"host": "nvidia@1.2.3.4", "password": "board-pw"},
        "middle": {"use_middle": True, "host": "10.10.134.116", "port": "10022", "user": "tstj"},
    }
    ssh = _ssh(password="ssh-pw", jump_password="jump-pw", jump_username="jj", jump_port=10022)
    cred = profile_schema.resolve_board_credentials(board, ssh)
    assert cred["password"] == "board-pw"
    assert cred["middle_feature_enabled"] is True
    assert cred["middle"]["host"] == "10.10.134.116"
    assert cred["middle"]["port"] == 10022
    assert cred["middle"]["username"] == "tstj"
    assert cred["middle"]["password"] == "jump-pw"
    assert cred["middle"]["password_source"] == "ssh"


def test_middle_disabled_by_default(tmp_profiles):
    board = {"board": {"host": "nvidia@1.2.3.4"}}
    cred = profile_schema.resolve_board_credentials(board, _ssh(password="x"))
    assert cred["middle_feature_enabled"] is False
    assert cred["middle"] is None


def test_ssh_login_mode_jump_uses_jump_fields(tmp_profiles):
    """SSH 配置处于跳板模式且板卡没有 middle 段时，沿用跳板机的 host/user/port。"""
    board = {"board": {"host": "nvidia@1.2.3.4", "password": "board-pw"}}
    ssh = _ssh(
        login_mode="jump", password="ssh-pw",
        jump_host="10.1.1.1", jump_port=2200, jump_username="jj", jump_password="jump-pw",
    )
    cred = profile_schema.resolve_board_credentials(board, ssh)
    assert cred["middle_feature_enabled"] is True
    assert cred["middle"]["host"] == "10.1.1.1"
    assert cred["middle"]["port"] == 2200
    assert cred["middle"]["password"] == "jump-pw"


# ---------- 导入参考格式 ----------

def test_import_reference_board_profile(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults"})
    result = profile_schema.import_board_profile(
        "boards/hirain_bowneo.yaml", REFERENCE_BOARD_PROFILE,
    )
    assert result["path"] == "boards/hirain_bowneo.yaml"
    assert result["validation"]["ok"] is True

    path = os.path.join(tmp_profiles, "boards", "hirain_bowneo.yaml")
    with open(path, encoding="utf-8") as f:
        written = yaml.safe_load(f)

    assert written["board"]["name"] == "新石器 Hirain BowNeo"
    assert written["board"]["host"] == "nvidia@192.168.100.30"
    assert written["board"]["password"] == "nvidia"
    assert written["board"]["workdir"] == "~/cbn"
    assert written["board"]["board_type"] == "linux"
    assert written["board"]["platform_config"] == "MIXGROUP_HIRAINBOWNEO_CPHY"
    assert written["middle"]["port"] == 10022            # 字符串 "10022" → int
    assert written["components"]["sensors_available"] == ["IMX728"]
    assert written["usable_mask_positions"] == [3]
    assert written["mask_positions"][1]["status"] == "unavailable"


def test_import_accepts_flat_reference_without_board_wrapper(tmp_profiles):
    """参考格式外面有 board: 包裹；也接受已经拍平的写法。"""
    flat = (
        "name: myboard\n"
        "host: nvidia@1.2.3.4\n"
        "password: pw\n"
        "workdir: ~/work\n"
        "board_type: linux\n"
        "components:\n"
        "  deserializer: MAX96712\n"
    )
    result = profile_schema.import_board_profile("boards/flat.yaml", flat)
    assert result["validation"]["ok"] is True
    path = os.path.join(tmp_profiles, "boards", "flat.yaml")
    with open(path, encoding="utf-8") as f:
        written = yaml.safe_load(f)
    assert written["name"] == "myboard"
    assert written["board"]["host"] == "nvidia@1.2.3.4"


def test_import_rejects_bad_yaml(tmp_profiles):
    with pytest.raises(ValueError) as exc:
        profile_schema.import_board_profile("boards/bad.yaml", "name: a\n  bad: [\n")
    assert "YAML" in str(exc.value)


def test_import_rejects_non_map(tmp_profiles):
    with pytest.raises(ValueError):
        profile_schema.import_board_profile("boards/scalar.yaml", "just a string\n")


def test_import_rejects_non_board_layer(tmp_profiles):
    with pytest.raises(ValueError):
        profile_schema.import_board_profile("projects/x.yaml", REFERENCE_BOARD_PROFILE)


def test_import_rejects_path_escape(tmp_profiles):
    with pytest.raises(ValueError):
        profile_schema.import_board_profile("boards/../../evil.yaml", REFERENCE_BOARD_PROFILE)


def test_import_does_not_overwrite_without_flag(tmp_profiles):
    _write(tmp_profiles, "boards/exist.yaml", {"name": "old"})
    with pytest.raises(FileExistsError):
        profile_schema.import_board_profile("boards/exist.yaml", REFERENCE_BOARD_PROFILE)
    result = profile_schema.import_board_profile(
        "boards/exist.yaml", REFERENCE_BOARD_PROFILE, overwrite=True,
    )
    assert result["overwritten"] is True


def test_imported_board_usable_by_project(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults"})
    profile_schema.import_board_profile("boards/hirain_bowneo.yaml", REFERENCE_BOARD_PROFILE)
    _write(tmp_profiles, "projects/hirain.yaml", {
        "name": "hirain", "board": "boards/hirain_bowneo.yaml",
    })
    board = test_profile.load_board("boards/hirain_bowneo.yaml")
    cred = profile_schema.resolve_board_credentials(board, _ssh(password="ssh-pw"))
    assert cred["host"] == "192.168.100.30"
    assert cred["password"] == "nvidia"
    prof = test_profile.load_profile("projects/hirain.yaml")
    assert prof["board"]["platform_config"] == "MIXGROUP_HIRAINBOWNEO_CPHY"
