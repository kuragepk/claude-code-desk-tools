# SPDX-License-Identifier: Apache-2.0
"""gitbrief.py の試験（一時フォルダに小さなリポジトリを作る）。"""
import subprocess
import sys
from pathlib import Path

GB = str(Path(__file__).resolve().parents[1] / "gitbrief.py")


def g(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                   check=True, capture_output=True)


def run(*a):
    r = subprocess.run([sys.executable, GB, *a], capture_output=True)
    return r.returncode, r.stdout.decode("utf-8")


def make(tmp_path):
    g(tmp_path, "init", "-q", "-b", "master")
    (tmp_path / "a.txt").write_text("1\n", encoding="utf-8")
    g(tmp_path, "add", "a.txt")
    g(tmp_path, "commit", "-q", "-m", "first")
    g(tmp_path, "checkout", "-q", "-b", "feat")
    (tmp_path / "a.txt").write_text("1\n2\n3\n", encoding="utf-8")
    g(tmp_path, "commit", "-q", "-am", "second")
    (tmp_path / "new.txt").write_text("x\n", encoding="utf-8")
    (tmp_path / "a.txt").write_text("changed\n", encoding="utf-8")
    return tmp_path


def test_brief(tmp_path):
    rc, out = run("-C", str(make(tmp_path)))
    assert rc == 0
    assert "枝 feat" in out and "master と +1/-0" in out
    assert "未保存 2 件" in out and "?? new.txt" in out and "second" in out


def test_diff_and_repos(tmp_path):
    make(tmp_path)
    rc, out = run("diff", "master..feat", "-C", str(tmp_path))
    assert "+2 -0  a.txt" in out and "1 ファイル" in out
    rc, out = run("repos", str(tmp_path))
    assert "未保存 2" in out


def test_not_a_repo(tmp_path):
    rc, out = run("-C", str(tmp_path))
    assert rc == 1 and "git のリポジトリではない" in out
