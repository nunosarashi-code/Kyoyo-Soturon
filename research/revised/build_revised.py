"""改訂用のディレクトリでMarkdown・図表・Word・PDFを再生成する。"""

import csv
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Mm, Pt
import fitz

from draw_revised_figures import draw
import build_thesis as layout


ROOT = Path(__file__).resolve().parent
MANUSCRIPT = ROOT / "thesis_revised.md"
BIBLIOGRAPHY = ROOT / "bibliography_revised.md"
REFERENCES = "## 参考文献"
APPENDIX = "## 付録　資料の追跡方法"
PROJECT_REFERENCES = "### 研究資料"
CHAPTERS = re.compile(r"^(#{2,3}) ((?:第[1-5]章　|[1-5]\.\d　).+)$", re.MULTILINE)


def contents(main):
    lines = [(len(marker), title) for marker, title in CHAPTERS.findall(main)]
    return lines + [(2, REFERENCES[3:]), (2, APPENDIX[3:])]


def manuscript():
    original = MANUSCRIPT.read_text(encoding="utf-8")
    main, appendix = original.split(f"\n{APPENDIX}\n", 1)
    main = main.split(f"\n{REFERENCES}\n", 1)[0].rstrip()
    abstract, after_toc = main.split("\n## 目次\n", 1)
    chapters = "## 第1章　" + after_toc.split("\n## 第1章　", 1)[1]
    toc = contents(chapters)
    toc_markdown = "\n".join(f"{'    ' if level == 3 else ''}- {title}" for level, title in toc)
    bibliography = BIBLIOGRAPHY.read_text(encoding="utf-8")
    references, research = bibliography.split("\n## 研究資料\n", 1)
    references = re.sub(r"^#", "##", references, flags=re.MULTILINE).rstrip()
    appendix_text = appendix.split(f"\n{PROJECT_REFERENCES}", 1)[0].rstrip()
    text = (f"{abstract.rstrip()}\n\n## 目次\n\n{toc_markdown}\n\n{chapters}\n\n"
            f"{references}\n\n{APPENDIX}\n{appendix_text}\n\n{PROJECT_REFERENCES}\n{research}")
    if text != original:
        MANUSCRIPT.write_text(text, encoding="utf-8")
    return text, toc


def table_rows(text):
    blocks = layout.TABLE_EXPRESSION.findall(text)
    if [number for number, _ in blocks] != ["1", "2", "3"]:
        raise ValueError("表1〜3が番号順に一つずつ必要である。")
    tables = []
    for _, table in blocks:
        first, _, *data = table.splitlines()
        tables.append([[entry.strip() for entry in row.strip("|").split("|")] for row in [first, *data]])
    return tables


def write_tables(tables):
    for filename, widths, rows in zip(layout.TABLE_FILES, layout.COLUMN_WIDTHS, tables, strict=True):
        if any(len(row) != len(widths) for row in rows):
            raise ValueError(f"{filename} の列数が一致しない。")
        with (ROOT / "tables" / filename).open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream, lineterminator="\n").writerows(rows)


def format_word(source, target, toc, pages):
    document = Document(source)
    layout.style_document(document)
    compact = document.styles["Compact"]
    compact.font.size = Pt(10.5)
    compact.paragraph_format.line_spacing = Pt(15)
    compact.paragraph_format.space_after = Pt(4)
    paragraphs = document.paragraphs
    abstract = next(p for p in paragraphs if p.text == "要旨")
    layout.style_cover(document, paragraphs[0], abstract)
    levels = {title: level for level, title in toc}
    in_toc = False
    for paragraph in document.paragraphs:
        text = paragraph.text
        fmt = paragraph.paragraph_format
        if text == "目次":
            fmt.page_break_before = True
            in_toc = True
        elif in_toc and text in levels and not paragraph.style.name.startswith("Heading"):
            layout.format_toc(paragraph, pages.get(text))
            fmt.line_spacing = Pt(15)
            fmt.space_after = Pt(1)
            fmt.left_indent = Mm(5 if levels[text] == 3 else 0)
            for run in paragraph.runs:
                run.font.size = Pt(10.5)
                run.font.bold = levels[text] == 2
        elif paragraph.style.name == "Heading 2" and levels.get(text) == 2:
            fmt.page_break_before = True
            in_toc = False
        elif paragraph._p.xpath(".//w:drawing"):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt.line_spacing = 1.0
            fmt.space_before = Pt(6)
            fmt.keep_with_next = True
        elif re.match(r"^[図表][1-4]　", text):
            paragraph.style = document.styles.get_by_id("Caption", paragraph.style.type)
            fmt.keep_with_next = True
            for run in paragraph.runs:
                run.font.bold = True
        elif text.startswith(("注　", "出典　")):
            fmt.space_after = Pt(5)
            fmt.line_spacing = Pt(13)
            fmt.keep_with_next = text.startswith("注　")
            for run in paragraph.runs:
                run.font.size = Pt(9)
        elif paragraph.style.name in ("Normal", "Body Text", "First Paragraph") and text:
            fmt.first_line_indent = Pt(11)

    for index, shape in enumerate(document.inline_shapes, 1):
        max_height = 87 if index == 3 else 70
        factor = min(Mm(158) / shape.width, Mm(max_height) / shape.height)
        shape.width = round(shape.width * factor)
        shape.height = round(shape.height * factor)
    layout.style_tables(document)
    document.save(target)


def pdf_locations(pdf_path, toc):
    blank = re.compile(r"\s+")
    with fitz.open(pdf_path) as pdf:
        page_lines = [
            {blank.sub("", line) for line in page.get_text().splitlines()}
            for page in pdf
        ]
    locations = {}
    for _, title in toc:
        matches = [page for page, lines in enumerate(page_lines[3:], 4) if blank.sub("", title) in lines]
        if len(matches) != 1:
            raise ValueError(f"PDFで「{title}」の位置を一意に確認できない。")
        locations[title] = matches[0]
    return locations


def build():
    pandoc = shutil.which("pandoc")
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not (pandoc and office):
        raise RuntimeError("PandocとLibreOfficeが必要である。")
    text, toc = manuscript()
    tables = table_rows(text)
    write_tables(tables)
    draw(ROOT / "figures", tables)
    with TemporaryDirectory(prefix="ffta-revised-", dir=ROOT.parent) as directory:
        work = Path(directory)
        raw = work / "raw.docx"
        layout.command([pandoc, "--from=markdown-implicit_figures-smart", "--to=docx",
                        "-o", str(raw), MANUSCRIPT.name], ROOT)
        probe = work / "probe.docx"
        format_word(raw, probe, toc, {})
        pages = pdf_locations(layout.export_pdf(office, probe, work), toc)
        output = work / "thesis_revised.docx"
        format_word(raw, output, toc, pages)
        pdf_path = layout.export_pdf(office, output, work)
        if pdf_locations(pdf_path, toc) != pages:
            raise ValueError("目次と最終PDFで見出し頁が一致しない。")
        output.replace(ROOT / output.name)
        pdf_path.replace(ROOT / pdf_path.name)
    with fitz.open(ROOT / "thesis_revised.pdf") as pdf:
        print(f"本文{layout.body_count(text):,}字、PDF {len(pdf)}頁、目次{len(toc)}項目。")


if __name__ == "__main__":
    build()
