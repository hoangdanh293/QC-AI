# -*- coding: utf-8 -*-
"""
Robust JSON repair and safe loading utilities for LLM responses.
"""

import ast
import json
import re

_JSON_ATOM_VALUE_RE = re.compile(r'^(?:true|false|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)$')

_LATEX_ESC_WORDS: frozenset[str] = frozenset({
    # b*
    "bar", "begin", "beta", "big", "bigl", "bigr", "binom", "bot", "bowtie", "bullet",
    # f*
    "flat", "forall", "frac", "frown",
    # n*
    "nabla", "natural", "ne", "neq", "ngeq", "ni", "nleq", "not", "notin", "nu",
    # r*
    "rangle", "rbrace", "rceil", "rfloor", "rho", "right", "rightarrow", "Rightarrow",
    # t*
    "tan", "tanh", "tau", "text", "textbf", "textit", "textrm", "textsf", "textstyle",
    "texttt", "tfrac", "therefore", "theta", "Theta", "tilde", "times", "to", "top",
    "triangle", "triangleq",
})


def _fix_invalid_json_escapes(s: str) -> str:
    """Escape invalid backslashes and bare LaTeX commands inside double-quoted JSON strings."""
    out = []
    in_string = False
    escape = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if not in_string:
            if ch == '"':
                in_string = True
            out.append(ch)
            i += 1
        else:
            if escape:
                escape = False
                if ch in 'bfnrt' and i + 1 < n and s[i + 1].isalpha():
                    j = i + 1
                    while j < n and s[j].isalpha():
                        j += 1
                    if s[i:j] in _LATEX_ESC_WORDS:
                        out.append('\\\\' + ch)
                        i += 1
                        continue
                if ch in '"\\/bfnrt':
                    out.append('\\' + ch)
                elif ch == 'u':
                    hex_part = s[i + 1:i + 5]
                    if len(hex_part) == 4 and all(c in '0123456789abcdefABCDEF' for c in hex_part):
                        out.append('\\u')
                    else:
                        out.append('\\\\u')
                else:
                    out.append('\\\\' + ch)
                i += 1
            else:
                if ch == '\\':
                    if i == n - 1:
                        out.append('\\\\')
                    else:
                        escape = True
                    i += 1
                elif ch == '"':
                    in_string = False
                    out.append(ch)
                    i += 1
                else:
                    out.append(ch)
                    i += 1
    return "".join(out)


def _tokenize_json(s: str) -> list[tuple[str, str]]:
    """Tokenize JSON text while preserving double-quoted string literals intact."""
    tokens: list[tuple[str, str]] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            j = i + 1
            esc = False
            closed = False
            while j < n:
                cj = s[j]
                if esc:
                    esc = False
                elif cj == '\\':
                    esc = True
                elif cj == '"':
                    closed = True
                    j += 1
                    break
                j += 1
            tokens.append(("STRING" if closed else "UNCLOSED_STRING", s[i:j]))
            i = j
        elif ch == '{':
            tokens.append(("LBRACE", ch))
            i += 1
        elif ch == '}':
            tokens.append(("RBRACE", ch))
            i += 1
        elif ch == '[':
            tokens.append(("LBRACK", ch))
            i += 1
        elif ch == ']':
            tokens.append(("RBRACK", ch))
            i += 1
        elif ch == ':':
            tokens.append(("COLON", ch))
            i += 1
        elif ch == ',':
            tokens.append(("COMMA", ch))
            i += 1
        elif ch.isspace():
            j = i + 1
            while j < n and s[j].isspace():
                j += 1
            tokens.append(("WS", s[i:j]))
            i = j
        else:
            j = i + 1
            while j < n and not s[j].isspace() and s[j] not in '"{}[]:,':
                j += 1
            tokens.append(("ATOM", s[i:j]))
            i = j
    return tokens


