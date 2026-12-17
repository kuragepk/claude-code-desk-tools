# SPDX-License-Identifier: Apache-2.0
"""sub.py の試験。"""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sub  # noqa: E402

SUB = str(Path(__file__).resolve().parents[1] / "sub.py")


def run(spec, cwd, *args):
    return subprocess.run([sys.executable, SUB, *args], input=spec.encode("utf-8"),
                          cwd=cwd, capture_output=True)


def test_basic_multiline(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("def a():\n    return 1\n\nx = 1\n", encoding="utf-8")
    r = run("@@file a.py\n@@old\ndef a():\n    return 1\n@@new\ndef a():\n    return 2\n", tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    assert f.read_text(encoding="utf-8") == "def a():\n    return 2\n\nx = 1\n"
    assert "1 件 ok" in r.stdout.decode("utf-8")


def test_count_mismatch_writes_nothing(tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("foo\n", encoding="utf-8")
    b.write_text("foo foo\n", encoding="utf-8")
    r = run("@@file a.txt\n@@old\nfoo\n@@new\nbar\n@@file b.txt\n@@old\nfoo\n@@new\nbar\n", tmp_path)
    assert r.returncode == 1
    assert a.read_text(encoding="utf-8") == "foo\n"  # 前のファイルも書かれていない
    assert "2 回" in r.stderr.decode("utf-8")


def test_counts_all_and_x2(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("foo foo foo\n", encoding="utf-8")
    assert run("@@file a.txt\n@@old x2\nfoo\n@@new\nbar\n", tmp_path).returncode == 1
    assert run("@@file a.txt\n@@old all\nfoo\n@@new\nbar\n", tmp_path).returncode == 0
    assert f.read_text(encoding="utf-8") == "bar bar bar\n"


def test_crlf_and_bom_kept(tmp_path):
    f = tmp_path / "w.txt"
    f.write_bytes(b"\xef\xbb\xbfa\r\nb\r\nc\r\n")
    r = run("@@file w.txt\n@@old\na\nb\n@@new\nA\nB\nB2\n", tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    assert f.read_bytes() == b"\xef\xbb\xbfA\r\nB\r\nB2\r\nc\r\n"


def test_regex(tmp_path):
    f = tmp_path / "v.txt"
    f.write_text("version = 1.2.3\n", encoding="utf-8")
    r = run("@@file v.txt\n@@old re\nversion = [\\d.]+\n@@new\nversion = 2.0.0\n", tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    assert f.read_text(encoding="utf-8") == "version = 2.0.0\n"


def test_delete_with_empty_new(tmp_path):
    f = tmp_path / "d.txt"
    f.write_text("a\nREMOVE\nb\n", encoding="utf-8")
    assert run("@@file d.txt\n@@old\nREMOVE\n\n@@new\n", tmp_path).returncode == 0
    assert f.read_text(encoding="utf-8") == "a\nb\n"


def test_oneline_and_dry(tmp_path):
    f = tmp_path / "o.txt"
    f.write_text("x='a'\n", encoding="utf-8")
    r = subprocess.run([sys.executable, SUB, "o.txt", "'a'", "'b'", "--dry"], cwd=tmp_path, capture_output=True)
    assert r.returncode == 0 and f.read_text(encoding="utf-8") == "x='a'\n"
    r = subprocess.run([sys.executable, SUB, "o.txt", "'a'", "'b'"], cwd=tmp_path, capture_output=True)
    assert r.returncode == 0 and f.read_text(encoding="utf-8") == "x='b'\n"


def test_parse_errors():
    with pytest.raises(sub.SpecError):
        sub.parse_spec("@@old\na\n")
    with pytest.raises(sub.SpecError):
        sub.parse_spec("@@file a\n@@old x\na\n")
    with pytest.raises(sub.SpecError):
        sub.parse_spec("@@file a\n@@old\n@@new\nb\n")
