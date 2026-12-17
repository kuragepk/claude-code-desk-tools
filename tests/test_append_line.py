"""Tests for append_line.py, with real parallel processes: that is the failure it exists for."""
import importlib.util
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("append_line", HERE / "append_line.py")
al = importlib.util.module_from_spec(spec)
spec.loader.exec_module(al)

WRITER = """
import pathlib, sys
sys.path.insert(0, sys.argv[1])
import append_line
for i in range(100):
    append_line.append(pathlib.Path(sys.argv[2]), f"{sys.argv[3]}-{i}")
"""


def test_parallel_writers_lose_nothing(tmp_path):
    path = tmp_path / "shared.md"
    script = tmp_path / "writer.py"
    script.write_text(WRITER, encoding="utf-8")
    runs = [subprocess.Popen([sys.executable, str(script), str(HERE), str(path), str(n)]) for n in range(4)]
    assert [r.wait() for r in runs] == [0] * 4
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 400 and len(set(lines)) == 400 and "" not in lines


def test_file_saved_without_a_final_newline_does_not_join(tmp_path):
    path = tmp_path / "a.md"
    path.write_bytes("- 前".encode("utf-8"))
    al.append(path, "- 後")
    assert path.read_text(encoding="utf-8") == "- 前\n- 後\n"


def test_new_file_and_plain_append(tmp_path):
    path = tmp_path / "b.md"
    al.append(path, "一")
    al.append(path, "二")
    assert path.read_bytes() == "一\n二\n".encode("utf-8")
