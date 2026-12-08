from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlsplit


SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ARTICLE_COLLECTIONS_MARKER = "## ARTICLE_COLLECTIONS ##"


def load_sections(path: Path) -> list[dict[str, object]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"{path}: missing registry file") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc.msg}") from exc

    if not isinstance(payload, dict):
        raise ValueError(f"{path}: expected top-level object")

    sections = payload.get("sections")
    if not isinstance(sections, list):
        raise ValueError(f"{path}: sections: expected list")

    normalized: list[dict[str, object]] = []
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            raise ValueError(f"{path}: sections[{index}]: expected object")
        normalized.append(dict(section))
    return normalized


def validate_sections(
    sections: list[dict[str, object]],
    content_root: Path | None = None,
    *,
    allow_missing_registered_dirs: bool = False,
) -> None:
    seen_slugs: set[str] = set()
    seen_names: set[str] = set()

    for index, section in enumerate(sections):
        location = _section_location(section, index)

        name = section.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(
                f"{location}: name: required non-empty string for {_describe_slug(section)}"
            )
        if name in seen_names:
            raise ValueError(f"{location}: name: duplicate value {name!r}")
        seen_names.add(name)

        slug = section.get("slug")
        if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
            raise ValueError(f"{location}: slug: invalid value {slug!r}")
        if slug == "admin":
            raise ValueError(f"{location}: slug: reserved value 'admin'")
        if slug in seen_slugs:
            raise ValueError(f"{location}: slug: duplicate value {slug!r}")
        seen_slugs.add(slug)

        weight = section.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, int) or weight < 0:
            raise ValueError(f"{location}: weight: expected non-negative integer for {slug}")

        math = section.get("math")
        if not isinstance(math, bool):
            raise ValueError(f"{location}: math: expected boolean for {slug}")

    if content_root is None:
        return
    expected_dirs = seen_slugs
    actual_dirs = {
        path.name for path in content_root.iterdir() if path.is_dir()
    }

    unregistered_dirs = sorted(actual_dirs - expected_dirs)
    if unregistered_dirs:
        unregistered_slug = unregistered_dirs[0]
        raise ValueError(
            f"content/{unregistered_slug}: existing section directory is not registered"
        )

    missing_dirs = sorted(expected_dirs - actual_dirs)
    if missing_dirs and not allow_missing_registered_dirs:
        missing_slug = missing_dirs[0]
        raise ValueError(
            f"content/{missing_slug}: missing section directory for registered slug"
        )


def render_section_index(section: dict[str, object]) -> str:
    title = _yaml_quote(_require_string(section, "name"))
    weight = _require_weight(section)
    math_default = _yaml_bool(_require_math(section))
    return (
        "---\n"
        f"title: {title}\n"
        f"math: {math_default}\n"
        "menu:\n"
        "  main:\n"
        f"    name: {title}\n"
        f"    weight: {weight}\n"
        "---\n"
    )


def render_admin_config(sections: list[dict[str, object]], template: str, base_url: str) -> str:
    if ARTICLE_COLLECTIONS_MARKER not in template:
        raise ValueError("admin config template is missing the article-collection marker")

    collections = "\n".join(_render_article_collection(section, base_url) for section in sections)
    return template.replace(ARTICLE_COLLECTIONS_MARKER, collections).rstrip("\n") + "\n"


def sync_sections(repo_root: Path) -> None:
    registry_path = repo_root / "data" / "sections.json"
    sections = load_sections(registry_path)
    content_root = repo_root / "content"
    validate_sections(sections, content_root, allow_missing_registered_dirs=True)

    template_path = repo_root / "static" / "admin" / "config.template.yml"
    template = template_path.read_text(encoding="utf-8")
    rendered_config = render_admin_config(sections, template, _base_url(repo_root))

    for section in sections:
        slug = _require_string(section, "slug")
        section_root = content_root / slug
        section_root.mkdir(parents=True, exist_ok=True)
        (section_root / "_index.md").write_text(
            render_section_index(section),
            encoding="utf-8",
        )

    (repo_root / "static" / "admin" / "config.yml").write_text(
        rendered_config,
        encoding="utf-8",
    )


def check_generated_files(repo_root: Path) -> list[str]:
    registry_path = repo_root / "data" / "sections.json"
    sections = load_sections(registry_path)
    content_root = repo_root / "content"
    validate_sections(sections, content_root)

    errors: list[str] = []
    for section in sections:
        slug = _require_string(section, "slug")
        index_path = content_root / slug / "_index.md"
        expected_index = render_section_index(section)
        if index_path.read_text(encoding="utf-8") != expected_index:
            errors.append(f"content/{slug}/_index.md: generated content drift")

    template_path = repo_root / "static" / "admin" / "config.template.yml"
    config_path = repo_root / "static" / "admin" / "config.yml"
    expected_config = render_admin_config(
        sections,
        template_path.read_text(encoding="utf-8"),
        _base_url(repo_root),
    )
    if config_path.read_text(encoding="utf-8") != expected_config:
        errors.append("static/admin/config.yml: generated content drift")
    return errors


