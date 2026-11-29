"""大学原本から照合した設定でPhase 6のWordを整形し、Word・PDFを再生成する。"""

import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
import fitz


HERE = Path(__file__).resolve().parent
PHASE6 = HERE.parent / "submission"
sys.path.insert(0, str(PHASE6))
from build_submission import (
    APPENDIX, AUTHOR, GOTHIC, LATIN, MANUSCRIPT, MINCHO, PUNCTUATION_CLEARANCE_PT, REFERENCES,
    contents, convert_pdf, pdf_locations,
)
from check_submission import (
    check, check_sequence, paragraphs_only, verify_citations_and_content, verify_figures_and_bounds, verify_render,
)


SOURCE = PHASE6 / "thesis_submission.docx"
TEMPLATE_SHA256 = "0ad23b99123634a22ac47352faca990dcbe39676f55382c0c851d3d9ca9e53dc"
PAGE = {
    "pgSz": {"w": "11906", "h": "16838"},
    "pgMar": {"top": "1985", "right": "1701", "bottom": "1701", "left": "1701",
              "header": "851", "footer": "992", "gutter": "0"},
    "cols": {"space": "425"},
    "docGrid": {"type": "lines", "linePitch": "360"},
}
DOCUMENT_SETTINGS = {"defaultTabStop": "840", "characterSpacingControl": "compressPunctuation"}
FRONT_LINE_PT = 24
BODY_LINE_PT = 18


def attributes(element):
    return {key.split("}")[-1]: value for key, value in element.attrib.items()}


def check_original(path):
    check(sha256(path.read_bytes()).hexdigest() == TEMPLATE_SHA256, "照合した原本とファイルのSHA-256が異なる。")
    original = Document(path)
    section = original.sections[0]._sectPr
    check(len(original.sections) == 1, "原本のセクション数が異なる。")
    check(all(attributes(section.find(qn(f"w:{key}"))) == value for key, value in PAGE.items()),
          "原本のセクション設定が異なる。")
    check(all(original.settings.element.find(qn(f"w:{key}")).get(qn("w:val")) == value
              for key, value in DOCUMENT_SETTINGS.items()), "原本のタブ・文字間隔設定が異なる。")
    check(original.settings.element.find(qn("w:themeFontLang")).get(qn("w:eastAsia")) == "ja-JP",
          "原本の東アジア言語設定が異なる。")
    for paragraph, points in zip(original.paragraphs[:3], (14, 14, 12), strict=True):
        check(paragraph.paragraph_format.line_spacing == Pt(FRONT_LINE_PT) and
              paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER and
              all(run.font.size == Pt(points) for run in paragraph.runs if run.text.strip()),
              "原本の冒頭の行送り・配置・文字サイズが異なる。")
    body = original.paragraphs[5]
    check(body.style.paragraph_format.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY and
          body.style.paragraph_format.widow_control is False and
          body._p.pPr.ind.get(qn("w:firstLineChars")) == "100" and
          all(run.font.size == Pt(11) for run in body.runs if run.text.strip()), "原本の本文段落設定が異なる。")
    check(attributes(section.find(qn("w:lnNumType"))) == {"countBy": "1", "restart": "continuous"},
          "原本のレビュー用行番号設定が異なる。")


def set_page(document):
    section = document.sections[0]._sectPr
    for name, values in PAGE.items():
        element = section.find(qn(f"w:{name}"))
        if element is None:
            element = OxmlElement(f"w:{name}")
            section.insert_element_before(element, "w:printerSettings", "w:sectPrChange")
        element.attrib.clear()
        for key, value in values.items():
            element.set(qn(f"w:{key}"), value)
    numbering = section.find(qn("w:lnNumType"))
    if numbering is not None:
        section.remove(numbering)
    for key, value in DOCUMENT_SETTINGS.items():
        document.settings.element.find(qn(f"w:{key}")).set(qn("w:val"), value)
    document.settings.element.find(qn("w:themeFontLang")).set(qn("w:eastAsia"), "ja-JP")


def is_indented(paragraph):
    properties = paragraph._p.pPr
    return properties is not None and properties.ind is not None and properties.ind.get(qn("w:firstLineChars")) == "100"


def use_grid(paragraph, enabled):
    properties = paragraph._p.get_or_add_pPr()
    node = properties.find(qn("w:snapToGrid"))
    if node is None:
        node = OxmlElement("w:snapToGrid")
        properties.insert_element_before(node, "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents",
                                         "w:jc", "w:textDirection", "w:outlineLvl", "w:rPr", "w:sectPr")
    node.set(qn("w:val"), "1" if enabled else "0")


