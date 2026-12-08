"""Read Windows INF files into the pieces that driver matching needs.

An INF is an INI-like file with a few quirks: it can be ANSI or UTF-16, lines
continue with a trailing backslash, comments start at an unquoted semicolon,
and section names repeat across architectures with a decoration suffix.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

EPOCH_DATE = (0, 0, 0)


def read_text(path: str) -> str:
    """Decode an INF file, honouring the three encodings Windows ships."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:2] == b"\xff\xfe":
        return raw[2:].decode("utf-16-le", "replace")
    if raw[:2] == b"\xfe\xff":
        return raw[2:].decode("utf-16-be", "replace")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "replace")
    for codec in ("mbcs", "cp1252"):
        try:
            return raw.decode(codec, "replace")
        except LookupError:
            continue
    return raw.decode("latin-1", "replace")


def strip_comment(line: str) -> str:
    """Drop an INF comment, ignoring semicolons inside double quotes."""
    out = []
    quoted = False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        elif ch == ";" and not quoted:
            break
        out.append(ch)
    return "".join(out)


def parse_sections(text: str) -> Dict[str, List[str]]:
    """Split INF text into {lowercased section name: [logical lines]}."""
    sections: Dict[str, List[str]] = {}
    current: Optional[List[str]] = None
    carry = ""
    for physical in text.splitlines():
        line = strip_comment(physical).rstrip()
        if carry:
            line = carry + line.strip()
            carry = ""
        if line.endswith("\\"):
            carry = line[:-1]
            continue
        line = line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1].strip().lower(), [])
        elif current is not None:
            current.append(line)
    return sections


def split_entry(line: str) -> Tuple[str, List[str]]:
    """Split 'key = a, b, c' into ('key', ['a', 'b', 'c'])."""
    if "=" not in line:
        return line.strip(), []
    key, rhs = line.split("=", 1)
    values = [v.strip().strip('"') for v in rhs.split(",")]
    return key.strip(), values


def directive(lines: Sequence[str], name: str) -> Optional[str]:
    """First value of a directive such as DriverVer or FeatureScore."""
    target = name.lower()
    for line in lines:
        key, values = split_entry(line)
        if key.lower() == target:
            return ",".join(values).strip()
    return None


def parse_driver_ver(value: Optional[str]) -> Tuple[Tuple[int, int, int], Tuple[int, ...]]:
    """DriverVer=mm/dd/yyyy,a.b.c.d into a sortable (date, version) pair."""
    if not value:
        return EPOCH_DATE, ()
    parts = [p.strip() for p in value.split(",")]
    date = EPOCH_DATE
    version: Tuple[int, ...] = ()
    if parts and "/" in parts[0]:
        bits = parts[0].split("/")
        if len(bits) == 3 and all(b.strip().isdigit() for b in bits):
            month, day, year = (int(b) for b in bits)
            date = (year, month, day)
    if len(parts) > 1 and parts[1]:
        nums = []
        for chunk in parts[1].split("."):
            chunk = chunk.strip()
            nums.append(int(chunk) if chunk.isdigit() else 0)
        version = tuple(nums)
    return date, version


def parse_feature_score(value: Optional[str]) -> Optional[int]:
    """FeatureScore is written as a hexadecimal byte, with or without 0x."""
    if value is None:
        return None
    token = value.strip().split(",")[0].strip()
    if not token:
        return None
    try:
        return int(token, 16) & 0xFF
    except ValueError:
        return None


def parse_strings(lines: Sequence[str]) -> Dict[str, str]:
    """A [Strings] section, split on the first equals sign only."""
    out: Dict[str, str] = {}
    for line in lines:
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip().lower()] = value.strip().strip('"')
    return out


def expand_tokens(value: str, strings: Dict[str, str]) -> str:
    r"""Replace %token% references, which real device ids do use.

    Intel publishes software component ids as SWC\%SoftwareComponentId%_VEN8086,
    so a matcher that skips expansion simply never matches those devices.
    """
    if "%" not in value:
        return value
    out = []
    rest = value
    while True:
        start = rest.find("%")
        if start < 0:
            out.append(rest)
            break
        end = rest.find("%", start + 1)
        if end < 0:
            out.append(rest)
            break
        out.append(rest[:start])
        token = rest[start + 1:end]
        if not token:
            out.append("%")
        else:
            out.append(strings.get(token.lower(), "%" + token + "%"))
        rest = rest[end + 1:]
    return "".join(out)


@dataclass
class InfFile:
    """One published INF, parsed far enough to rank its device entries."""

    name: str
    path: str
    sections: Dict[str, List[str]] = field(default_factory=dict)
    _strings: Optional[Dict[str, str]] = None

    @classmethod
    def load(cls, path: str) -> "InfFile":
        sections = parse_sections(read_text(path))
        return cls(name=os.path.basename(path).lower(), path=path, sections=sections)

    @property
    def version(self) -> List[str]:
        return self.sections.get("version", [])

    @property
    def strings(self) -> Dict[str, str]:
        """[Strings], with any localised section layered on top."""
        if self._strings is None:
            merged = parse_strings(self.sections.get("strings", []))
            for name in sorted(k for k in self.sections if k.startswith("strings.")):
                merged.update(parse_strings(self.sections[name]))
            self._strings = merged
        return self._strings

    @property
    def provider(self) -> str:
        return expand_tokens(directive(self.version, "Provider") or "", self.strings)

    @property
    def class_name(self) -> str:
        return expand_tokens(directive(self.version, "Class") or "", self.strings)

    @property
    def driver_ver(self) -> Tuple[Tuple[int, int, int], Tuple[int, ...]]:
        return parse_driver_ver(directive(self.version, "DriverVer"))

    def manufacturer_entries(self) -> List[Tuple[str, str]]:
        """[(models section name, decoration)] declared by [Manufacturer]."""
        out: List[Tuple[str, str]] = []
        for line in self.sections.get("manufacturer", []):
            _, values = split_entry(line)
            if not values or not values[0]:
                continue
            base = values[0]
            decorations = [v for v in values[1:] if v]
            if not decorations:
                out.append((base.lower(), ""))
            for deco in decorations:
                out.append((("%s.%s" % (base, deco)).lower(), deco.lower()))
        return out

    def models_lines(self, section: str) -> Iterable[Tuple[str, List[str]]]:
        """[(install section, [device ids])] for one models section.

        Positions matter and empty fields count. A line written as
        "%Desc% = Inst,, HID_DEVICE" has no hardware id, so HID_DEVICE sits at
        position 1 and ranks as a compatible id. Dropping the empty field
        instead would shift every position and understate the rank.
        """
        for line in self.sections.get(section, []):
            _, values = split_entry(line)
            if not values or not values[0]:
                continue
            ids = [expand_tokens(v, self.strings).lower() for v in values[1:]]
            while ids and not ids[-1]:
                ids.pop()
            if any(ids):
                yield values[0], ids

    def feature_score(self, install_section: str, deco: str) -> int:
        """Effective FeatureScore for an install section (default 0xFF)."""
        candidates = []
        base = install_section.lower()
        if deco:
            candidates.append("%s.%s" % (base, deco))
        candidates.append(base)
        candidates.extend(sorted(k for k in self.sections if k.startswith(base + ".")))
        for key in candidates:
            lines = self.sections.get(key)
            if not lines:
                continue
            score = parse_feature_score(directive(lines, "FeatureScore"))
            if score is not None:
                return score
        return 0xFF
