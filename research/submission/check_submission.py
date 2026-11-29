"""提出版のWord設定、PDFの版面、引用と改訂稿からの内容保全を検証する。"""

import csv
from hashlib import sha256
import re
from unicodedata import normalize
from zipfile import ZipFile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
import fitz

from build_submission import (
    APPENDIX, AUTHOR, BIBLIOGRAPHY, BODY_STYLES, CHAPTER_ONE, GOTHIC, HEADER_FOOTER, LATIN,
    LINE_SPACING_PT, MANUSCRIPT, MINCHO, PAGE_MARGINS, REFERENCES, ROOT, contents, pdf_locations,
)


REVISED = ROOT.parent / "revised"
LOCATED_CITE = re.compile(r"（([^（）]*? (?:[12]\d{3}[a-d]?|年不詳|刊行日不詳): [^（）]+)）")
TABLE = re.compile(r"^\*\*(表[1-3]　.+)\*\*\n\n((?:\|[^\n]+\|\n)+)", re.MULTILINE)


def check(condition, description):
    if not condition:
        raise ValueError(description)


def compact(text):
    return re.sub(r"[\s\u00ad\u200b]+", "", normalize("NFKC", text))


def plain_line(line):
    text = re.sub(r"\[([^]]+)\]\(https?://[^\s)]+\)", r"\1", line)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    text = re.sub(r"^(?:#{1,3} |- )", "", text)
    return compact(text.replace("*", "").replace("\x60", ""))


def chapter_text(text):
    return text[text.index(f"\n## {CHAPTER_ONE}\n"):text.index(f"\n## {REFERENCES}\n")]


def paragraphs_only(text):
    return [line for line in text.splitlines() if line and not line.startswith(("|", "!["))]


def body_count(text):
    lines = [line for line in paragraphs_only(chapter_text(text))
             if not line.startswith(("#", "**図", "**表", "注　", "出典　"))]
    return len(re.sub(r"[\s*\x60]+", "", "".join(lines)))


