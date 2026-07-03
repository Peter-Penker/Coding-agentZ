"""被测代码库的克隆与复位（SWE-bench 每条实例指向某 repo 的某 base_commit）。"""
from __future__ import annotations

import os
import subprocess

from core.config import REPOS_DIR


def _run(cmd, cwd=None, timeout=600):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def setup_repo(instance, force_clone: bool = False) -> str:
    """克隆 repo 并 checkout 到 base_commit，返回本地路径。

    用 --filter=blob:none 做无内容克隆（只拉提交/树），checkout 时按需取 blob，
    比全量克隆快很多，适合多次实验。
    """
    repo = instance["repo"]
    commit = instance["base_commit"]
    name = f"{repo.replace('/', '_')}_{commit[:10]}"
    path = os.path.join(REPOS_DIR, name)

    if force_clone and os.path.isdir(path):
        import shutil
        shutil.rmtree(path, ignore_errors=True)

    if not os.path.isdir(os.path.join(path, ".git")):
        url = f"https://github.com/{repo}.git"
        _run(["git", "clone", "--filter=blob:none", url, path], timeout=1800)

    # 复位到 base_commit（丢弃上次实验的改动）
    _run(["git", "fetch", "--all"], cwd=path, timeout=600)
    _run(["git", "checkout", "."], cwd=path)
    _run(["git", "clean", "-fd"], cwd=path)
    _run(["git", "checkout", commit], cwd=path, timeout=300)
    return path


def reset_to_base(path: str, commit: str) -> None:
    """实验前把仓库复位到 base_commit 的干净状态。"""
    _run(["git", "checkout", "."], cwd=path)
    _run(["git", "clean", "-fd"], cwd=path)
    _run(["git", "checkout", commit], cwd=path, timeout=300)