def _repair_json_tokens(s: str) -> str:
    """Repair invalid escapes, trailing commas, and missing commas outside string literals."""
    escaped = _fix_invalid_json_escapes(s)
    tokens = _tokenize_json(escaped)
    out: list[str] = []
    last_sig_type: str | None = None
    last_sig_text: str = ""
    ws_since_last: str = ""
    n = len(tokens)

    def _next_non_ws(start_idx: int) -> tuple[str, str] | None:
        for k in range(start_idx, n):
            if tokens[k][0] != "WS":
                return tokens[k]
        return None

    for idx, (ttype, ttext) in enumerate(tokens):
        if ttype == "WS":
            ws_since_last += ttext
            out.append(ttext)
            continue

        if ttype == "COMMA":
            nxt = _next_non_ws(idx + 1)
            if nxt is not None and nxt[0] in ("RBRACE", "RBRACK", "COMMA"):
                # Drop trailing or duplicate comma before closing brace/bracket
                continue
            out.append(ttext)
            last_sig_type = ttype
            last_sig_text = ttext
            ws_since_last = ""
            continue

        # Insert missing comma between adjacent value/key tokens outside strings
        need_comma = False
        if last_sig_type in ("RBRACE", "RBRACK") and ttype in ("STRING", "LBRACE", "LBRACK", "ATOM"):
            need_comma = True
        elif last_sig_type == "STRING" and ttype in ("STRING", "LBRACE", "LBRACK"):
            if "\n" in ws_since_last or ttype in ("LBRACE", "LBRACK"):
                need_comma = True
        elif last_sig_type == "STRING" and ttype == "ATOM" and _JSON_ATOM_VALUE_RE.match(ttext):
            if "\n" in ws_since_last:
                need_comma = True
        elif last_sig_type == "ATOM" and _JSON_ATOM_VALUE_RE.match(last_sig_text):
            if ttype in ("STRING", "LBRACE", "LBRACK"):
                need_comma = True
            elif ttype == "ATOM" and _JSON_ATOM_VALUE_RE.match(ttext):
                need_comma = True

        if need_comma:
            out.append(",")

        out.append(ttext)
        last_sig_type = ttype
        last_sig_text = ttext
        ws_since_last = ""

    return "".join(out)


def _safe_python_literal_eval(s: str) -> dict | list | None:
    """Parse Python-style dict/list literals by converting null/true/false ONLY outside quoted strings."""
    out: list[str] = []
    i = 0
    n = len(s)
    quote_char: str | None = None
    escape = False
    _TOKEN_MAP = {"null": "None", "true": "True", "false": "False"}

    while i < n:
        ch = s[i]
        if quote_char is not None:
            out.append(ch)
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == quote_char:
                quote_char = None
            i += 1
        else:
            if ch in ('"', "'"):
                quote_char = ch
                out.append(ch)
                i += 1
            elif ch.isalpha() or ch == '_':
                j = i + 1
                while j < n and (s[j].isalnum() or s[j] == '_'):
                    j += 1
                word = s[i:j]
                out.append(_TOKEN_MAP.get(word, word))
                i = j
            else:
                out.append(ch)
                i += 1

    try:
        res = ast.literal_eval("".join(out))
        if isinstance(res, (dict, list)):
            return res
    except Exception:
        pass
    return None


def _find_balanced_span(text: str, start_idx: int, open_ch: str, close_ch: str) -> int | None:
    """Find matching closing delimiter index using string-literal-aware depth tracking."""
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != open_ch:
        return None
    depth = 0
    quote_char: str | None = None
    escape = False
    for i in range(start_idx, len(text)):
        ch = text[i]
        if quote_char is not None:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == quote_char:
                quote_char = None
        else:
            if ch in ('"', "'"):
                quote_char = ch
            elif ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return i
    return None


