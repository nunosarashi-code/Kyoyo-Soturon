"""依頼文の明示指定で提出版のWord・PDFを生成する。入力は変更しない。"""

from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
import fitz


ROOT = Path(__file__).resolve().parent
MANUSCRIPT = ROOT / "thesis_submission.md"
BIBLIOGRAPHY = ROOT / "bibliography_submission.md"
CHAPTER_ONE = "第1章　はじめに"
REFERENCES = "参考文献"
APPENDIX = "付録　資料の追跡方法"
AUTHOR = "【学籍番号】　【氏名】　【所属】"
LATIN = "Times New Roman"
MINCHO = "Noto Serif CJK JP"
GOTHIC = "Noto Sans CJK JP"
BODY_STYLES = ("Normal", "BodyText", "FirstParagraph", "Compact")
PAGE_MARGINS = {"top_margin": 35, "bottom_margin": 30, "left_margin": 30, "right_margin": 30}
# 原本不在時の編集上の選択。依頼文にない寸法・段落値は適合報告に記録する。
HEADER_FOOTER = 15
LINE_SPACING_PT = 18
AFTER_BODY = 6
PUNCTUATION_CLEARANCE_PT = 4
TABLE_WIDTHS = ((32, 37, 42, 39), (27, 34, 43, 46), (17, 28, 37, 47, 21))


def child(parent, tag):
    node = parent.find(qn(f"w:{tag}"))
    if node is None:
        node = OxmlElement(f"w:{tag}")
        parent.append(node)
    return node


def typeface(properties, japanese, points):
    fonts = properties.get_or_add_rFonts()
    fonts.attrib.clear()
    for key, family in (("ascii", LATIN), ("hAnsi", LATIN), ("cs", LATIN), ("eastAsia", japanese)):
        fonts.set(qn(f"w:{key}"), family)
    for key in ("sz", "szCs"):
        child(properties, key).set(qn("w:val"), str(round(points * 2)))
    lang = child(properties, "lang")
    lang.set(qn("w:val"), "en-US")
    lang.set(qn("w:eastAsia"), "ja-JP")


def font_paragraph(paragraph, japanese, points):
    for run in paragraph._p.xpath(".//w:r"):
        typeface(run.get_or_add_rPr(), japanese, points)


def indent(paragraph, first_line):
    paragraph.paragraph_format.first_line_indent = Pt(11 if first_line else 0)
    element = paragraph._p.get_or_add_pPr().find(qn("w:ind"))
    element.set(qn("w:firstLineChars"), "100" if first_line else "0")