def verify_citations_and_content(text):
    original = (REVISED / "thesis_revised.md").read_text(encoding="utf-8")
    bib = BIBLIOGRAPHY.read_text(encoding="utf-8")
    expected = bib.split("\n## FFTA内部研究資料\n", 1)[0].split("\n", 1)[1]
    entries = text.split(f"\n## {REFERENCES}\n", 1)[1].split(f"\n## {APPENDIX}\n", 1)[0]
    check(entries.strip() == re.sub(r"^## ", "### ", expected, flags=re.MULTILINE).strip(), "本文の文献一覧が書誌ファイルと一致しない。")
    annex = text.split("\n### FFTA内部研究資料\n", 1)[1]
    check(annex.strip() == bib.split("\n## FFTA内部研究資料\n", 1)[1].strip(), "付録の内部資料の記載が一致しない。")
    with (REVISED / "final_evidence_check_revised.csv").open(encoding="utf-8-sig", newline="") as source:
        ledger = [row for row in csv.DictReader(source) if row["check_id"].startswith("R-")]
    expected_keys = {row["citation"].replace("ほか ", "他 ") for row in ledger}
    for row in ledger:
        primary = row["source_urls"].split(" | ")[0]
        check(primary in bib, f"{row['check_id']} の出典URLが書誌にない。")

    authors = "|".join(re.escape(author) for author in sorted({row["citation"].rsplit(" ", 1)[0] for row in ledger}, key=len, reverse=True))
    old_cite = re.compile(rf"（(?:(?:{authors}) |(?=[12]\d{{3}}[a-d]?(?:，|）)))[^（）]+）")
    new_chapters = chapter_text(text)
    old_chapters = chapter_text(original)
    old_lines = [p for p in paragraphs_only(old_chapters) if not p.startswith("出典　")]
    new_lines = [p for p in paragraphs_only(new_chapters) if not p.startswith("出典　")]
    old_render = [plain_line(old_cite.sub("", line)) for line in old_lines]
    new_render = [plain_line(LOCATED_CITE.sub("", line)) for line in new_lines]
    check(old_render == new_render, "引用を除いた本文・注・見出しがPhase 5と一致しない。")
    check(not any(old_cite.search(LOCATED_CITE.sub("", line)) for line in new_lines), "本文に旧引用形式が残っている。")
    original_abstract = original.split("\n## 要旨\n", 1)[1].split("\n## 目次\n", 1)[0]
    submission_abstract = text.split("\n## 要旨\n", 1)[1].split("\n## 目次\n", 1)[0]
    check(original_abstract == submission_abstract, "要旨がPhase 5と一致しない。")
    old_annex_text = original.split(f"\n## {APPENDIX}\n", 1)[1].split("\n### 研究資料\n", 1)[0]
    new_annex_text = text.split(f"\n## {APPENDIX}\n", 1)[1].split("\n### FFTA内部研究資料\n", 1)[0]
    check(plain_line(old_cite.sub("", old_annex_text)) == plain_line(LOCATED_CITE.sub("", new_annex_text)), "付録の説明がPhase 5と一致しない。")
    all_citations = LOCATED_CITE.findall(new_chapters + new_annex_text)
    keys = {entry.split(": ", 1)[0] for citation in all_citations for entry in citation.split("、")}
    check(keys == expected_keys, f"本文の引用と証拠表の出典が一致しない。差分 {keys ^ expected_keys}")
    check(len(re.findall(r"^出典　", new_chapters, re.MULTILINE)) == 7, "図表の出典行が不足している。")
    books = bib.split("\n## 書籍・刊行冊子\n", 1)[1].split("\n## 学術論文\n", 1)[0]
    articles = bib.split("\n## 学術論文\n", 1)[1].split("\n## 学位論文・機関誌\n", 1)[0]
    check(len(re.findall(r"^- ", books, re.MULTILINE)) == 2 and len(re.findall(r"^- ", articles, re.MULTILINE)) == 4,
          "刊行冊子・学術論文の独立した書誌の件数が異なる。")
    check(len(re.findall(r"^- ", expected, re.MULTILINE)) == 23 and len(re.findall(r"^- ", annex, re.MULTILINE)) == 2,
          "外部資料と内部資料の件数が異なる。")
    old_count = len(old_cite.findall("\n".join(old_lines)))
    new_count = len(LOCATED_CITE.findall("\n".join(new_lines)))
    print(f"第1〜5章の引用箇所 {old_count}→{new_count}、図表出典7行、付録の引用2箇所、既存出典30ラベルを継承。")
    print(f"本文 {body_count(text):,}字（引用を除くと {body_count(LOCATED_CITE.sub('', text)):,}字）。")