def _section_location(section: dict[str, object], index: int) -> str:
    slug = section.get("slug")
    if isinstance(slug, str) and slug:
        return f"section[{index}] ({slug})"
    return f"section[{index}]"


def _describe_slug(section: dict[str, object]) -> str:
    slug = section.get("slug")
    if isinstance(slug, str) and slug:
        return slug
    return "unknown slug"


def _require_string(section: dict[str, object], field: str) -> str:
    value = section.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{_section_location(section, -1)}: {field}: required non-empty string")
    return value


def _require_weight(section: dict[str, object]) -> int:
    value = section.get("weight")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            f"{_section_location(section, -1)}: weight: expected non-negative integer"
        )
    return value


def _yaml_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _base_url(root: Path) -> str:
    config = root / 'hugo.toml'
    base_url = tomllib.loads(config.read_text(encoding="utf-8")).get("baseURL")
    if not isinstance(base_url, str):
        raise ValueError(f"{config}: baseURL is required")
    url = urlsplit(base_url)
    if url.scheme not in {"https", "http"} or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError(f"{config}: baseURL must be an absolute HTTP(S) URL")
    return base_url


def _render_article_collection(section: dict[str, object], base_url: str) -> str:
    slug = _require_string(section, "slug")
    title = _yaml_quote(_require_string(section, "name"))
    math_default = _yaml_bool(_require_math(section))
    return (
        f'  - name: "{slug}"\n'
        f"    label: {title}\n"
        f'    folder: "content/{slug}"\n'
        "    create: true\n"
        '    format: "shuohui-markdown-lossless"\n'
        '    editor: {preview: false}\n'
        "    fields:\n"
        '      - {label: "文章标题", name: "title", widget: "string"}\n'
        '      - label: "公开链接名称（可选）"\n'
        '        name: "slug"\n'
        '        widget: "public-slug"\n'
        f'        base_url: {_yaml_quote(base_url)}\n'
        '        required: false\n'
        '        hint: "留空沿用文件名，不改文章文件；允许短横线和下划线，如 what_is_agent"\n'
        '        pattern:\n'
        '          - "^[a-z0-9]+(?:[-_][a-z0-9]+)*$"\n'
        '          - "留空或只使用小写英文、数字、短横线和下划线"\n'
        '      - {label: "发布日期", name: "date", widget: "datetime", format: "YYYY-MM-DDTHH:mm:ss", date_format: "YYYY-MM-DD", time_format: "HH:mm:ss"}\n'
        f'      - {{label: "是否开启公式(LaTeX)", name: "math", widget: "boolean", default: {math_default}}}\n'
        '      - label: "是否为草稿"\n'
        '        name: "draft"\n'
        '        widget: "boolean"\n'
        '        default: false\n'
        '        hint: "勾选后不会生成公开页面；发布草稿前请取消勾选，并选择保存并发布。"\n'
        '      - {label: "是否开启评论", name: "comments", widget: "boolean", default: true}\n'
        '      - label: "文章封面 (Cover)"\n'
        '        name: "cover"\n'
        '        widget: "object"\n'
        "        required: false\n"
        "        collapsed: true\n"
        "        fields:\n"
        '          - {label: "上传图片", name: "image", widget: "image", required: false}\n'
        '          - {label: "图片替代文字(Alt)", name: "alt", widget: "string", required: false}\n'
        '          - {label: "使用相对路径", name: "relative", widget: "boolean", default: true, required: false}\n'
        '      - {name: "_shuohui_source_snapshot", widget: "hidden", required: false}\n'
        '      - {label: "正文内容", name: "body", widget: "source-markdown"}\n'
    )


def _require_math(section: dict[str, object]) -> bool:
    value = section.get("math")
    if not isinstance(value, bool):
        raise ValueError(f"{_section_location(section, -1)}: math: expected boolean")
    return value


def _yaml_bool(value: bool) -> str:
    return "true" if value else "false"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sync_sections.py")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
        help="repository root (defaults to the current working directory)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="check generated section files without modifying the repository",
    )
    args = parser.parse_args(argv)
    if args.check:
        try:
            errors = check_generated_files(args.repo_root)
        except (OSError, ValueError) as error:
            print(f"Section consistency check failed: {error}", file=sys.stderr)
            return 1
        for error in errors:
            print(error, file=sys.stderr)
        return 1 if errors else 0

    try:
        sync_sections(args.repo_root)
    except (OSError, ValueError) as error:
        print(f"Section generation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
