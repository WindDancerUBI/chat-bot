import os
import re
import uuid
import pytest
from app.sandbox.e2b_client import SandboxClient
from test.load_env_file import _load_env_file

"""
测试方法：
1. cd 项目根目录
2. uv run pytest test/test_phase3_sandbox.py -v
"""


_load_env_file()


pytestmark = pytest.mark.skipif(
    not os.getenv("E2B_API_KEY"),
    reason="E2B_API_KEY 未设置，跳过 Phase 3 沙箱集成测试",
)


@pytest.mark.asyncio
async def test_basic_shell_python_and_file_io() -> None:
    sandbox = await SandboxClient.create()
    try:
        shell_res = await sandbox.run_shell("echo sandbox_shell_ok")
        assert shell_res.get("exit_code") == 0
        python_res = await sandbox.run_python("print('sandbox_python_ok')")
        assert python_res.get("error") is None
        assert "sandbox_python_ok" in "".join(python_res.get("stdout", []))

        marker = f"phase3-marker-{uuid.uuid4()}"
        await sandbox.write_file("/home/user/phase3.txt", marker)
        data = await sandbox.read_file("/home/user/phase3.txt")
        assert data.decode() == marker
    finally:
        await sandbox.close()


@pytest.mark.asyncio
async def test_runtime_switch_with_auto_install() -> None:
    sandbox = await SandboxClient.create()
    try:
        nvm_res = await sandbox.ensure_nvm()
        assert nvm_res.get("exit_code") == 0

        uv_res = await sandbox.ensure_uv()
        assert uv_res.get("exit_code") == 0

        node_res = await sandbox.use_node_version("20")
        assert node_res.get("exit_code") == 0

        py_res = await sandbox.use_python_version("3.12")
        assert py_res.get("exit_code") == 0

        versions = await sandbox.get_runtime_versions()
        assert versions.get("exit_code") == 0
        stdout = versions.get("stdout", "")
        assert re.search(r"(?m)^v\d+\.\d+\.\d+$", stdout)
        assert re.search(r"(?im)^python\s+\d+\.\d+\.\d+", stdout)
    finally:
        await sandbox.close()


@pytest.mark.asyncio
async def test_snapshot_archive_restore_roundtrip() -> None:
    source = await SandboxClient.create()
    marker = f"phase3-snapshot-{uuid.uuid4()}"
    try:
        await source.write_file("/home/user/snapshot_marker.txt", marker)
        archive = await source.create_snapshot_archive()
        assert archive
    finally:
        await source.close()

    restored = await SandboxClient.create()
    try:
        await restored.restore_from_archive(archive)
        restored_data = await restored.read_file("/home/user/snapshot_marker.txt")
        assert restored_data.decode() == marker
    finally:
        await restored.close()
