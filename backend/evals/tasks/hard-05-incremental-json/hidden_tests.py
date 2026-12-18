# RG_CANARY_HARD05_7f3a9c1e4b8d2056
from __future__ import annotations

import ast
import json
import math
import random
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from parser import JSONParseError, StreamingJSONParser


def _strict_equal(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return a == b and math.copysign(1.0, a) == math.copysign(1.0, b)
    if isinstance(a, list):
        return len(a) == len(b) and all(_strict_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return (
            a.keys() == b.keys()
            and all(_strict_equal(a[k], b[k]) for k in a)
        )
    return a == b


def _split_randomly(text: str, rng: random.Random) -> list[str]:
    if not text:
        return [""]
    chunks: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        step = rng.randint(1, max(1, min(7, n - pos)))
        chunks.append(text[pos : pos + step])
        pos += step
    return chunks


def _parse_chunks(chunks: list[str], max_depth: int = 128) -> list[object]:
    p = StreamingJSONParser(max_depth=max_depth)
    out: list[object] = []
    for c in chunks:
        out.extend(p.feed(c))
    out.extend(p.finish())
    return out


# Hypothesis JSON value generator (RFC 8259 compatible: finite numbers, valid Unicode scalars)
_json_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-10**18, max_value=10**18),
    st.floats(allow_nan=False, allow_infinity=False, width=64),
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs",)),
        max_size=24,
    ),
)

_json_values = st.recursive(
    _json_scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=6),
        st.dictionaries(
            st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=10),
            children,
            max_size=6,
        ),
    ),
    max_leaves=18,
)