def safe_json_loads(
    json_str: str | None,
    expected_type: str | None = None,
    strict_type: bool = False,
) -> dict | list | None:
    exp: str | None = None
    if isinstance(expected_type, str):
        norm_exp = expected_type.strip().lower()
        if norm_exp in ("list", "array"):
            exp = "list"
        elif norm_exp == "dict":
            exp = "dict"

    if not json_str or not str(json_str).strip():
        return [] if exp == "list" else {}

    raw = str(json_str).strip()

    # Strip outer markdown code fences case-insensitively
    stripped = re.sub(r'^```(?:json)?\s*', '', raw, flags=re.IGNORECASE)
    stripped = re.sub(r'\s*```$', '', stripped).strip()

    sources: list[str] = []
    if raw.startswith(("{", "[")):
        sources.append(raw)
    if stripped and stripped not in sources:
        sources.append(stripped)
    for m in re.finditer(r'```(?:json)?\s*([\s\S]*?)\s*```', raw, flags=re.IGNORECASE):
        inner = m.group(1).strip()
        if inner and inner not in sources:
            sources.append(inner)
    if raw not in sources:
        sources.append(raw)

    def _try_parse(s: str) -> dict | list | None:
        # 1. Preserve bare LaTeX commands (\times, \frac, \text...) before json.loads
        try:
            fixed_esc = _fix_invalid_json_escapes(s)
            if fixed_esc != s:
                res = json.loads(fixed_esc, strict=False)
                if isinstance(res, (dict, list)):
                    return res
        except Exception:
            pass

        # 2. Standard json.loads
        try:
            res = json.loads(s, strict=False)
            if isinstance(res, (dict, list)):
                return res
        except Exception:
            pass

        # 3. Token/state-machine repair (escapes + trailing commas + missing commas)
        try:
            repaired = _repair_json_tokens(s)
            res = json.loads(repaired, strict=False)
            if isinstance(res, (dict, list)):
                return res
        except Exception:
            pass

        # 4. String-aware Python literal fallback (for single-quoted dicts/lists)
        res = _safe_python_literal_eval(s)
        if res is not None:
            return res

        return None

    def _matches_expected(val: dict | list) -> bool:
        if exp == "dict":
            return isinstance(val, dict)
        if exp == "list":
            return isinstance(val, list)
        return True

    def _parse_source(text: str) -> tuple[dict | list | None, bool]:
        """Parse a single source text. Returns (parsed_val, root_type_mismatch_for_strict)."""
        array_start = text.find('[')
        array_end = text.rfind(']')
        dict_start = text.find('{')
        dict_end = text.rfind('}')

        dict_cands: list[str] = []
        if dict_start != -1:
            d_bal = _find_balanced_span(text, dict_start, '{', '}')
            if d_bal is not None and d_bal > dict_start:
                dict_cands.append(text[dict_start:d_bal + 1])
            if dict_end > dict_start:
                s_slice = text[dict_start:dict_end + 1]
                if s_slice not in dict_cands:
                    dict_cands.append(s_slice)
        else:
            d_bal = None

        list_cands: list[str] = []
        if array_start != -1:
            a_bal = _find_balanced_span(text, array_start, '[', ']')
            if a_bal is not None and a_bal > array_start:
                list_cands.append(text[array_start:a_bal + 1])
            if array_end > array_start:
                s_slice = text[array_start:array_end + 1]
                if s_slice not in list_cands:
                    list_cands.append(s_slice)
        else:
            a_bal = None

        dict_encloses_list = (
            dict_start != -1 and array_start != -1 and dict_start < array_start
            and ((d_bal is not None and array_start < d_bal) or (d_bal is None and dict_end > array_end))
        )
        list_encloses_dict = (
            array_start != -1 and dict_start != -1 and array_start < dict_start
            and ((a_bal is not None and dict_start < a_bal) or (a_bal is None and array_end > dict_end))
        )

        # If one container encloses the other, try the enclosing container first;
        # if it parses validly as the opposite type under strict_type=True, do NOT unwrap its inner child.
        if dict_encloses_list:
            for cand in dict_cands:
                res = _try_parse(cand)
                if res is not None:
                    if _matches_expected(res):
                        return res, False
                    if not strict_type:
                        return res, False
                    return None, True
            groups = [list_cands, [text]]
        elif list_encloses_dict:
            for cand in list_cands:
                res = _try_parse(cand)
                if res is not None:
                    if _matches_expected(res):
                        return res, False
                    if not strict_type:
                        return res, False
                    return None, True
            groups = [dict_cands, [text]]
        elif exp == "dict":
            groups = [dict_cands, list_cands, [text]]
        elif exp == "list":
            groups = [list_cands, dict_cands, [text]]
        else:
            if array_start != -1 and (dict_start == -1 or array_start < dict_start):
                groups = [list_cands, dict_cands, [text]]
            else:
                groups = [dict_cands, list_cands, [text]]

        seen: set[str] = set()
        first_alt: dict | list | None = None
        for grp in groups:
            for cand in grp:
                if not cand or cand in seen:
                    continue
                seen.add(cand)
                res = _try_parse(cand)
                if res is not None:
                    if _matches_expected(res):
                        return res, False
                    if not strict_type and first_alt is None:
                        first_alt = res
        return first_alt, False

    first_alt_global: dict | list | None = None
    for src in sources:
        res, _ = _parse_source(src)
        if res is not None:
            if _matches_expected(res):
                return res
            if not strict_type and first_alt_global is None:
                first_alt_global = res

    if not strict_type and first_alt_global is not None:
        return first_alt_global

    return None
