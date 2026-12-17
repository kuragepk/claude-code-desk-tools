# SPDX-License-Identifier: Apache-2.0
"""Tests for memory_links.py, run as the script it is on a throwaway folder."""
import pathlib
import subprocess
import sys

TOOL = pathlib.Path(__file__).parents[1] / "memory_links.py"


def run(folder, *flags):
    return subprocess.run([sys.executable, str(TOOL), str(folder), *flags], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=True).stdout


def fill(folder, body):
    (folder / "background_first_operating_model.md").write_text("x\n", encoding="utf-8")
    (folder / "feedback_tool_denial_as_interrupt.md").write_text("x\n", encoding="utf-8")
    page = folder / "page.md"
    page.write_text(body, encoding="utf-8")
    return page


def test_titles_and_md_suffixes_resolve_to_the_stem(tmp_path):
    page = fill(tmp_path, "[[Background-First Operating Model]] [[background_first_operating_model.md]]\n")
    run(tmp_path, "--apply")
    text = page.read_text(encoding="utf-8")
    assert "[[background_first_operating_model|Background-First Operating Model]]" in text
    assert "[[background_first_operating_model|background_first_operating_model.md]]" in text


def test_the_feedback_prefix_is_found(tmp_path):
    page = fill(tmp_path, "[[tool_denial_as_interrupt]]\n")
    run(tmp_path, "--apply")
    assert "[[feedback_tool_denial_as_interrupt|tool_denial_as_interrupt]]" in page.read_text(encoding="utf-8")


def test_a_link_with_no_file_stays_and_is_listed(tmp_path):
    page = fill(tmp_path, "[[no_such_note]]\n")
    assert "no_such_note" in run(tmp_path, "--apply", "--missing")
    assert page.read_text(encoding="utf-8") == "[[no_such_note]]\n"


def test_the_default_run_writes_nothing(tmp_path):
    page = fill(tmp_path, "[[Background-First Operating Model]]\n")
    run(tmp_path)
    assert page.read_text(encoding="utf-8") == "[[Background-First Operating Model]]\n"
