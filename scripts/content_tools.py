from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit


DATE_MINUTE_RE = re.compile(r"^(date:\s*)(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})$")
DATE_SECOND_RE = re.compile(r"^(date:\s*)(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})$")
FRONT_MATTER_DATE_RE = re.compile(
    r"^date:\s*(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})$"
)
ORDERED_MARKER_RE = re.compile(r"^\s*\d+[.)、](?=\S)")
MALFORMED_ORDERED_TITLE_RE = re.compile(r"^(\s*)(\d+)[.)、](\S.*)$")
STANDALONE_LABEL_RE = re.compile(
    r"^\s*(?![#>*`-])(?!.*[。！？!?；;])[^\s].{0,38}[：:]\s*$"
)
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+\S")
LIST_ITEM_RE = re.compile(r"^\s{0,3}(?:[-*+]\s+|\d+[.)、]\s+)\S")
MARKDOWN_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
COVER_IMAGE_RE = re.compile(r"^\s*image:\s*(.+?)\s*$")
MATH_BLOCK_STARTS = {"$$": "$$", r"\[": r"\]"}
UNSAFE_STANDALONE_MATH_SYMBOLS = {"<", ">", "=", "-"}
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
ESCAPED_TILDE_FENCE_RE = re.compile(r"^([ \t]{0,3})((?:\\~){3,})(.*)$")
LITERAL_HASH_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+#+\s*$")
ARTICLE_SLUG_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")


def normalize_date_text(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text

    closing_index = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            closing_index = index
            break
    if closing_index is None:
        return text

    for index in range(1, closing_index):
        line = lines[index]
        stripped = line.rstrip("\r\n")
        newline = line[len(stripped) :]
        if DATE_SECOND_RE.match(stripped):
            break
        match = DATE_MINUTE_RE.match(stripped)
        if match:
            lines[index] = f"{match.group(1)}{match.group(2)}:00{newline}"
            return "".join(lines)
    return text


def parse_front_matter(text: str) -> dict[str, object]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}

    parsed: dict[str, object] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line or line[0].isspace():
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if value == "true":
            parsed[key] = True
        elif value == "false":
            parsed[key] = False
        elif value == "null":
            parsed[key] = None
        elif value[:1] in {"'", '"'} and value[-1:] == value[:1] and len(value) >= 2:
            parsed[key] = value[1:-1]
        else:
            parsed[key] = value
    return parsed


def math_enabled(path: Path, metadata: dict) -> bool:
    if "math" in metadata:
        return metadata["math"] is True
    section_index = path.with_name("_index.md")
    if section_index != path and section_index.is_file():
        return parse_front_matter(section_index.read_text(encoding="utf-8")).get("math") is True
    return False


def _front_matter_lines(text: str) -> list[str] | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return lines[1:index]
    return None