def verify_word(word, path):
    check(len(word.sections) == 1, "Wordのセクション数が異なる。")
    sect = word.sections[0]
    for key, mm in {**PAGE_MARGINS, "page_width": 210, "page_height": 297,
                    "header_distance": HEADER_FOOTER, "footer_distance": HEADER_FOOTER}.items():
        check(getattr(sect, key).twips == Mm(mm).twips, f"Wordの{key}が設定値と一致しない。")
    with ZipFile(path) as source:
        check(source.testzip() is None, "Wordのパッケージが破損している。")
        check(all(b"<w:lnNumType" not in source.read(name) for name in source.namelist()
                  if name.startswith("word/") and name.endswith(".xml")), "Wordに行番号の設定がある。")
        media = {sha256(source.read(name)).hexdigest() for name in source.namelist() if name.startswith("word/media/")}
    expected = {sha256(p.read_bytes()).hexdigest() for p in (REVISED / "figures").glob("*.png")}
    check(len(expected) == 4 and media == expected, "改訂稿の図とWordに収録された図が一致しない。")
    check(word.paragraphs[2].text == AUTHOR and word.paragraphs[3].text == "要旨", "氏名欄と要旨の順序が異なる。")
    for index, paragraph in enumerate(word.paragraphs):
        heading = paragraph.style.style_id in ("Heading2", "Heading3")
        text = paragraph.text
        if index < 3:
            check(paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER, "冒頭の配置が中央揃えでない。")
        cjk = GOTHIC if index < 3 or heading else MINCHO
        points = 14 if index < 2 else 12 if index == 2 or heading else 10.5 if text.startswith(("注　", "出典　")) else 11
        for run in paragraph._p.xpath(".//w:r[w:t]"):
            p = run.rPr
            fonts = p.rFonts
            check((fonts.get(qn("w:eastAsia")), fonts.get(qn("w:ascii")), fonts.get(qn("w:hAnsi"))) == (cjk, LATIN, LATIN)
                  and p.find(qn("w:sz")).get(qn("w:val")) == str(int(2 * points)), f"Wordの文字設定が異なる。{text[:22]}")
    begin, end = [next(i for i, p in enumerate(word.paragraphs) if p.style.style_id == "Heading2" and p.text == label)
                  for label in (CHAPTER_ONE, REFERENCES)]
    for p in word.paragraphs[begin:end]:
        if p.text and p.style.style_id in BODY_STYLES and not re.match(r"^(?:[図表][1-4]　|注　|出典　)", p.text):
            check(p.paragraph_format.first_line_indent == Pt(11) and
                  p._p.pPr.ind.get(qn("w:firstLineChars")) == "100", f"Wordの本文字下げが異なる。{p.text[:22]}")
    styles = {s.style_id: s for s in word.styles}
    check(all(styles[s].paragraph_format.line_spacing == Pt(LINE_SPACING_PT) for s in BODY_STYLES), "Wordの本文行送りが異なる。")


def check_sequence(lines, pages, message):
    content = compact("".join(p.get_text(clip=fitz.Rect(0, 0, p.rect.width, 768)) for p in pages))
    position = 0
    for line in lines:
        item = plain_line(line)
        found = content.find(item, position)
        check(found >= 0, f"{message} {item[:52]}")
        position = found + len(item)


def verify_render(text, word, pdf, pages):
    body_lines = paragraphs_only(chapter_text(text))
    indices = [next(i for i, p in enumerate(word.paragraphs) if p.style.style_id == "Heading2" and p.text == label)
               for label in (CHAPTER_ONE, REFERENCES)]
    check([plain_line(line) for line in body_lines] == [compact(p.text) for p in word.paragraphs[slice(*indices)] if p.text.strip()],
          "MarkdownとWordの本文が一致しない。")
    check_sequence(body_lines, pdf[2:pages[REFERENCES] - 1], "MarkdownとPDFの本文が一致しない。")
    intro = paragraphs_only(text.split("\n## 目次\n", 1)[0])
    check_sequence(intro, pdf[:1], "タイトル・氏名・要旨がPDF第1頁にない。")
    toc_lines = {compact(re.sub(r"\.{2,}", "", line)) for line in pdf[1].get_text().splitlines()}
    for label, page in pages.items():
        check(any(p.text == f"{label}\t{page}" for p in word.paragraphs) and compact(f"{label}{page}") in toc_lines,
              f"見出し「{label}」の目次ページが一致しない。")
    bibliography = [line for line in BIBLIOGRAPHY.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]
    word_lines = {compact(p.text) for p in word.paragraphs}
    check(all(plain_line(line) in word_lines for line in bibliography), "Wordに書誌項目の欠落がある。")
    check_sequence(bibliography, pdf[pages[REFERENCES] - 1:], "PDFに書誌項目の欠落がある。")


