"""Just enough .env parsing to compare which variables are defined."""

import re

_ASSIGNMENT = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=\s*(.*)")


def parse(text):
    """Return {name: value}. Quoted values may span lines."""
    values = {}
    lines = iter(text.lstrip("\ufeff").splitlines())
    for line in lines:
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        name, value = match.groups()
        quote = value[:1]
        if quote and quote in "\"'`":
            value = value[1:]
            while quote not in value:
                following = next(lines, None)
                if following is None:
                    break
                value += "\n" + following
            value = value.partition(quote)[0]
        else:
            value = re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()
        values[name] = value
    return values


def load(path):
    with open(path, encoding="utf-8") as fh:
        return parse(fh.read())


def compare(example, actual):
    """Return (missing, empty, extra) variable names, sorted.

    A variable counts as empty only if the example gives it a value; a blank in
    the example usually means it is optional.
    """
    missing = sorted(set(example) - set(actual))
    extra = sorted(set(actual) - set(example))
    empty = sorted(n for n in example if example[n] and actual.get(n) == "")
    return missing, empty, extra
