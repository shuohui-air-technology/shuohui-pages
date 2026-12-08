import tempfile
import unittest
from pathlib import Path

from scripts.content_tools import (
    iter_markdown_files,
    normalize_files,
    normalize_markdown_structure,
    normalize_date_text,
    parse_front_matter,
    validate_markdown_structure,
    validate_front_matter,
    validate_heading_structure,
    validate_math_structure,
    validate_files,
)


class ContentToolsTests(unittest.TestCase):
    def test_formula_validation_uses_article_setting_in_any_section(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            body = "\n1.Agent\n这是一段足够长的文字，用于触发普通 Markdown 段落边界检查，应该采用单独的一段。\n"
            common = "---\ntitle: Fixture\ndate: 2026-01-01T00:00:00\ndraft: false\ncomments: false\n"
            formula = root / "new-notes" / "formula.md"
            prose = root / "math" / "prose.md"
            for path, value in [(formula, "true"), (prose, "false")]:
                path.parent.mkdir()
                path.write_text(common + f"math: {value}\n---\n" + body, encoding="utf-8")
            errors = validate_files(root)
            self.assertTrue(any(str(prose) in error for error in errors), errors)
            self.assertFalse(any(str(formula) in error for error in errors), errors)
            original_formula = formula.read_bytes()
            self.assertEqual(normalize_files(root), 1)
            self.assertEqual(formula.read_bytes(), original_formula)
            self.assertIn("## 1. Agent", prose.read_text())

    def test_validate_files_rejects_explicit_slug_over_filename_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            content = Path(directory) / 'content'
            content.mkdir()
            common = 'date: 2026-01-01T00:00:00\ndraft: false\nmath: false\ncomments: false\n'
            (content / 'one.md').write_text('---\ntitle: one\nslug: fallback\n' + common + '---\nbody\n')
            (content / 'fallback.md').write_text('---\ntitle: other\n' + common + '---\nbody\n')
            self.assertTrue(any('slug' in error and 'duplicate' in error for error in validate_files(content)))

    def test_normalize_markdown_structure_formats_common_article_boundaries(self):
        source = (
            "---\ntitle: Example\ndate: 2026-08-14T10:00:00\nmath: false\n---\n\n"
            "1.Agent\n"
            "这是一个用于说明段落分隔问题的较长文本，后面本应是一个新的段落。\n"
            "优点：\n"
            "这是优点内容。\n"
        )

        normalized = normalize_markdown_structure(source)

        self.assertIn("## 1. Agent\n\n", normalized)
        self.assertIn("\n\n这是一个用于说明段落分隔问题的较长文本", normalized)
        self.assertIn("### 优点\n\n", normalized)
        self.assertEqual(normalized, normalize_markdown_structure(normalized))

    def test_normalize_markdown_structure_leaves_math_content_unchanged(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\nmath: true\n---\n\n"
            "这是公式前的文字\n"
            "$$x^2 + y^2 = z^2$$\n"
            "这是公式后的文字\n"
        )

        self.assertEqual(source, normalize_markdown_structure(source))

    def test_normalize_markdown_structure_keeps_sentence_introducing_a_list_as_text(self):
        source = (
            "---\ntitle: Home\ndate: 2026-08-14T10:00:00\nmath: false\n---\n\n"
            "这是一个用于记录我个人感悟与思考的空间。内容主要包括：\n\n"
            "- 日常随笔\n"
        )

        self.assertEqual(source, normalize_markdown_structure(source))

    def test_normalize_markdown_structure_preserves_fences_and_tables(self):
        source = (
            "---\ntitle: Blocks\ndate: 2026-08-14T10:00:00\nmath: false\n---\n\n"
            "代码示例：\n\n"
            "~~~text\n"
            "提示 A：\n"
            "请总结下面这段材料，不要补充材料之外的信息。\n"
            "~~~\n\n"
            "| 内容 | 作用 |\n"
            "|---|---|\n"
            "| 任务 | 指定目标 |\n"
        )

        self.assertEqual(source, normalize_markdown_structure(source))

    def test_normalize_markdown_structure_closes_gaps_inside_tables(self):
        source = (
            "---\ntitle: Table\ndate: 2026-08-14T10:00:00\nmath: false\n---\n\n"
            "| 内容 | 作用 |\n"
            "| --- | --- |\n\n"
            "| 任务 | 指定目标 |\n\n"
            "| 示例 | 展示格式 |\n"
        )

        normalized = normalize_markdown_structure(source)

        self.assertIn(
            "| --- | --- |\n| 任务 | 指定目标 |\n| 示例 | 展示格式 |\n",
            normalized,
        )
        self.assertEqual(normalized, normalize_markdown_structure(normalized))

    def test_normalize_markdown_structure_restores_escaped_tilde_fences(self):
        source = (
            "---\ntitle: Blocks\ndate: 2026-08-14T10:00:00\nmath: false\n---\n\n"
            "\\~\\~\\~text\n"
            "1.raw-value\n"
            "\\~\\~\\~\n"
        )

        normalized = normalize_markdown_structure(source)

        self.assertIn("~~~text\n1.raw-value\n~~~\n", normalized)
        self.assertNotIn("\\~\\~\\~", normalized)
        self.assertEqual(normalized, normalize_markdown_structure(normalized))

    def test_normalize_markdown_structure_restores_escaped_fences_in_math_entries(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\nmath: true\n---\n\n"
            "\\~\\~\\~text\n"
            "$$x^2 + y^2 = z^2$$\n"
            "\\~\\~\\~\n"
        )

        normalized = normalize_markdown_structure(source)

        self.assertIn("~~~text\n$$x^2 + y^2 = z^2$$\n~~~\n", normalized)
        self.assertEqual(normalized, normalize_markdown_structure(normalized))

    def test_validate_markdown_structure_ignores_fences_and_tables(self):
        source = (
            "---\ntitle: Blocks\ndate: 2026-08-14T10:00:00\n---\n\n"
            "~~~text\n"
            "提示 A：\n"
            "请总结下面这段材料，不要补充材料之外的信息。\n"
            "~~~\n\n"
            "| 内容 | 作用 |\n"
            "|---|---|\n"
            "| 任务 | 指定目标 |\n"
        )

        self.assertEqual(validate_markdown_structure(source), [])

    def test_validate_markdown_structure_recognizes_escaped_fences(self):
        source = (
            "---\ntitle: Blocks\ndate: 2026-08-14T10:00:00\n---\n\n"
            "\\~\\~\\~text\n"
            "优点：\n"
            "这是代码块中的原文，不应被当成文章结构。\n"
            "\\~\\~\\~\n"
        )

        self.assertEqual(validate_markdown_structure(source), [])

    def test_normalize_date_text_adds_missing_seconds(self):
        source = "---\ndate: 2026-06-15T20:37\n---\n"
        self.assertIn("date: 2026-06-15T20:37:00", normalize_date_text(source))

    def test_normalize_date_text_preserves_existing_seconds(self):
        source = "---\ndate: 2026-06-15T20:37:00\n---\n"
        self.assertEqual(source, normalize_date_text(source))

    def test_parse_front_matter_reads_scalar_types(self):
        parsed = parse_front_matter(
            "---\ntitle: Example\ndraft: false\nmath: true\ncover: null\n---\n"
        )
        self.assertEqual(parsed["title"], "Example")
        self.assertIs(parsed["draft"], False)
        self.assertIs(parsed["math"], True)
        self.assertIsNone(parsed["cover"])

    def test_validate_front_matter_allows_intentional_draft(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.md"
            path.write_text(
                "---\ntitle: Draft\ndate: 2026-06-09T10:24:00\n"
                "draft: true\nmath: false\ncomments: true\n---\ntext\n",
                encoding="utf-8",
            )
            self.assertEqual(validate_front_matter(path), [])

    def test_validate_front_matter_rejects_invalid_date_and_boolean(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.md"
            path.write_text(
                "---\ntitle: Invalid\ndate: 2026-06-09T10:24\n"
                "draft: maybe\n---\ntext\n",
                encoding="utf-8",
            )
            errors = validate_front_matter(path)
            self.assertTrue(any("date" in error for error in errors))
            self.assertTrue(any("draft" in error for error in errors))

    def test_validate_front_matter_requires_explicit_article_rendering_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "article.md"
            path.write_text(
                "---\ntitle: Article\ndate: 2026-06-09T10:24:00\n---\ntext\n",
                encoding="utf-8",
            )

            errors = validate_front_matter(path)

            self.assertTrue(any(error.endswith("draft: missing") for error in errors))
            self.assertTrue(any(error.endswith("math: missing") for error in errors))
            self.assertTrue(any(error.endswith("comments: missing") for error in errors))

    def test_validate_front_matter_rejects_duplicate_top_level_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.md"
            path.write_text(
                "---\ntitle: Duplicate\ndate: 2026-06-09T10:24:00\n"
                "draft: false\ndraft: true\nmath: false\ncomments: true\n---\n",
                encoding="utf-8",
            )

            errors = validate_front_matter(path)

            self.assertTrue(any("duplicate key" in error and "draft" in error for error in errors))

    def test_validate_files_rejects_missing_local_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content_dir = root / "content"
            static_images = root / "static" / "images"
            content_dir.mkdir()
            static_images.mkdir(parents=True)
            article = content_dir / "article.md"
            article.write_text(
                "---\ntitle: Article\ndate: 2026-06-09T10:24:00\n"
                "draft: false\nmath: false\ncomments: true\n"
                "cover:\n  image: /images/missing-cover.png\n---\n"
                "![Missing body image](/images/missing-body.png)\n",
                encoding="utf-8",
            )

            errors = validate_files(content_dir)

            self.assertTrue(any("missing-cover.png" in error for error in errors))
            self.assertTrue(any("missing-body.png" in error for error in errors))

    def test_validate_front_matter_reports_null_date_as_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "null-date.md"
            path.write_text(
                "---\ntitle: Null Date\ndate: null\n---\ntext\n",
                encoding="utf-8",
            )
            errors = validate_front_matter(path)
            self.assertTrue(any("date: invalid" in error for error in errors))
            self.assertFalse(any("date: missing" in error for error in errors))

    def test_validate_markdown_structure_flags_unformatted_boundaries(self):
        source = (
            "---\ntitle: Example\ndate: 2026-08-14T10:00:00\n---\n\n"
            "1.Agent\n"
            "这是一个用于说明段落分隔问题的较长文本，后面本应是一个新的段落。\n"
            "优点：\n"
            "这是优点内容。\n"
        )

        errors = validate_markdown_structure(source)

        self.assertTrue(any("ordered list marker" in error for error in errors))
        self.assertTrue(any("standalone label" in error for error in errors))
        self.assertTrue(any("paragraph boundary" in error for error in errors))

    def test_validate_math_structure_rejects_markdown_hostile_comparison_symbols(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\n"
            "draft: false\nmath: true\ncomments: true\n---\n\n"
            "效果：\n\n$$\n<\n$$\n\n$$\n>\n$$\n\n$$\n=\n$$\n\n$$\n-\n$$\n"
        )

        errors = validate_math_structure(source)

        self.assertTrue(any("standalone < inside a math block" in error for error in errors))
        self.assertTrue(any("standalone > inside a math block" in error for error in errors))
        self.assertTrue(any("standalone = inside a math block" in error for error in errors))
        self.assertTrue(any("standalone - inside a math block" in error for error in errors))

    def test_validate_math_structure_ignores_fenced_examples_and_safe_symbols(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\n"
            "draft: false\nmath: true\ncomments: true\n---\n\n"
            "```plain\n<\n>\n```\n\n"
            "$$\n\\mathord{<}\n\\mathord{>}\n\\mathord{=}\n\\mathord{-}\n$$\n"
            "\n$$ < $$\n$$ > $$\n$$ = $$\n$$ - $$\n"
        )

        self.assertEqual(validate_math_structure(source), [])

    def test_validate_math_structure_handles_fence_type_and_length(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\n"
            "draft: false\nmath: true\ncomments: true\n---\n\n"
            "````plain\n$$\n>\n$$\n```\n````\n\n"
            "~~~plain\n$$\n=\n$$\n```\n~~~\n"
        )

        self.assertEqual(validate_math_structure(source), [])

    def test_validate_math_structure_rejects_unclosed_block(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\n"
            "draft: false\nmath: true\ncomments: true\n---\n\n$$\n"
            "x^2\n"
        )

        errors = validate_math_structure(source)

        self.assertTrue(any("unclosed math block" in error for error in errors))

    def test_validate_heading_structure_rejects_literal_hash_heading(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\n"
            "draft: false\nmath: true\ncomments: true\n---\n\n### #\n"
        )

        errors = validate_heading_structure(source)

        self.assertTrue(any("empty heading" in error for error in errors))

    def test_validate_heading_structure_ignores_fenced_hash_examples(self):
        source = (
            "---\ntitle: Formula\ndate: 2026-08-14T10:00:00\n"
            "draft: false\nmath: true\ncomments: true\n---\n\n"
            "```plain\n### #\n```\n"
        )

        self.assertEqual(validate_heading_structure(source), [])

    def test_validate_front_matter_allows_section_index_without_date(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "_index.md"
            path.write_text(
                "---\ntitle: Section Index\n---\ntext\n",
                encoding="utf-8",
            )
            self.assertEqual(validate_front_matter(path), [])

    def test_iter_markdown_files_includes_section_index_files(self):
        with tempfile.TemporaryDirectory() as directory:
            content_dir = Path(directory)
            (content_dir / "section").mkdir()
            (content_dir / "section" / "_index.md").write_text(
                "---\ntitle: Section\ndate: 2026-06-09T10:24\n---\n",
                encoding="utf-8",
            )
            (content_dir / "section" / "post.md").write_text(
                "---\ntitle: Post\ndate: 2026-06-09T10:24:00\n---\n",
                encoding="utf-8",
            )
            files = [path.name for path in iter_markdown_files(content_dir)]
            self.assertEqual(files, ["_index.md", "post.md"])

    def test_normalize_and_validate_include_section_index_files(self):
        with tempfile.TemporaryDirectory() as directory:
            content_dir = Path(directory)
            (content_dir / "section").mkdir()
            index_path = content_dir / "section" / "_index.md"
            index_path.write_text(
                "---\ntitle: Section\ndate: 2026-06-09T10:24\n---\n",
                encoding="utf-8",
            )
            self.assertEqual(normalize_files(content_dir), 1)
            self.assertIn("10:24:00", index_path.read_text(encoding="utf-8"))
            self.assertEqual(validate_files(content_dir), [])

    def test_parse_front_matter_preserves_intentional_draft(self):
        parsed = parse_front_matter(
            "---\ntitle: Draft\ndraft: true\nmath: false\n---\n"
        )
        self.assertIs(parsed["draft"], True)

    def test_validate_front_matter_accepts_optional_article_slug(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "article.md"
            path.write_text(
                "---\ntitle: Article\ndate: 2026-06-09T10:24:00\n"
                "draft: false\nmath: false\ncomments: true\n"
                "slug: prompt-engineering\n---\ntext\n",
                encoding="utf-8",
            )

            self.assertEqual(validate_front_matter(path), [])

    def test_validate_front_matter_rejects_unsafe_article_slug(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "article.md"
            path.write_text(
                "---\ntitle: Article\ndate: 2026-06-09T10:24:00\n"
                "draft: false\nmath: false\ncomments: true\n"
                "slug: Prompt Engineering\n---\ntext\n",
                encoding="utf-8",
            )

            errors = validate_front_matter(path)

            self.assertTrue(any("slug: invalid value" in error for error in errors))

    def test_validate_files_rejects_duplicate_article_slugs_in_one_section(self):
        with tempfile.TemporaryDirectory() as directory:
            content_dir = Path(directory)
            section_dir = content_dir / "acgn"
            section_dir.mkdir()
            for name in ("first.md", "second.md"):
                (section_dir / name).write_text(
                    "---\ntitle: Article\ndate: 2026-06-09T10:24:00\n"
                    "draft: false\nmath: false\ncomments: true\n"
                    "slug: same-route\n---\ntext\n",
                    encoding="utf-8",
                )

            errors = validate_files(content_dir)

            self.assertTrue(any("duplicate route segment" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
