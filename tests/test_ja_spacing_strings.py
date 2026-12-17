from __future__ import annotations

import importlib.util
import pathlib

SPEC = importlib.util.spec_from_file_location("ja_spacing_strings", pathlib.Path(__file__).resolve().parents[1] / "ja_spacing_strings.py")
js = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(js)


def test_only_selected_lines_and_japanese_values_change():
    src = "\n".join([
        "  en: 'Swing {n}%',",
        "  ja: 'コードは MIT-0 です',",
        "  barsCount: '{n} 小節',",
        "  other: 'plain english',",
    ])
    out, n = js.process(src, r"^\s+\w+: '", 2, 3)
    assert n == 2
    assert out.split("\n") == ["  en: 'Swing {n}%',", "  ja: 'コードはMIT-0です',", "  barsCount: '{n}小節',", "  other: 'plain english',"]


def test_json_ja_values_with_escaped_quotes():
    src = '    "ja": "\\"引用\\" の Web 版です。",\n    "en": "Web app."'
    out, n = js.process(src, r'^\s+"ja": "')
    assert n == 1
    assert out.split("\n")[0] == '    "ja": "\\"引用\\" のWeb版です。",'
    assert out.split("\n")[1] == '    "en": "Web app."'


def test_placeholders_close_on_both_sides():
    assert js.close_placeholders("1/{r}にすると {n}個") == "1/{r}にすると{n}個"
    assert js.close_placeholders("{n} 小節") == "{n}小節"
    assert js.close_placeholders("Swing {n}%") == "Swing {n}%"


def test_punctuation_code_and_escapes_are_left_alone():
    assert js.close_spaces("終わり。 Next") == "終わり。 Next"
    assert js.close_spaces("使う `a 日本` を見る") == "使う `a 日本` を見る"
    assert js.close_spaces("一行目\\n 二行目") == "一行目\\n 二行目"
    assert js.close_spaces("plain words stay") == "plain words stay"


def test_check_writes_nothing_and_crlf_is_kept(tmp_path):
    f = tmp_path / "s.json"
    raw = '{\r\n  "ja": "これは Web 版"\r\n}\r\n'.encode("utf-8")
    f.write_bytes(raw)
    args = [str(f), "--line-regex", '"ja"']
    assert js.main(args + ["--check"]) == 1
    assert f.read_bytes() == raw
    assert js.main(args) == 0
    assert f.read_bytes() == '{\r\n  "ja": "これはWeb版"\r\n}\r\n'.encode("utf-8")
    assert js.main(args + ["--check"]) == 0
