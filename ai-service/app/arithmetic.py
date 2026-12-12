"""Cevaptaki hesaplamaların kontrolü ("a × b = c").

7B modeller aritmetikte hata yapabiliyor (gerçek denemede: 40 × 12,90 × 0,85 = 435,40 yazdı; doğrusu 438,60).
Bu modül cevaba DOKUNMAZ: işlemleri Python ile yeniden hesaplar ve sonucu `diagnostics.math_checks` alanına
yazar. Değerlendirmede "hesap doğruluğu" metriği buradan ölçülür.

Tanınan biçimler:
  "40 kWh × 12,90 TL = 516,00 TL"                       (birimler yok sayılır)
  "345,00 TL × 0,85 = 293,25 TL × 0,85 = 249,26 TL"     (zincir: her "=" ayrı kontrol edilir)
  "12,90 TL × (1 - 0,15) = 10,965 TL/kWh"               (parantez, + - × ÷ / *)
  "345,00 TL × %15 = 51,75 TL"                          (yüzde → /100)
  Türkçe sayı biçimi: 1.234,56 · 12,90 · 10,965
"""
from __future__ import annotations

import ast
import operator
import re

UNITS = {"kwh", "kw", "tl", "tl/kwh", "₺", "dakika", "dk", "saat", "sa", "adet", "ay", "gün", "lira", "kuruş"}
OPERATORS = {"×": "*", "x": "*", "X": "*", "*": "*", "÷": "/", "/": "/", "+": "+", "-": "-", "−": "-", "–": "-"}

_TOKEN = re.compile(r"%?\d+(?:[.,]\d+)*%?|[×xX*÷/+\-−–()]|[^\W\d_][\w/]*|₺|\S")
_NUMBER = re.compile(r"%?\d+(?:[.,]\d+)*%?")
_RHS = re.compile(r"\s*(%?\d+(?:[.,]\d+)*%?)")


def parse_number(token: str) -> float:
    """Türkçe (1.234,56 / 12,90) ve İngilizce (12.90) yazımı sayıya çevirir; yüzde işareti /100 demektir."""
    pct = "%" in token
    s = token.replace("%", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):     # 1.234 → bin ayırıcı
        s = s.replace(".", "")
    value = float(s)
    return value / 100 if pct else value


def _decimals(token: str) -> int:
    m = re.search(r"[.,](\d+)%?$", token)
    if not m or re.fullmatch(r"\d{1,3}(?:\.\d{3})+", token.replace("%", "")):
        return 0
    return len(m.group(1))


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _safe_eval(expr: str) -> float:
    """Sadece + - * / ve parantez; eval() kullanılmaz."""
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -ev(node.operand)
        raise ValueError("desteklenmeyen ifade")
    return ev(ast.parse(expr, mode="eval"))


def _lhs_tokens(region: str) -> list[str]:
    """'=' işaretinin solundaki bölgeden, sondan geriye doğru yalnızca sayı/işlem/birim içeren en uzun parça."""
    tokens = _TOKEN.findall(region)
    suffix: list[str] = []
    for tok in reversed(tokens):
        if _NUMBER.fullmatch(tok) or tok in OPERATORS or tok in "()" or tok.lower() in UNITS:
            suffix.append(tok)
        else:
            break
    suffix.reverse()
    while suffix and (suffix[0] in OPERATORS or suffix[0] == ")" or suffix[0].lower() in UNITS):
        suffix.pop(0)                    # baştaki sahipsiz işlem/birim
    # parantez dengesizse açılan parantezden öncesini at
    while suffix and suffix.count("(") != suffix.count(")"):
        if "(" in suffix and suffix.count("(") > suffix.count(")"):
            suffix = suffix[suffix.index("(") + 1:]
        else:
            return []
    return suffix


def _allowed(tok: str) -> bool:
    return bool(_NUMBER.fullmatch(tok)) or tok in OPERATORS or tok in "()" or tok.lower() in UNITS


def _rhs_tokens(region: str) -> list[str]:
    """'=' işaretinin sağındaki, sayı/işlem/birim içeren baştaki parça (bir sonraki '='e kadar)."""
    prefix: list[str] = []
    for tok in _TOKEN.findall(region):
        if not _allowed(tok):
            break
        prefix.append(tok)
    while prefix and (prefix[-1] in OPERATORS or prefix[-1] == "(" or prefix[-1].lower() in UNITS):
        prefix.pop()
    while prefix and prefix.count("(") != prefix.count(")"):
        if prefix.count(")") > prefix.count("("):
            prefix = prefix[:len(prefix) - prefix[::-1].index(")") - 1]
        else:
            return prefix[:prefix.index("(")] if prefix.index("(") > 0 else []
    while prefix and (prefix[-1] in OPERATORS or prefix[-1].lower() in UNITS):
        prefix.pop()
    return prefix


def _evaluate(tokens: list[str]) -> tuple[float | None, int, bool]:
    """(değer, sayı adedi, işlem var mı)"""
    parts, numbers, has_op = [], 0, False
    for tok in tokens:
        if _NUMBER.fullmatch(tok):
            parts.append(repr(parse_number(tok)))
            numbers += 1
        elif tok in OPERATORS:
            parts.append(OPERATORS[tok])
            has_op = True
        elif tok in "()":
            parts.append(tok)
    try:
        return _safe_eval(" ".join(parts)), numbers, has_op
    except (ValueError, SyntaxError, ZeroDivisionError):
        return None, numbers, has_op


def _boundary_after(text: str, pos: int) -> int:
    ends = [i for i in (text.find(sep, pos) for sep in ("=", "\n", ";")) if i != -1]
    return min(ends) if ends else len(text)


def check_arithmetic(answer: str) -> list[dict]:
    checks: list[dict] = []
    for m in re.finditer("=", answer):
        start = 0
        for sep in ("=", "\n", ":", ";"):
            start = max(start, answer.rfind(sep, 0, m.start()) + 1)
        lhs = _lhs_tokens(answer[start:m.start()])
        rhs = _rhs_tokens(answer[m.end():_boundary_after(answer, m.end())])
        if not lhs or not rhs:
            continue
        computed, numbers, has_op = _evaluate(lhs)
        if computed is None or numbers < 2 or not has_op:
            continue
        stated, rhs_numbers, rhs_has_op = _evaluate(rhs)
        if stated is None:
            continue
        if rhs_has_op and rhs_numbers >= 2:           # "a × (1 - b) = a × c": iki ifade karşılaştırılır
            tolerance = 0.005 + 1e-6
        else:
            stated_tok = next(t for t in rhs if _NUMBER.fullmatch(t))
            rhs = [stated_tok]
            tolerance = 0.5 * 10 ** -_decimals(stated_tok) + 1e-6
            if "%" in stated_tok:
                tolerance /= 100
        checks.append({
            "expression": f"{' '.join(lhs)} = {' '.join(rhs)}",
            "stated": round(stated, 4),
            "computed": round(computed, 4),
            "ok": abs(computed - stated) <= tolerance,
        })
    return checks
