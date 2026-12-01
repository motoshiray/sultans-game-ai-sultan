"""宽松读《苏丹的游戏》配置：去注释、去尾逗号，重复键收成列表。只读。"""
import json
import re


def _strip(text):
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
            i += 1; continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if text.startswith("//", i):
            j = text.find("\n", i); i = n if j < 0 else j; continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        out.append(c); i += 1
    s = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", s)


def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            if not isinstance(d[k], list) or not getattr(d[k], "_dup", False):
                lst = _Dup([d[k]]); d[k] = lst
            d[k].append(v)
        else:
            d[k] = v
    return d


class _Dup(list):
    _dup = True


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.loads(_strip(f.read()), object_pairs_hook=_pairs)
