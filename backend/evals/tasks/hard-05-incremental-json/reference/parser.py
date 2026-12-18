"""Strict streaming incremental RFC 8259 JSON parser (no stdlib json)."""
from __future__ import annotations

from typing import Any, List, Optional, Tuple


class JSONParseError(ValueError):
    """Raised when the JSON stream violates strict RFC 8259 grammar."""

    def __init__(self, message: str, offset: int) -> None:
        self.message = message
        self.offset = offset
        super().__init__(f"{message} at offset {offset}")


_WHITESPACE = frozenset((" ", "\t", "\n", "\r"))
_DIGITS = frozenset("0123456789")
_NONZERO_DIGITS = frozenset("123456789")
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")

_SIMPLE_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}

# Parser states
_S_VALUE = 0          # Expecting start of a value (root or after container syntax)
_S_OBJ_START = 1      # Just saw '{', expecting '}' or key string
_S_OBJ_KEY = 2        # After ',' in object, expecting key string
_S_OBJ_COLON = 3      # After object key, expecting ':'
_S_OBJ_AFTER_VAL = 4  # After object value, expecting ',' or '}'
_S_ARR_START = 5      # Just saw '[', expecting ']' or value
_S_ARR_AFTER_VAL = 6  # After array value, expecting ',' or ']'
_S_STRING = 7         # Inside a JSON string
_S_ESCAPE = 8         # Just saw '\' inside a string
_S_UNICODE = 9        # Reading 4 hex digits after '\u'
_S_HIGH_SURR_WAIT = 10  # Saw high surrogate; must see '\' next
_S_HIGH_SURR_U = 11     # Saw high surrogate + '\'; must see 'u' next
_S_LOW_SURR_HEX = 12    # Reading 4 hex digits of low surrogate
_S_NUMBER = 13        # Inside a JSON number
_S_LITERAL = 14       # Inside true/false/null

# Number sub-states
_N_AFTER_MINUS = 0
_N_ZERO = 1
_N_INT = 2
_N_FRAC_START = 3
_N_FRAC = 4
_N_EXP_START = 5
_N_EXP_SIGN = 6
_N_EXP = 7

# Frame kinds on container stack
_F_ARRAY = 0
_F_OBJECT = 1