def _validate_date(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if not FRONT_MATTER_DATE_RE.match(f"date: {value}"):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return True


def _validate_article_slug(value: object) -> bool:
    """Allow an empty optional slug, otherwise require a stable URL segment."""
    return value in {None, ""} or (
        isinstance(value, str) and ARTICLE_SLUG_RE.fullmatch(value) is not None
    )


def validate_front_matter(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    front_matter = _front_matter_lines(text)
    if front_matter is None:
        return [f"{path}: front matter: missing"]

    parsed = parse_front_matter(text)
    errors: list[str] = []
    is_section_index = path.name == "_index.md"

    seen_keys: set[str] = set()
    for line in front_matter:
        if not line or line[0].isspace() or ":" not in line:
            continue
        key = line.split(":", 1)[0].strip()
        if not key:
            continue
        if key in seen_keys:
            errors.append(f"{path}: front matter: duplicate key: {key}")
        seen_keys.add(key)

    if "title" not in parsed or not isinstance(parsed["title"], str) or not parsed["title"]:
        errors.append(f"{path}: title: missing")

    if not is_section_index and "slug" in parsed and not _validate_article_slug(parsed["slug"]):
        errors.append(
            f"{path}: slug: invalid value {parsed['slug']!r}; use lower-case letters, "
            "digits, and single hyphens"
        )

    if "date" not in parsed:
        if not is_section_index:
            errors.append(f"{path}: date: missing")
    elif not _validate_date(parsed["date"]):
        errors.append(f"{path}: date: invalid")

    for field in ("draft", "math", "comments"):
        if field not in parsed:
            if not is_section_index:
                errors.append(f"{path}: {field}: missing")
            continue
        if not isinstance(parsed[field], bool):
            errors.append(f"{path}: {field}: expected boolean")

    return errors


def _asset_path(reference: str, path: Path, static_dir: Path) -> Path | None:
    reference = reference.strip().strip("\"'")
    if not reference or reference.startswith(("#", "//", "data:")):
        return None
    parsed = urlsplit(reference)
    if parsed.scheme or parsed.netloc:
        return None

    reference_path = unquote(parsed.path)
    if reference_path.startswith("/images/"):
        return static_dir / reference_path.lstrip("/")
    if reference_path.startswith("images/"):
        return path.parent / reference_path
    return None


def validate_asset_references(path: Path, content_dir: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    static_dir = content_dir.parent / "static"
    references = list(MARKDOWN_IMAGE_RE.findall(text))
    front_matter = _front_matter_lines(text) or []
    references.extend(
        match.group(1).strip().strip("\"'")
        for line in front_matter
        if (match := COVER_IMAGE_RE.match(line))
    )

    errors: list[str] = []
    for reference in references:
        asset_path = _asset_path(reference, path, static_dir)
        if asset_path is not None and not asset_path.is_file():
            errors.append(f"asset missing: {reference}")
    return errors


def validate_markdown_structure(text: str) -> list[str]:
    lines = text.splitlines()
    closing_index = None
    if lines and lines[0].strip() == "---":
        for index, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                closing_index = index
                break
    if closing_index is None:
        return []

    errors: list[str] = []
    fence_marker: str | None = None
    body = [
        (index + 1, lines[index])
        for index in range(closing_index + 1, len(lines))
    ]
    for position, (line_number, line) in enumerate(body):
        stripped = line.strip()
        if not stripped:
            continue

        fence_match = _fence_match(line)
        if fence_marker is not None:
            if _closes_fence(fence_match, fence_marker):
                fence_marker = None
            continue
        if fence_match:
            fence_marker = fence_match.group(1)
            continue

        if ORDERED_MARKER_RE.match(stripped):
            errors.append(
                f"line {line_number}: ordered list marker must be followed by a space"
            )

        next_line = body[position + 1][1].strip() if position + 1 < len(body) else ""
        if _is_table_row(stripped) or _is_table_row(next_line):
            continue
        if next_line and STANDALONE_LABEL_RE.match(stripped):
            errors.append(
                f"line {line_number}: standalone label should be a Markdown heading "
                "or be followed by a blank line"
            )

        if next_line and _looks_like_paragraph_boundary(stripped, next_line):
            errors.append(
                f"line {line_number}: likely paragraph boundary needs a blank line"
            )

    return errors


def validate_math_structure(text: str) -> list[str]:
    """Reject Markdown-hostile standalone comparison symbols in math blocks."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []

    closing_index = next(
        (
            index
            for index, line in enumerate(lines[1:], start=1)
            if line.strip() == "---"
        ),
        None,
    )
    if closing_index is None:
        return []

    errors: list[str] = []
    closing_delimiter: str | None = None
    fence_marker: str | None = None
    for line_number, line in enumerate(
        lines[closing_index + 1 :], start=closing_index + 2
    ):
        stripped = line.strip()
        fence_match = _fence_match(line)
        if fence_marker is not None:
            if (
                fence_match
                and fence_match.group(1)[0] == fence_marker[0]
                and len(fence_match.group(1)) >= len(fence_marker)
            ):
                fence_marker = None
            continue
        if fence_match:
            fence_marker = fence_match.group(1)
            continue

        if closing_delimiter is not None:
            if stripped == closing_delimiter:
                closing_delimiter = None
            elif stripped in UNSAFE_STANDALONE_MATH_SYMBOLS:
                errors.append(
                    f"line {line_number}: standalone {stripped} inside a math block "
                    f"must use \\mathord{{{stripped}}} so Goldmark does not "
                    "treat it as HTML or a block quote"
                )
            continue

        if stripped in MATH_BLOCK_STARTS:
            closing_delimiter = MATH_BLOCK_STARTS[stripped]
            continue
    if closing_delimiter is not None:
        errors.append(f"unclosed math block: expected {closing_delimiter}")

    return errors


def validate_heading_structure(text: str) -> list[str]:
    """Reject headings whose only content is another Markdown heading marker."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []

    closing_index = next(
        (
            index
            for index, line in enumerate(lines[1:], start=1)
            if line.strip() == "---"
        ),
        None,
    )
    if closing_index is None:
        return []

    errors: list[str] = []
    fence_marker: str | None = None
    for line_number, line in enumerate(
        lines[closing_index + 1 :], start=closing_index + 2
    ):
        fence_match = _fence_match(line)
        if fence_marker is not None:
            if (
                fence_match
                and fence_match.group(1)[0] == fence_marker[0]
                and len(fence_match.group(1)) >= len(fence_marker)
            ):
                fence_marker = None
            continue
        if fence_match:
            fence_marker = fence_match.group(1)
            continue
        if LITERAL_HASH_HEADING_RE.match(line):
            errors.append(
                f"line {line_number}: heading content is only '#'; escape it as \\# "
                "or wrap it in code formatting to avoid an empty heading"
            )

    return errors


def _is_heading(line: str) -> bool:
    return bool(HEADING_RE.match(line))


def _is_list_item(line: str) -> bool:
    return bool(LIST_ITEM_RE.match(line))


def _closes_fence(match: re.Match[str] | None, marker: str) -> bool:
    return bool(
        match
        and match.group(1)[0] == marker[0]
        and len(match.group(1)) >= len(marker)
    )


def _canonicalize_escaped_fence_marker(line: str) -> str:
    """Undo CMS escaping applied to a tilde fence at the start of a line.

    Sveltia can serialize a Markdown fence as ``\\~\\~\\~``. That is a
    literal escaped tilde sequence to Goldmark, not a code-block delimiter.
    Only line-start fence-shaped sequences are changed; ordinary inline
    escaped tildes and content inside an already-open fence remain untouched.
    """
    match = ESCAPED_TILDE_FENCE_RE.match(line)
    if not match:
        return line
    marker = match.group(2).replace("\\~", "~")
    return f"{match.group(1)}{marker}{match.group(3)}"


def _fence_match(line: str) -> re.Match[str] | None:
    return FENCE_RE.match(_canonicalize_escaped_fence_marker(line))


def _normalize_escaped_fence_markers(body: str) -> str:
    """Canonicalize escaped fences and close gaps inside Markdown tables."""
    newline = "\r\n" if "\r\n" in body else "\n"
    had_trailing_newline = body.endswith(("\n", "\r"))
    lines = body.replace("\r\n", "\n").split("\n")
    if had_trailing_newline and lines and lines[-1] == "":
        lines.pop()
    lines = _collapse_table_blank_lines(lines)

    normalized: list[str] = []
    fence_marker: str | None = None
    for line in lines:
        candidate = _canonicalize_escaped_fence_marker(line)
        fence_match = FENCE_RE.match(candidate)
        if fence_marker is None:
            normalized.append(candidate)
            if fence_match:
                fence_marker = fence_match.group(1)
            continue

        normalized.append(candidate if fence_match else line)
        if _closes_fence(fence_match, fence_marker):
            fence_marker = None

    result = newline.join(normalized)
    return result + (newline if had_trailing_newline else "")


def _is_table_row(line: str) -> bool:
    stripped = line.strip()
    return "|" in stripped and (
        stripped.startswith("|") or stripped.endswith("|")
    )


def _collapse_table_blank_lines(lines: list[str]) -> list[str]:
    """Keep Markdown table rows contiguous after editor reformatting."""
    normalized: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index].strip():
            normalized.append(lines[index])
            index += 1
            continue

        end = index
        while end < len(lines) and not lines[end].strip():
            end += 1
        previous = normalized[-1] if normalized else ""
        following = lines[end] if end < len(lines) else ""
        if _is_table_row(previous) and _is_table_row(following):
            index = end
            continue
        normalized.extend(lines[index:end])
        index = end
    return normalized


def _normalize_markdown_body(body: str) -> str:
    newline = "\r\n" if "\r\n" in body else "\n"
    had_trailing_newline = body.endswith(("\n", "\r"))
    lines = body.replace("\r\n", "\n").split("\n")
    if had_trailing_newline and lines and lines[-1] == "":
        lines.pop()
    lines = _collapse_table_blank_lines(lines)

    transformed: list[tuple[str, bool]] = []
    fence_marker: str | None = None
    for line_index, line in enumerate(lines):
        canonical_line = _canonicalize_escaped_fence_marker(line)
        stripped = line.strip()
        fence_match = FENCE_RE.match(canonical_line)
        if fence_marker is not None:
            transformed.append((canonical_line if fence_match else line, True))
            if _closes_fence(fence_match, fence_marker):
                fence_marker = None
            continue
        if fence_match:
            transformed.append((canonical_line, True))
            fence_marker = fence_match.group(1)
            continue

        title_match = MALFORMED_ORDERED_TITLE_RE.match(line)
        if title_match and len(title_match.group(3).strip()) <= 80:
            line = (
                f"{title_match.group(1)}## {title_match.group(2)}. "
                f"{title_match.group(3).strip()}"
            )
        elif (
            STANDALONE_LABEL_RE.match(line)
            and line_index + 1 < len(lines)
            and lines[line_index + 1].strip()
        ):
            label = stripped[:-1].rstrip()
            line = f"### {label}"
        transformed.append((line, _is_table_row(stripped)))

    normalized: list[str] = []
    for index, (line, protected) in enumerate(transformed):
        stripped = line.strip()
        if not stripped:
            normalized.append(line)
            continue

        previous, previous_protected = transformed[index - 1] if index else ("", False)
        previous_stripped = previous.strip()
        needs_blank = (
            not protected
            and not previous_protected
            and bool(normalized and normalized[-1].strip())
            and (
                _is_heading(line)
                or _is_heading(previous)
                or (_is_list_item(previous) and not _is_list_item(line))
                or _looks_like_paragraph_boundary(previous_stripped, stripped)
            )
        )
        if needs_blank:
            normalized.append("")
        normalized.append(line)

    result = newline.join(normalized)
    return result + (newline if had_trailing_newline else "")


def normalize_markdown_structure(text: str) -> str:
    """Conservatively format common Markdown structure in non-math entries."""
    front_matter = parse_front_matter(text)
    if not front_matter:
        return text

    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    closing_index = next(
        (
            index
            for index, line in enumerate(lines[1:], start=1)
            if line.strip() == "---"
        ),
        None,
    )
    if closing_index is None:
        return text

    prefix = "".join(lines[: closing_index + 1])
    body = "".join(lines[closing_index + 1 :])
    if front_matter.get("math") is True:
        return prefix + _normalize_escaped_fence_markers(body)
    return prefix + _normalize_markdown_body(body)


def _looks_like_paragraph_boundary(current: str, following: str) -> bool:
    if _is_table_row(current) or _is_table_row(following):
        return False
    if len(current) > 48 or len(following) < 30:
        return False
    if current.startswith(("#", ">", "-", "*", "```", "~~~", "$$", "![")):
        return False
    if ORDERED_MARKER_RE.match(current):
        return True
    if current.endswith(("。", "！", "？", "!", "?", "；", ";", "：", ":")):
        return False
    return True


def iter_markdown_files(content_dir: Path):
    yield from sorted(path for path in content_dir.rglob("*.md") if path.is_file())


def normalize_files(content_dir: Path) -> int:
    changed = 0
    for path in iter_markdown_files(content_dir):
        original = path.read_text(encoding="utf-8")
        updated = normalize_date_text(original)
        if not math_enabled(path, parse_front_matter(original)):
            updated = normalize_markdown_structure(updated)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            changed += 1
    return changed


def validate_files(content_dir: Path) -> list[str]:
    errors: list[str] = []
    for path in iter_markdown_files(content_dir):
        source = path.read_text(encoding="utf-8")
        errors.extend(validate_front_matter(path))
        if not math_enabled(path, parse_front_matter(source)):
            errors.extend(
                f"{path}: markdown: {error}"
                for error in validate_markdown_structure(source)
            )
        errors.extend(
            f"{path}: markdown: {error}"
            for error in validate_math_structure(source)
        )
        errors.extend(
            f"{path}: markdown: {error}"
            for error in validate_heading_structure(source)
        )
        errors.extend(
            f"{path}: {error}"
            for error in validate_asset_references(path, content_dir)
        )
    errors.extend(validate_article_slug_conflicts(content_dir))
    return errors


def validate_article_slug_conflicts(content_dir: Path) -> list[str]:
    """Preflight explicit and filename-fallback segments; Hugo remains authoritative."""
    seen: dict[tuple[str, str], Path] = {}
    errors: list[str] = []
    for path in iter_markdown_files(content_dir):
        if path.name == "_index.md":
            continue
        front_matter = parse_front_matter(path.read_text(encoding="utf-8"))
        value = front_matter.get("slug")
        if not isinstance(value, str) or not value:
            value = path.stem.lower()
        section = path.parent.relative_to(content_dir).as_posix()
        key = (section, value)
        previous = seen.get(key)
        if previous is not None:
            errors.append(
                f"{path}: slug: duplicate route segment {value!r} in {section}; "
                f"already used by {previous}"
            )
        else:
            seen[key] = path
    return errors


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="content_tools.py")
    subparsers = parser.add_subparsers(dest="command", required=True)

    normalize_parser = subparsers.add_parser("normalize")
    normalize_parser.add_argument("content_dir", type=Path)

    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("content_dir", type=Path)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "normalize":
        normalize_files(args.content_dir)
        return 0

    errors = validate_files(args.content_dir)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