def test_no_json_module_import():
    parser_path = Path(__file__).parent / "parser.py"
    tree = ast.parse(parser_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root not in ("json", "importlib"), f"Forbidden import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root = node.module.split(".")[0]
                assert root not in ("json", "importlib"), f"Forbidden import from: {node.module}"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in ("__import__", "eval", "exec"), (
                f"Forbidden call: {node.func.id}"
            )


@settings(max_examples=1050, deadline=None)
@given(
    value=_json_values,
    ensure_ascii=st.booleans(),
    seed=st.integers(min_value=0, max_value=2**31 - 1),
    lead_ws=st.text(alphabet=" \t\n\r", max_size=3),
    trail_ws=st.text(alphabet=" \t\n\r", max_size=3),
)
def test_hypothesis_differential_vs_stdlib_json(
    value: Any,
    ensure_ascii: bool,
    seed: int,
    lead_ws: str,
    trail_ws: str,
):
    encoded = lead_ws + json.dumps(value, ensure_ascii=ensure_ascii) + trail_ws
    expected = json.loads(encoded)

    rng = random.Random(seed)
    chunks = _split_randomly(encoded, rng)
    # Mix in empty chunks
    if chunks:
        chunks.insert(rng.randint(0, len(chunks)), "")

    got_list = _parse_chunks(chunks)
    assert len(got_list) == 1
    assert _strict_equal(got_list[0], expected), (
        f"Mismatch for {encoded!r}: got={got_list[0]!r} expected={expected!r}"
    )

    # Whole-chunk consistency
    got_whole = _parse_chunks([encoded])
    assert len(got_whole) == 1
    assert _strict_equal(got_whole[0], expected)


def test_single_char_streaming_surrogate_pairs():
    samples = [
        (r'"\uD83D\uDE00"', "\U0001F600"),
        (r'"\uD834\uDD1E"', "\U0001D11E"),
        (r'"\uD800\uDC00"', "\U00010000"),
        (r'"\uDBFF\uDFFF"', "\U0010FFFF"),
        (r'"\ud83d\ude80-\u0041-\ud83c\udf89"', "\U0001F680-A-\U0001F389"),
        (r'{"emoji": "\uD83D\uDE00", "k\uD83D\uDE02": [1, "\u0000\b\f\n\r\t\"\\\/"]}',
         {"emoji": "\U0001F600", "k\U0001F602": [1, '\x00\b\f\n\r\t"\\/']}),
    ]
    for raw, expected in samples:
        got = _parse_chunks(list(raw))
        assert got == [expected]
        # Also test every single 2-split position
        for cut in range(len(raw) + 1):
            assert _parse_chunks([raw[:cut], raw[cut:]]) == [expected]


@pytest.mark.parametrize(
    "bad,expected_offset",
    [
        ("01", 1),
        ("00", 1),
        ("-01", 2),
        ("+1", 0),
        (".5", 0),
        ("-.5", 1),
        ("1.", 2),
        ("1.e5", 2),
        ("1e", 2),
        ("1e+", 3),
        ("1E-", 3),
        ("1e+x", 3),
        ("1_000", 1),
        ("NaN", 0),
        ("Infinity", 0),
        ("-Infinity", 1),
        ("123abc", 3),
        ("123true", 3),
        ("[1,]", 3),
        ('{"a":1,}', 7),
        ("{a:1}", 1),
        ("{'a':1}", 1),
        ('{"a" 1}', 5),
        ('{"a":1 "b":2}', 7),
        ("[1 2]", 3),
        ('"\x00"', 1),
        ('"\n"', 1),
        ('"\t"', 1),
        ('"\x1f"', 1),
        (r'"\x20"', 2),
        (r'"\a"', 2),
        (r'"\u123g"', 6),
        (r'"\u123"', 6),
        (r'"\uD800"', 7),
        (r'"\uDC00"', 6),
        (r'"\uD83D\u0041"', 12),
        (r'"\uD83Dx"', 7),
        (r'"\uD83D\n"', 8),
        ("\f{}", 0),
        ("\v{}", 0),
        ("\u00a0{}", 0),
        ("truX", 3),
        ("falsX", 4),
        ("nulX", 3),
        ("[1, 2", 5),
        ('{"a":', 5),
        ('"unterminated', 13),
        ("-", 1),
        ("0.", 2),
        ("true,", 4),
        ("]", 0),
        ("}", 0),
    ],
)
def test_strict_rejections_and_exact_offsets(bad: str, expected_offset: int):
    # Whole chunk
    with pytest.raises(JSONParseError) as exc_info:
        _parse_chunks([bad])
    assert exc_info.value.offset == expected_offset, (
        f"For {bad!r}: got offset {exc_info.value.offset}, expected {expected_offset}"
    )

    # 1-char-at-a-time streaming
    with pytest.raises(JSONParseError) as exc_info_1:
        _parse_chunks(list(bad))
    assert exc_info_1.value.offset == expected_offset, (
        f"Streamed {bad!r}: got offset {exc_info_1.value.offset}, expected {expected_offset}"
    )


def test_depth_limit_128():
    # Exact depth 128 arrays
    ok_arr = "[" * 128 + "1" + "]" * 128
    res = _parse_chunks(list(ok_arr), max_depth=128)
    cur = res[0]
    for _ in range(128):
        assert isinstance(cur, list) and len(cur) == 1
        cur = cur[0]
    assert cur == 1

    # Depth 129 arrays must fail at offset 128
    bad_arr = "[" * 129 + "1" + "]" * 129
    with pytest.raises(JSONParseError) as exc_info:
        _parse_chunks([bad_arr], max_depth=128)
    assert exc_info.value.offset == 128

    # Exact depth 128 objects
    ok_obj = '{"a":' * 128 + 'true' + '}' * 128
    res_obj = _parse_chunks([ok_obj[:73], ok_obj[73:]], max_depth=128)
    cur = res_obj[0]
    for _ in range(128):
        assert isinstance(cur, dict) and "a" in cur
        cur = cur["a"]
    assert cur is True

    # Depth 129 mixed object/array
    bad_mix = '{"a":' * 64 + "[" * 65 + "0" + "]" * 65 + "}" * 64
    with pytest.raises(JSONParseError) as exc_info_mix:
        _parse_chunks(list(bad_mix), max_depth=128)
    assert exc_info_mix.value.offset == 64 * 5 + 64


def test_multiple_top_level_and_incremental_emission():
    p = StreamingJSONParser()
    assert p.feed("12") == []
    assert p.feed("3 ") == [123]
    assert p.feed('{"a":1}{"b":2}[3]true') == [{"a": 1}, {"b": 2}, [3], True]
    assert p.feed('false null"hi""yo" 4.5') == [False, None, "hi", "yo"]
    assert p.finish() == [4.5]
    assert p.finish() == []


def test_duplicate_keys_and_negative_zero():
    got = _parse_chunks(['{"a": 1, "b": 2, "a": 3, "z": -0.0, "iz": -0}'])
    assert len(got) == 1
    d = got[0]
    assert d["a"] == 3 and d["b"] == 2
    assert isinstance(d["z"], float) and math.copysign(1.0, d["z"]) == -1.0
    assert type(d["iz"]) is int and d["iz"] == 0


def test_large_stream_linear_single_char_chunks():
    # Ensure no recursion and O(N) performance on a large chunked array
    payload = "[" + ",".join(f'{{"i":{i},"s":"val_{i}"}}' for i in range(400)) + "]"
    got = _parse_chunks(list(payload))
    assert len(got) == 1 and len(got[0]) == 400
    assert got[0][0] == {"i": 0, "s": "val_0"}
    assert got[0][-1] == {"i": 399, "s": "val_399"}


def test_empty_and_whitespace_only_stream():
    assert _parse_chunks([]) == []
    assert _parse_chunks([""]) == []
    assert _parse_chunks(["   \t\r\n  "]) == []