def regular_weight(paragraph):
    for run in paragraph.runs:
        run.bold = False
        complex_bold = run._r.rPr.find(qn("w:bCs"))
        if complex_bold is not None:
            complex_bold.set(qn("w:val"), "0")


def set_paragraphs(document):
    in_references = False
    for index, paragraph in enumerate(document.paragraphs):
        heading = paragraph.style.style_id in ("Heading2", "Heading3")
        if heading:
            if paragraph.text in (REFERENCES, "FFTA内部研究資料"):
                in_references = True
            elif paragraph.text == APPENDIX:
                in_references = False
        body = is_indented(paragraph) or (in_references and not heading and bool(paragraph.text))
        use_grid(paragraph, body)
        fmt = paragraph.paragraph_format
        if index < 3:
            fmt.line_spacing = Pt(FRONT_LINE_PT)
            fmt.space_before = fmt.space_after = Pt(0)
            regular_weight(paragraph)
        elif heading:
            regular_weight(paragraph)
        elif body:
            # Preserve the right indent used to keep hanging punctuation inside the text area.
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            fmt.line_spacing = Pt(BODY_LINE_PT)
            fmt.space_before = fmt.space_after = Pt(0)
            fmt.widow_control = False
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    use_grid(paragraph, False)
    for section in document.sections:
        for paragraph in section.footer.paragraphs:
            use_grid(paragraph, False)


def toc_entry(paragraph, titles):
    title, tab, number = paragraph.text.partition("\t")
    return title if tab and number.isdigit() and title in titles else None


def update_toc(document, pages):
    changed = 0
    seen = set()
    for paragraph in document.paragraphs:
        title = toc_entry(paragraph, pages)
        if title is not None:
            run = paragraph.runs[-1]
            check(re.fullmatch(r"\t\d+", run.text), f"目次の頁ランに対応できない。{title}")
            new_value = f"\t{pages[title]}"
            if run.text != new_value:
                run.text = new_value
                changed += 1
            seen.add(title)
    check(seen == pages.keys(), "目次の項目が不足している。")
    return changed


def preserved_content(word, original, titles, path):
    def content(document):
        return [(p.style.style_id, toc_entry(p, titles) or p.text) for p in document.paragraphs]

    check(content(word) == content(original), "目次の頁番号以外のWord段落がPhase 6と異なる。")
    check(word.paragraphs[2].text == AUTHOR, "本人情報の仮入力欄が異なる。")
    check([(t._tbl.tblPr.xml, t._tbl.tblGrid.xml) for t in word.tables] ==
          [(t._tbl.tblPr.xml, t._tbl.tblGrid.xml) for t in original.tables], "表の幅・罫線・列設定が異なる。")
    check([r.target_ref for r in word.part.rels.values() if r.is_external] ==
          [r.target_ref for r in original.part.rels.values() if r.is_external], "Wordの出典リンクが異なる。")

    def images(archive):
        return {name: sha256(archive.read(name)).hexdigest() for name in archive.namelist() if name.startswith("word/media/")}

    with ZipFile(path) as output, ZipFile(SOURCE) as base:
        check(output.testzip() is None, "Wordファイルの整合性エラー。")
        check(len(images(base)) == 4 and images(output) == images(base), "埋め込みの図がPhase 6と異なる。")
        check(all(b"<w:lnNumType" not in output.read(name) for name in output.namelist()
                  if name.startswith("word/") and name.endswith(".xml")), "行番号設定が残っている。")


