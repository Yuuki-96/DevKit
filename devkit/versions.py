"""Version range matching for the constraints projects actually write.

Covers PEP 440 specifiers (``>=3.11,<3.14``, ``~=3.11``, ``==3.12.*``) and npm
ranges (``^20.1 || >=22``, ``18.x``, ``18 - 20``). Pre-releases are ignored.
Anything else raises ValueError so callers can say so instead of guessing.
"""

import re

_NUMBER = r"[vV]?(\d+(?:\.(?:\d+|[xX*]))*)"
_PEP440 = re.compile(r"(~=|===?|!=|<=|>=|<|>)\s*" + _NUMBER + r"$")
_NPM = re.compile(r"(\^|~|<=|>=|<|>|=)?\s*" + _NUMBER + r"(?:[-+][\w.+-]+)?")


def parse(text):
    """Extract (major, minor, patch) from something like 'v20.11.1'."""
    match = re.search(r"\d+(?:\.\d+)*", text)
    if not match:
        raise ValueError(f"no version in {text!r}")
    return _pad(tuple(int(p) for p in match.group().split(".")))


def _pad(parts):
    return (tuple(parts) + (0, 0, 0))[:3]


def _split(text):
    """'18.x' -> (18,), '3.11.4' -> (3, 11, 4)."""
    parts = []
    for piece in text.split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return tuple(parts[:3])


def _bump(parts):
    """The first version past everything starting with `parts`."""
    return _pad(parts[:-1] + (parts[-1] + 1,))


def _compare(op, version, parts, prefix):
    """Apply one operator. With `prefix`, '20' stands for all of 20.x.x."""
    low = _pad(parts)
    high = _bump(parts) if prefix and len(parts) < 3 else None
    if op == ">=":
        return version >= low
    if op == "<":
        return version < low
    if op == ">":
        return version >= high if high else version > low
    if op == "<=":
        return version < high if high else version <= low
    return low <= version < high if high else version == low


def match_pep440(version, spec):
    for clause in filter(None, (c.strip() for c in spec.split(","))):
        found = _PEP440.match(clause)
        if not found:
            raise ValueError(f"unsupported specifier {clause!r}")
        op, number = found.groups()
        parts = _split(number)
        if op == "~=":
            if len(parts) < 2:
                raise ValueError(f"unsupported specifier {clause!r}")
            ok = _pad(parts) <= version < _bump(parts[:-1])
        elif op == "!=":
            ok = not _compare("=", version, parts, prefix="*" in number)
        else:
            ok = _compare(op, version, parts, prefix="*" in number)
        if not ok:
            return False
    return True


def _match_npm_clause(version, op, number):
    parts = _split(number)
    if not parts:
        return True
    if op == "^":
        # Everything up to the next change of the leftmost non-zero number.
        fixed = next((i for i, p in enumerate(parts) if p), len(parts) - 1)
        return _pad(parts) <= version < _bump(parts[: fixed + 1])
    if op == "~":
        return _pad(parts) <= version < _bump(parts[:2])
    return _compare(op or "=", version, parts, prefix=True)


def match_npm(version, spec):
    return any([_match_npm_range(version, part.strip()) for part in spec.split("||")])


def _match_npm_range(version, text):
    if text in ("", "*", "x", "X", "latest"):
        return True
    hyphen = re.fullmatch(_NUMBER + r"\s+-\s+" + _NUMBER, text)
    if hyphen:
        low, high = hyphen.groups()
        return _match_npm_clause(version, ">=", low) and _match_npm_clause(
            version, "<=", high
        )
    if _NPM.sub("", text).strip():
        raise ValueError(f"unsupported range {text!r}")
    return all(_match_npm_clause(version, op, num) for op, num in _NPM.findall(text))