def set_page(document):
    section = document.sections[0]
    section.orientation = WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = Mm(210), Mm(297)
    for key, value in PAGE_MARGINS.items():
        setattr(section, key, Mm(value))
    section.gutter = Mm(0)
    section.header_distance = section.footer_distance = Mm(HEADER_FOOTER)
    section.different_first_page_header_footer = False
    for element in document._element.xpath(".//w:lnNumType | .//w:docGrid"):
        element.getparent().remove(element)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = child(footer._p, "fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer.paragraph_format.space_after = Pt(0)


def set_styles(document):
    styles = {style.style_id: style for style in document.styles}
    for name in BODY_STYLES + ("Footer", "Caption", "Title", "Subtitle", "Heading1", "Heading2", "Heading3"):
        if name not in styles:
            continue
        style = styles[name]
        prominent = name in ("Title", "Subtitle") or name.startswith("Heading")
        points = 14 if name in ("Title", "Subtitle") else 12 if prominent else 11
        typeface(style.element.get_or_add_rPr(), GOTHIC if prominent else MINCHO, points)
        style.font.italic = False
        style.font.color.rgb = RGBColor(0, 0, 0)
        if prominent:
            style.font.bold = True
        fmt = style.paragraph_format
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(AFTER_BODY)
        fmt.line_spacing = Pt(20 if prominent else LINE_SPACING_PT)
        fmt.widow_control = True


def set_table(table, widths, number):
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for column, width in zip(table.columns, widths, strict=True):
        column.width = Mm(width)
    properties = table._tbl.tblPr
    table_width = child(properties, "tblW")
    table_width.set(qn("w:type"), "dxa")
    table_width.set(qn("w:w"), str(Mm(sum(widths)).twips))
    border = child(properties, "tblBorders")
    for side in ("top", "bottom", "insideH", "left", "right", "insideV"):
        item = child(border, side)
        item.set(qn("w:val"), "single" if side in ("top", "bottom", "insideH") else "nil")
        item.set(qn("w:sz"), "4")
        item.set(qn("w:color"), "8A8A8A")
    for index, row in enumerate(table.rows):
        child(row._tr.get_or_add_trPr(), "cantSplit")
        if index == 0:
            child(row._tr.get_or_add_trPr(), "tblHeader")
        for column, (cell, width) in enumerate(zip(row.cells, widths, strict=True)):
            cell.width = Mm(width)
            attrs = cell._tc.get_or_add_tcPr()
            if index == 0:
                child(attrs, "shd").set(qn("w:fill"), "EEEEEE")
            for edge in ("left", "right", "top", "bottom"):
                margin = child(child(attrs, "tcMar"), edge)
                margin.set(qn("w:w"), "65")
                margin.set(qn("w:type"), "dxa")
            for paragraph in cell.paragraphs:
                fmt = paragraph.paragraph_format
                indent(paragraph, False)
                fmt.keep_with_next = True
                fmt.space_before = fmt.space_after = Pt(0)
                fmt.line_spacing = Pt(14.5)
                if number == 3 and column and index:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                font_paragraph(paragraph, MINCHO, 10.5)


def remove_list_number(paragraph):
    props = paragraph._p.get_or_add_pPr()
    number = props.find(qn("w:numPr"))
    if number is not None:
        props.remove(number)


def set_toc(paragraph, level, page):
    remove_list_number(paragraph)
    paragraph.style = "Normal"
    fmt = paragraph.paragraph_format
    fmt.left_indent = Mm(5 if level == 3 else 0)
    fmt.space_after = Pt(1)
    fmt.line_spacing = Pt(15)
    fmt.tab_stops.add_tab_stop(Mm(147), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    if page is not None:
        paragraph.add_run(f"\t{page}")


def format_word(source, destination, toc, pages):
    document = Document(source)
    set_page(document)
    set_styles(document)
    headings = dict(toc)
    in_toc, in_references = False, False
    title, subtitle = [p.text for p in document.paragraphs[:2]]
    document.core_properties.title = f"{title} ― {subtitle} ―"
    document.core_properties.author = document.core_properties.last_modified_by = ""
    document.core_properties.subject = "教養卒業論文"
    document.core_properties.comments = ""
    for index, paragraph in enumerate(document.paragraphs):
        text = paragraph.text
        style_id = paragraph.style.style_id
        fmt = paragraph.paragraph_format
        japanese, points = MINCHO, 11
        is_body = False
        if index < 3:
            japanese, points = GOTHIC, 14 if index < 2 else 12
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt.space_before = Pt(0)
            fmt.space_after = Pt((4, 9, 14)[index])
            fmt.line_spacing = Pt(22 if index < 2 else 20)
            fmt.keep_with_next = True
            for run in paragraph.runs:
                run.bold = index < 2
        elif style_id in ("Heading2", "Heading3"):
            japanese, points = GOTHIC, 12
            fmt.space_before = Pt(9)
            fmt.space_after = Pt(4)
            fmt.keep_with_next = True
            if text in ("目次", CHAPTER_ONE, REFERENCES, APPENDIX):
                fmt.page_break_before = True
                fmt.space_before = Pt(0)
            if text == "目次":
                in_toc = True
            if text == CHAPTER_ONE:
                in_toc = False
            if text == REFERENCES:
                in_references = True
            if text == APPENDIX:
                in_references = False
            if text == "FFTA内部研究資料":
                in_references = True
        elif in_toc and text in headings:
            set_toc(paragraph, headings[text], pages.get(text))
        elif paragraph._p.xpath(".//w:drawing"):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt.line_spacing = 1.0
            fmt.space_before = Pt(6)
            fmt.space_after = Pt(0)
            fmt.keep_with_next = True
        elif re.match(r"^[図表][1-4]　", text):
            fmt.keep_with_next = True
            fmt.space_before = Pt(4)
            fmt.space_after = Pt(4)
        elif text.startswith(("注　", "出典　")):
            points = 10.5
            fmt.space_after = Pt(4)
            fmt.line_spacing = Pt(15.5)
            fmt.keep_with_next = text.startswith("注　")
            fmt.keep_together = True
        elif in_references:
            remove_list_number(paragraph)
            fmt.space_after = Pt(5)
            fmt.keep_together = True
        else:
            is_body = bool(text) and not text.startswith("キーワード")
        indent(paragraph, is_body)
        if is_body:
            fmt.right_indent = Pt(PUNCTUATION_CLEARANCE_PT)
        font_paragraph(paragraph, japanese, points)
    for shape in document.inline_shapes:
        factor = min(Mm(144) / shape.width, Mm(85) / shape.height)
        shape.width, shape.height = round(shape.width * factor), round(shape.height * factor)
    for number, (table, widths) in enumerate(zip(document.tables, TABLE_WIDTHS, strict=True), 1):
        set_table(table, widths, number)
    document.save(destination)


def contents(text):
    body = text.split(f"\n## {CHAPTER_ONE}\n", 1)[1].split(f"\n## {REFERENCES}\n", 1)[0]
    entries = [(CHAPTER_ONE, 2)]
    entries.extend((title, len(mark)) for mark, title in re.findall(r"^(#{2,3}) (.+)$", body, re.MULTILINE))
    return entries + [(REFERENCES, 2), (APPENDIX, 2)]


def pdf_locations(path, toc):
    with fitz.open(path) as pdf:
        lines = [{re.sub(r"\s+", "", line) for line in page.get_text().splitlines()} for page in pdf]
    result = {}
    for title, _ in toc:
        candidates = [i for i, page in enumerate(lines[2:], 3) if re.sub(r"\s+", "", title) in page]
        if len(candidates) != 1:
            raise ValueError(f"PDFの見出し「{title}」の頁を確定できない。候補 {candidates}")
        result[title] = candidates[0]
    return result


def convert_pdf(office, source, temporary):
    profile = (temporary / "writer-profile").as_uri()
    subprocess.run([office, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
                    "pdf:writer_pdf_Export", "--outdir", str(temporary), str(source)], check=True, timeout=60)
    return source.with_suffix(".pdf")


def build():
    pandoc, office = shutil.which("pandoc"), shutil.which("soffice") or shutil.which("libreoffice")
    if not pandoc or not office:
        raise RuntimeError("PandocとLibreOfficeが必要である。")
    text = MANUSCRIPT.read_text(encoding="utf-8")
    toc = contents(text)
    with TemporaryDirectory(prefix="ffta-submission-", dir=ROOT.parent) as temporary:
        workspace = Path(temporary)
        raw = workspace / "raw.docx"
        subprocess.run([pandoc, "--from=markdown-implicit_figures-smart", "--to=docx", "-o", str(raw),
                        MANUSCRIPT.name], cwd=ROOT, check=True, timeout=60)
        probe = workspace / "probe.docx"
        format_word(raw, probe, toc, {})
        pages = pdf_locations(convert_pdf(office, probe, workspace), toc)
        word = workspace / "thesis_submission.docx"
        format_word(raw, word, toc, pages)
        pdf = convert_pdf(office, word, workspace)
        if pdf_locations(pdf, toc) != pages:
            raise ValueError("目次と最終PDFで頁が一致しない。")
        word.replace(ROOT / word.name)
        pdf.replace(ROOT / pdf.name)
    with fitz.open(ROOT / pdf.name) as result:
        print(f"Word・PDFを生成。PDF {len(result)}頁、目次 {len(toc)}項目。")


if __name__ == "__main__":
    build()