def verify_settings(word):
    check(len(word.sections) == 1, "最終版のセクション数が異なる。")
    section = word.sections[0]._sectPr
    check(all(attributes(section.find(qn(f"w:{key}"))) == value for key, value in PAGE.items()),
          "最終版のページ設定が原本と異なる。")
    for key, value in DOCUMENT_SETTINGS.items():
        check(word.settings.element.find(qn(f"w:{key}")).get(qn("w:val")) == value, f"最終版の文書設定が異なる。{key}")
    check(word.settings.element.find(qn("w:themeFontLang")).get(qn("w:eastAsia")) == "ja-JP", "東アジア言語設定が異なる。")
    check(all(p.paragraph_format.line_spacing == Pt(FRONT_LINE_PT) and
              p.alignment == WD_ALIGN_PARAGRAPH.CENTER for p in word.paragraphs[:3]), "冒頭の固定行送り・中央揃えが異なる。")
    in_references = False
    for index, p in enumerate(word.paragraphs):
        is_heading = p.style.style_id in {"Heading2", "Heading3"}
        if is_heading and p.text in (REFERENCES, APPENDIX, "FFTA内部研究資料"):
            in_references = p.text != APPENDIX
        prominent = index < 3 or is_heading
        jp = GOTHIC if prominent else MINCHO
        points = 14 if index < 2 else 12 if prominent else 10.5 if p.text.startswith(("注　", "出典　")) else 11
        for run in p._p.xpath(".//w:r[w:t]"):
            props = run.rPr
            check(props.rFonts.get(qn("w:eastAsia")) == jp and props.rFonts.get(qn("w:ascii")) == LATIN and
                  props.rFonts.get(qn("w:hAnsi")) == LATIN and props.find(qn("w:sz")).get(qn("w:val")) == str(int(points * 2)),
                  f"日本語・英数字の書体や文字サイズが異なる。{p.text[:22]}")
            if prominent:
                check(props.find(qn("w:b")).get(qn("w:val")) == "0", f"冒頭または見出しの字体が太字になっている。{p.text[:22]}")
        indented = is_indented(p)
        if indented or (in_references and not is_heading and p.text):
            fmt = p.paragraph_format
            check(p.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY and fmt.line_spacing == Pt(BODY_LINE_PT) and
                  fmt.space_before == fmt.space_after == Pt(0) and fmt.widow_control is False,
                  f"本文または文献の段落書式が異なる。{p.text[:22]}")
            check(p._p.pPr.find(qn("w:snapToGrid")).get(qn("w:val")) == "1", f"行グリッドが無効である。{p.text[:22]}")
            if indented:
                check(fmt.first_line_indent == Pt(11) and fmt.right_indent == Pt(PUNCTUATION_CLEARANCE_PT),
                      f"本文の段落インデントが異なる。{p.text[:22]}")
            else:
                check(fmt.first_line_indent in (None, 0), f"文献項目に字下げがある。{p.text[:22]}")


def verify_output(docx_path, pdf_path, text, toc, pages):
    word = Document(docx_path)
    preserved_content(word, Document(SOURCE), dict(toc), docx_path)
    verify_settings(word)
    check(pdf_locations(pdf_path, toc) == pages, "WordとPDFの目次頁が一致しない。")
    with fitz.open(pdf_path) as pdf:
        verify_render(text, word, pdf, pages)
        annex = text.split(f"\n## {APPENDIX}\n", 1)[1].split("\n### FFTA内部研究資料\n", 1)[0]
        check_sequence(paragraphs_only(annex), pdf[pages[APPENDIX] - 1:], "PDFの付録本文が異なる。")
        verify_figures_and_bounds(text, word, pdf)
        for page in pdf:
            footer = fitz.Rect(page.rect.width / 2 - 30, page.rect.height - 71, page.rect.width / 2 + 30, page.rect.height)
            check(page.get_text(clip=footer).strip() == str(page.number + 1), f"PDF {page.number + 1}頁の頁番号が異なる。")
        return len(pdf)


def build():
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if office is None:
        raise RuntimeError("LibreOffice Writerが必要である。")
    text = MANUSCRIPT.read_text(encoding="utf-8")
    verify_citations_and_content(text)
    toc = contents(text)
    word = Document(SOURCE)
    set_page(word)
    set_paragraphs(word)
    with TemporaryDirectory(prefix="ffta-verified-", dir=HERE.parent) as directory:
        temporary = Path(directory)
        probe = temporary / "probe.docx"
        word.save(probe)
        pages = pdf_locations(convert_pdf(office, probe, temporary), toc)
        changes = update_toc(word, pages)
        docx_path = temporary / "thesis_verified.docx"
        word.save(docx_path)
        pdf_path = convert_pdf(office, docx_path, temporary)
        page_count = verify_output(docx_path, pdf_path, text, toc, pages)
        docx_path.replace(HERE / docx_path.name)
        pdf_path.replace(HERE / pdf_path.name)
    print(f"検証完了　PDF {page_count}頁、目次{len(pages)}項目（頁番号の更新{changes}項目）、図4点、表3点。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, help="再配布しない大学原本を指定すると、設定とSHA-256を再照合する。")
    args = parser.parse_args()
    if args.template:
        check_original(args.template)
        print("指定原本のSHA-256と設定値が一致した。")
    build()