class StreamingJSONParser:
    """Strict, non-recursive, O(N) incremental RFC 8259 JSON parser."""

    def __init__(self, max_depth: int = 128) -> None:
        if max_depth < 1:
            raise ValueError("max_depth must be >= 1")
        self.max_depth = max_depth
        self._offset: int = 0
        self._state: int = _S_VALUE
        # Stack of [_F_ARRAY, list] or [_F_OBJECT, dict, current_key]
        self._stack: List[Any] = []
        # Context for string parsing: True if currently reading an object key
        self._str_is_key: bool = False
        self._str_parts: List[str] = []
        self._hex_buf: List[str] = []
        self._high_surr: Optional[int] = None
        # Number parsing state
        self._num_parts: List[str] = []
        self._num_state: int = _N_AFTER_MINUS
        self._num_is_float: bool = False
        # Literal parsing state
        self._lit_target: str = ""
        self._lit_pos: int = 0
        self._lit_value: Any = None
        # Completed top-level values for current feed/finish call
        self._out: List[object] = []

    def _error(self, message: str, offset: Optional[int] = None) -> JSONParseError:
        return JSONParseError(message, self._offset if offset is None else offset)

    def _emit_value(self, value: Any) -> None:
        if not self._stack:
            self._out.append(value)
            self._state = _S_VALUE
            return
        frame = self._stack[-1]
        if frame[0] == _F_ARRAY:
            frame[1].append(value)
            self._state = _S_ARR_AFTER_VAL
        else:
            key = frame[2]
            frame[1][key] = value
            frame[2] = None
            self._state = _S_OBJ_AFTER_VAL

    def _finish_string(self) -> None:
        s = "".join(self._str_parts)
        self._str_parts.clear()
        if self._str_is_key:
            self._str_is_key = False
            self._stack[-1][2] = s
            self._state = _S_OBJ_COLON
        else:
            self._emit_value(s)

    def _finish_number(self, end_offset: int) -> None:
        ns = self._num_state
        if ns not in (_N_ZERO, _N_INT, _N_FRAC, _N_EXP):
            raise self._error("Incomplete number", end_offset)
        raw = "".join(self._num_parts)
        self._num_parts.clear()
        if self._num_is_float:
            val: Any = float(raw)
        else:
            val = int(raw)
        self._num_is_float = False
        self._emit_value(val)

    def _start_value(self, ch: str) -> None:
        if ch in _WHITESPACE:
            return
        if ch == "{":
            if len(self._stack) + 1 > self.max_depth:
                raise self._error(f"Maximum nesting depth ({self.max_depth}) exceeded")
            self._stack.append([_F_OBJECT, {}, None])
            self._state = _S_OBJ_START
        elif ch == "[":
            if len(self._stack) + 1 > self.max_depth:
                raise self._error(f"Maximum nesting depth ({self.max_depth}) exceeded")
            self._stack.append([_F_ARRAY, []])
            self._state = _S_ARR_START
        elif ch == '"':
            self._str_is_key = False
            self._str_parts.clear()
            self._state = _S_STRING
        elif ch == "-":
            self._num_parts.clear()
            self._num_parts.append(ch)
            self._num_state = _N_AFTER_MINUS
            self._num_is_float = False
            self._state = _S_NUMBER
        elif ch == "0":
            self._num_parts.clear()
            self._num_parts.append(ch)
            self._num_state = _N_ZERO
            self._num_is_float = False
            self._state = _S_NUMBER
        elif ch in _NONZERO_DIGITS:
            self._num_parts.clear()
            self._num_parts.append(ch)
            self._num_state = _N_INT
            self._num_is_float = False
            self._state = _S_NUMBER
        elif ch == "t":
            self._lit_target = "true"
            self._lit_pos = 1
            self._lit_value = True
            self._state = _S_LITERAL
        elif ch == "f":
            self._lit_target = "false"
            self._lit_pos = 1
            self._lit_value = False
            self._state = _S_LITERAL
        elif ch == "n":
            self._lit_target = "null"
            self._lit_pos = 1
            self._lit_value = None
            self._state = _S_LITERAL
        else:
            raise self._error(f"Unexpected character {ch!r}")

    def feed(self, chunk: str) -> List[object]:
        if not isinstance(chunk, str):
            raise TypeError("chunk must be a str")
        self._out = []
        n = len(chunk)
        i = 0
        offset = self._offset

        while i < n:
            ch = chunk[i]
            state = self._state

            if state == _S_STRING:
                # Fast scan for normal string characters inside this chunk
                if ch != '"' and ch != "\\" and ord(ch) >= 0x20:
                    start = i
                    i += 1
                    while i < n:
                        c2 = chunk[i]
                        if c2 == '"' or c2 == "\\" or ord(c2) < 0x20:
                            break
                        i += 1
                    self._str_parts.append(chunk[start:i])
                    offset += i - start
                    continue
                if ch == '"':
                    self._offset = offset
                    self._finish_string()
                    offset += 1
                    i += 1
                    continue
                if ch == "\\":
                    self._state = _S_ESCAPE
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Unescaped control character {ch!r}", offset)

            if state == _S_VALUE:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                self._offset = offset
                self._start_value(ch)
                offset += 1
                i += 1
                continue

            if state == _S_OBJ_START:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                if ch == "}":
                    _, obj, _ = self._stack.pop()
                    self._emit_value(obj)
                    offset += 1
                    i += 1
                    continue
                if ch == '"':
                    self._str_is_key = True
                    self._str_parts.clear()
                    self._state = _S_STRING
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Expected object key or '}}', got {ch!r}", offset)

            if state == _S_OBJ_KEY:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                if ch == '"':
                    self._str_is_key = True
                    self._str_parts.clear()
                    self._state = _S_STRING
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Expected object key string, got {ch!r}", offset)

            if state == _S_OBJ_COLON:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                if ch == ":":
                    self._state = _S_VALUE
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Expected ':', got {ch!r}", offset)

            if state == _S_OBJ_AFTER_VAL:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                if ch == ",":
                    self._state = _S_OBJ_KEY
                    offset += 1
                    i += 1
                    continue
                if ch == "}":
                    _, obj, _ = self._stack.pop()
                    self._emit_value(obj)
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Expected ',' or '}}', got {ch!r}", offset)

            if state == _S_ARR_START:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                if ch == "]":
                    _, arr = self._stack.pop()
                    self._emit_value(arr)
                    offset += 1
                    i += 1
                    continue
                self._offset = offset
                self._start_value(ch)
                offset += 1
                i += 1
                continue

            if state == _S_ARR_AFTER_VAL:
                if ch in _WHITESPACE:
                    offset += 1
                    i += 1
                    continue
                if ch == ",":
                    self._state = _S_VALUE
                    offset += 1
                    i += 1
                    continue
                if ch == "]":
                    _, arr = self._stack.pop()
                    self._emit_value(arr)
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Expected ',' or ']', got {ch!r}", offset)

            if state == _S_ESCAPE:
                mapped = _SIMPLE_ESCAPES.get(ch)
                if mapped is not None:
                    self._str_parts.append(mapped)
                    self._state = _S_STRING
                    offset += 1
                    i += 1
                    continue
                if ch == "u":
                    self._hex_buf.clear()
                    self._state = _S_UNICODE
                    offset += 1
                    i += 1
                    continue
                raise self._error(f"Invalid escape sequence '\\{ch}'", offset)

            if state == _S_UNICODE:
                if ch not in _HEX_DIGITS:
                    raise self._error(f"Invalid hex digit {ch!r} in \\u escape", offset)
                self._hex_buf.append(ch)
                if len(self._hex_buf) == 4:
                    code = int("".join(self._hex_buf), 16)
                    self._hex_buf.clear()
                    if 0xD800 <= code <= 0xDBFF:
                        self._high_surr = code
                        self._state = _S_HIGH_SURR_WAIT
                    elif 0xDC00 <= code <= 0xDFFF:
                        raise self._error("Unexpected lone low surrogate", offset)
                    else:
                        self._str_parts.append(chr(code))
                        self._state = _S_STRING
                offset += 1
                i += 1
                continue

            if state == _S_HIGH_SURR_WAIT:
                if ch != "\\":
                    raise self._error("High surrogate must be followed by low surrogate", offset)
                self._state = _S_HIGH_SURR_U
                offset += 1
                i += 1
                continue

            if state == _S_HIGH_SURR_U:
                if ch != "u":
                    raise self._error("High surrogate must be followed by \\uXXXX low surrogate", offset)
                self._hex_buf.clear()
                self._state = _S_LOW_SURR_HEX
                offset += 1
                i += 1
                continue

            if state == _S_LOW_SURR_HEX:
                if ch not in _HEX_DIGITS:
                    raise self._error(f"Invalid hex digit {ch!r} in low surrogate escape", offset)
                self._hex_buf.append(ch)
                if len(self._hex_buf) == 4:
                    low = int("".join(self._hex_buf), 16)
                    self._hex_buf.clear()
                    if not (0xDC00 <= low <= 0xDFFF):
                        raise self._error("Expected low surrogate (0xDC00-0xDFFF)", offset)
                    high = self._high_surr
                    assert high is not None
                    self._high_surr = None
                    codepoint = 0x10000 + ((high - 0xD800) << 10) + (low - 0xDC00)
                    self._str_parts.append(chr(codepoint))
                    self._state = _S_STRING
                offset += 1
                i += 1
                continue

            if state == _S_LITERAL:
                expected = self._lit_target[self._lit_pos]
                if ch != expected:
                    raise self._error(
                        f"Expected {expected!r} in literal {self._lit_target!r}, got {ch!r}",
                        offset,
                    )
                self._lit_pos += 1
                if self._lit_pos == len(self._lit_target):
                    self._emit_value(self._lit_value)
                offset += 1
                i += 1
                continue

            if state == _S_NUMBER:
                ns = self._num_state
                if ns == _N_AFTER_MINUS:
                    if ch == "0":
                        self._num_parts.append(ch)
                        self._num_state = _N_ZERO
                    elif ch in _NONZERO_DIGITS:
                        self._num_parts.append(ch)
                        self._num_state = _N_INT
                    else:
                        raise self._error(f"Expected digit after '-', got {ch!r}", offset)
                    offset += 1
                    i += 1
                    continue

                if ns == _N_ZERO:
                    if ch == ".":
                        self._num_parts.append(ch)
                        self._num_is_float = True
                        self._num_state = _N_FRAC_START
                        offset += 1
                        i += 1
                        continue
                    if ch == "e" or ch == "E":
                        self._num_parts.append(ch)
                        self._num_is_float = True
                        self._num_state = _N_EXP_START
                        offset += 1
                        i += 1
                        continue
                    if ch in _DIGITS:
                        raise self._error("Leading zeros are not allowed in JSON numbers", offset)
                    # Delimiter ends the number; re-process `ch` in post-number state
                    self._offset = offset
                    self._finish_number(offset)
                    if not self._stack and ch not in _WHITESPACE and ch not in ('{', '[', '"'):
                        raise self._error(f"Unexpected character {ch!r} after number", offset)
                    continue

                if ns == _N_INT:
                    if ch in _DIGITS:
                        self._num_parts.append(ch)
                        offset += 1
                        i += 1
                        continue
                    if ch == ".":
                        self._num_parts.append(ch)
                        self._num_is_float = True
                        self._num_state = _N_FRAC_START
                        offset += 1
                        i += 1
                        continue
                    if ch == "e" or ch == "E":
                        self._num_parts.append(ch)
                        self._num_is_float = True
                        self._num_state = _N_EXP_START
                        offset += 1
                        i += 1
                        continue
                    self._offset = offset
                    self._finish_number(offset)
                    if not self._stack and ch not in _WHITESPACE and ch not in ('{', '[', '"'):
                        raise self._error(f"Unexpected character {ch!r} after number", offset)
                    continue

                if ns == _N_FRAC_START:
                    if ch in _DIGITS:
                        self._num_parts.append(ch)
                        self._num_state = _N_FRAC
                        offset += 1
                        i += 1
                        continue
                    raise self._error(f"Expected digit after decimal point, got {ch!r}", offset)

                if ns == _N_FRAC:
                    if ch in _DIGITS:
                        self._num_parts.append(ch)
                        offset += 1
                        i += 1
                        continue
                    if ch == "e" or ch == "E":
                        self._num_parts.append(ch)
                        self._num_state = _N_EXP_START
                        offset += 1
                        i += 1
                        continue
                    self._offset = offset
                    self._finish_number(offset)
                    if not self._stack and ch not in _WHITESPACE and ch not in ('{', '[', '"'):
                        raise self._error(f"Unexpected character {ch!r} after number", offset)
                    continue

                if ns == _N_EXP_START:
                    if ch == "+" or ch == "-":
                        self._num_parts.append(ch)
                        self._num_state = _N_EXP_SIGN
                        offset += 1
                        i += 1
                        continue
                    if ch in _DIGITS:
                        self._num_parts.append(ch)
                        self._num_state = _N_EXP
                        offset += 1
                        i += 1
                        continue
                    raise self._error(f"Expected sign or digit in exponent, got {ch!r}", offset)

                if ns == _N_EXP_SIGN:
                    if ch in _DIGITS:
                        self._num_parts.append(ch)
                        self._num_state = _N_EXP
                        offset += 1
                        i += 1
                        continue
                    raise self._error(f"Expected digit after exponent sign, got {ch!r}", offset)

                if ns == _N_EXP:
                    if ch in _DIGITS:
                        self._num_parts.append(ch)
                        offset += 1
                        i += 1
                        continue
                    self._offset = offset
                    self._finish_number(offset)
                    if not self._stack and ch not in _WHITESPACE and ch not in ('{', '[', '"'):
                        raise self._error(f"Unexpected character {ch!r} after number", offset)
                    continue

        self._offset = offset
        out = self._out
        self._out = []
        return out

    def finish(self) -> List[object]:
        self._out = []
        if self._state == _S_NUMBER:
            if self._stack:
                raise self._error("Unexpected end of stream inside container", self._offset)
            self._finish_number(self._offset)
        elif self._state != _S_VALUE or self._stack:
            raise self._error("Unexpected end of JSON stream", self._offset)
        out = self._out
        self._out = []
        return out