def verify_figures_and_bounds(text, word, pdf):
    tables = []
    for caption, grid in TABLE.findall(text):
        header, _, *rows = grid.splitlines()
        table = [[field.strip() for field in row.strip("|").split("|")] for row in [header, *rows]]
        tables.append(table)
        matches = [compact(page.get_text()) for page in pdf if compact(caption) in compact(page.get_text())]
        check(len(matches) == 1 and all(compact(cell) in matches[0] for row in table for cell in row),
              f"PDFで「{caption}」の表全体を同じ頁に確認できない。")
    check(tables == [[[c.text for c in r.cells] for r in t.rows] for t in word.tables] and len(tables) == 3,
          "MarkdownとWordの表が一致しない。")
    for table, filename in zip(tables, ("table_1_sources.csv", "table_2_names_and_uses.csv", "table_3_onahama_shipments.csv"), strict=True):
        with (REVISED / "tables" / filename).open(encoding="utf-8", newline="") as source:
            check(table == list(csv.reader(source)), f"改訂稿の{filename}と異なる。")
    figures = re.findall(r"^\*\*(図[1-4]　.+)\*\*$", text, re.MULTILINE)
    check(len(figures) == 4, "図番号・表題が不足している。")
    for caption in figures:
        matches = [page for page in pdf if compact(caption) in compact(page.get_text())]
        check(len(matches) == 1 and len(matches[0].get_image_info()) == 1, f"PDFで「{caption}」と図が同じ頁にない。")
    fonts = set()
    for page in pdf:
        check(abs(page.rect.width - 595.3) < 0.8 and abs(page.rect.height - 841.9) < 0.8, "PDFがA4縦でない。")
        left, right = Mm(30).pt, page.rect.width - Mm(30).pt
        top, bottom = Mm(35).pt, page.rect.height - Mm(30).pt
        bounds = fitz.Rect(left - 1, top - 1, right + 1, bottom + 1)
        squares = [im["bbox"] for im in page.get_image_info()] + [stroke["rect"] for stroke in page.get_drawings()]
        check(all(fitz.Rect(box) in bounds for box in squares), f"PDF {page.number + 1}頁の図表が指定余白を越える。")
        lines = [line for b in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"] if "lines" in b for line in b["lines"]]
        for line in lines:
            rendered = "".join(s["text"] for s in line["spans"])
            if line["bbox"][1] > bottom + 10 and rendered.strip() == str(page.number + 1):
                continue
            check(top - 2 <= line["bbox"][1] and line["bbox"][3] <= bottom + 2,
                  f"PDF {page.number + 1}頁の本文が上下の余白を越える。{rendered[:28]}")
            check("\ufffd" not in rendered, f"PDF {page.number + 1}頁に置換文字がある。")
            fonts.update(span["font"] for span in line["spans"])
        # CJKの文字枠は句読点のインクより広いため、左右は実際の描画を確認する。
        for margin in (fitz.Rect(0, top - 2, left - 1.5, bottom + 2),
                       fitz.Rect(right + 1.5, top - 2, page.rect.width, bottom + 2)):
            ink = page.get_pixmap(matrix=fitz.Matrix(3, 3), colorspace=fitz.csGRAY, clip=margin, alpha=False)
            check(min(ink.samples, default=255) >= 180, f"PDF {page.number + 1}頁の描画が左右の余白を越える。")
    check(all(any(name.startswith(family) for name in fonts) for family in ("TimesNewRoman", "NotoSerifCJKjp", "NotoSansCJKjp")),
          "PDFで指定した3書体を確認できない。")


def verify():
    text = MANUSCRIPT.read_text(encoding="utf-8")
    verify_citations_and_content(text)
    docx_path = ROOT / "thesis_submission.docx"
    pdf_path = ROOT / "thesis_submission.pdf"
    word = Document(docx_path)
    verify_word(word, docx_path)
    pages = pdf_locations(pdf_path, contents(text))
    with fitz.open(pdf_path) as pdf:
        verify_render(text, word, pdf, pages)
        verify_figures_and_bounds(text, word, pdf)
        print(f"A4 PDF {len(pdf)}頁、図4点、表3点、目次 {len(pages)}項目、参考文献23件と内部資料2件。")


if __name__ == "__main__":
    verify()
