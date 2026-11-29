"""改訂稿の本文、図表、引用、証拠と原集計の対応を検証する。"""

import argparse
from hashlib import sha256
from pathlib import Path
import re
from zipfile import ZipFile

from docx import Document
import fitz

from build_revised import APPENDIX, BIBLIOGRAPHY, MANUSCRIPT, PROJECT_REFERENCES, REFERENCES, ROOT, contents, pdf_locations, table_rows
from build_thesis import TABLE_FILES, body_count
from check_thesis import check, normalized, read_rows


def plain_line(line):
    text = re.sub(r"\[([^]]+)\]\(https?://[^\s)]+\)", r"\1", line)
    text = re.sub(r"^(?:#{1,3} |- )", "", text)
    return normalized(text.replace("*", "").replace("\x60", ""))


def verify_bibliography(text, chapters, ledger):
    reference_block, appendix = text.split(f"\n{REFERENCES}\n", 1)[1].split(f"\n{APPENDIX}\n", 1)
    sources = BIBLIOGRAPHY.read_text(encoding="utf-8")
    bibliography, project = sources.split("\n## 研究資料\n", 1)
    expected = re.sub(r"^## ", "### ", bibliography.split("\n", 1)[1], flags=re.MULTILINE)
    check(reference_block.strip() == expected.strip(), "本文の参考文献が文献一覧と一致しない。")
    appendix_refs = appendix.split(f"\n{PROJECT_REFERENCES}\n", 1)[1]
    check(appendix_refs.strip() == project.strip(), "付録のデータ資料が一覧と一致しない。")
    for kind, entries, body, count in (("参考文献", bibliography, chapters, 28),
                                       ("付録・研究資料", project, chapters + appendix, 2)):
        references = [row for row in ledger if row["kind"] == kind]
        expected_entries = [line.split(" [", 1)[0][2:] for line in entries.splitlines() if line.startswith("- ")]
        check([row["claim"] for row in references] == expected_entries and len(references) == count,
              f"{kind}の書誌照合が不足または重複している。")
        for row in references:
            author, year = row["citation"].rsplit(" ", 1)
            check(re.search(rf"{re.escape(author)}[^\n。]{{0,45}}{re.escape(year)}", body) is not None,
                  f"本文に{row['citation']} の引用がない。")


def verify_body(chapters, word, pdf, reference_index):
    lines = [plain_line(line) for line in chapters.splitlines() if line and not line.startswith(("|", "!["))]
    start, end = [next(i for i, p in enumerate(word.paragraphs)
                       if p.style.name == "Heading 2" and p.text == title)
                  for title in ("第1章　はじめに", "参考文献")]
    displayed = [normalized(p.text) for p in word.paragraphs[start:end] if p.text.strip()]
    check(lines == displayed, "MarkdownとWordで本文の各段落が一致しない。")
    text = "".join(page.get_text(clip=fitz.Rect(0, 0, page.rect.width, 790)) for page in pdf[3:reference_index])
    text = normalized(text)
    location = 0
    for line in lines:
        match = text.find(line, location)
        check(match != -1, f"WordとPDFで該当本文が一致しない。{line[:44]}")
        location = match + len(line)
    return len(lines)


def verify_front_and_references(text, word, pdf, reference_index):
    title = plain_line(text.splitlines()[0])
    check(title == normalized(word.core_properties.title) == normalized(pdf.metadata["title"]), "表題のメタデータが一致しない。")
    abstract = text.split("\n## 要旨\n", 1)[1].split("\n## 目次\n", 1)[0]
    word_text = {normalized(p.text) for p in word.paragraphs if p.text.strip()}
    pdf_text = normalized(pdf[1].get_text())
    for line in abstract.splitlines():
        if line:
            check(plain_line(line) in word_text and plain_line(line) in pdf_text, "要旨とキーワードの表示が一致しない。")
    pdf_refs = normalized("".join(p.get_text(clip=fitz.Rect(0, 0, p.rect.width, 790)) for p in pdf[reference_index:]))
    for line in BIBLIOGRAPHY.read_text(encoding="utf-8").splitlines():
        if line.startswith("- "):
            check(plain_line(line) in word_text and plain_line(line) in pdf_refs,
                  f"WordまたはPDFで書誌の記載が一致しない。{line[:42]}")


def verify_tables(text, word, pdf, cases):
    tables = table_rows(text)
    word_tables = [[[cell.text for cell in row.cells] for row in table.rows] for table in word.tables]
    csv_tables = [read_rows(ROOT / "tables" / path) for path in TABLE_FILES]
    check(tables == word_tables == csv_tables, "Markdown・Word・CSVの表が一致しない。")
    for row, start in zip(tables[2][1:], (14, 18), strict=True):
        stated = [cases[f"SAR-{n:02d}"]["value"] for n in (start + 1, start + 2, start + 3, start)]
        check([value.replace(",", "") for value in row[1:]] == stated, f"{row[0]}の表3とPhase 3が一致しない。")
    for row, identity in zip(tables[1][3:8], (f"SAR-{i:02d}" for i in range(1, 6)), strict=True):
        case = cases[identity]
        check(row[1:3] == [case["local_names"], case["distinguishing_trait"]],
              f"表2の呼称・体長帯が{identity}と一致しない。")
    captions = re.findall(r"^\*\*(表[1-3]　.+)\*\*$", text, re.MULTILINE)
    for caption, table in zip(captions, tables, strict=True):
        pages = [normalized(page.get_text()) for page in pdf if normalized(caption) in normalized(page.get_text())]
        check(len(pages) == 1 and all(normalized(cell) in pages[0] for row in table for cell in row),
              f"「{caption}」のPDF表示で表の一部が見つからない。")
    return tables


def verify_figures(text, docx_path, pdf):
    figures = [ROOT / path for path in re.findall(r"^!\[.+\]\((figures/[^)]+)\)$", text, re.MULTILINE)]
    captions = re.findall(r"^\*\*(図[1-4]　.+)\*\*$", text, re.MULTILINE)
    with ZipFile(docx_path) as archive:
        check(archive.testzip() is None, "Wordファイルの整合性エラー。")
        embedded = {sha256(archive.read(name)).hexdigest() for name in archive.namelist() if name.startswith("word/media/")}
    check(len(figures) == len(captions) == 4 and {sha256(p.read_bytes()).hexdigest() for p in figures} == embedded,
          "Wordの図がMarkdownの図と一致しない。")
    for caption in captions:
        pages = [p for p in pdf if normalized(caption) in normalized(p.get_text())]
        check(len(pages) == 1, f"「{caption}」のPDF表示位置が不明である。")
        page = pages[0]
        images = page.get_image_info()
        check(len(images) == 1, f"「{caption}」が図の同じ頁にない。")
        image = fitz.Rect(images[0]["bbox"])
        bounds = fitz.Rect(61, 62, page.rect.width - 61, page.rect.height - 61)
        check(image in bounds, f"「{caption}」が本文の版面から外れる。")


def verify_originals(originals, printed):
    import xlrd

    sheets = ("c007-05-003", "c007-06-003")
    for original, sheet_name, row in zip(originals, sheets, printed[1:], strict=True):
        sheet = xlrd.open_workbook(original).sheet_by_name(sheet_name)
        port = next(sheet.cell_value(index, 0) for index in range(153, -1, -1) if sheet.cell_value(index, 0))
        cells = tuple(sheet.cell_value(153, index) for index in (4, 7, 9, 3))
        expected = tuple(int(value.replace(",", "")) for value in row[1:])
        check("小名浜（福島）" in port and sheet.row_values(153)[1:3] == ["まいわし", "（生鮮）"] and cells == expected,
              f"表3または図3と原集計の{sheet_name}が一致しない。")
    print("e-Statの原集計2ファイルを照合した。")


def verify(originals):
    text = MANUSCRIPT.read_text(encoding="utf-8")
    chapters = text[text.index("\n## 第1章　"):text.index(f"\n{REFERENCES}\n")]
    ledger = read_rows(ROOT / "final_evidence_check_revised.csv", named=True)
    cases = {row["evidence_id"]: row for row in read_rows(ROOT.parent / "phase3" / "case_evidence.csv", named=True)}
    check(len({row["check_id"] for row in ledger}) == len(ledger), "証拠照合IDが重複している。")
    for row in ledger:
        ids = set(row["case_evidence_ids"].split(" | ")) - {""}
        check(ids <= cases.keys(), f"{row['check_id']} の証拠IDがPhase 3にない。")
        check(all(row[field] for field in ("source_urls", "locator", "status", "access_note", "source_role")),
              f"{row['check_id']} の照合根拠が不足している。")
    verify_bibliography(text, chapters, ledger)

    toc = contents(chapters)
    toc_text = text.split("\n## 目次\n", 1)[1].split("\n## 第1章　", 1)[0]
    check(re.findall(r"^\s*- (.+)$", toc_text, re.MULTILINE) == [title for _, title in toc],
          "Markdownの目次と各章節が一致しない。")
    docx_path, pdf_path = [ROOT / f"thesis_revised.{extension}" for extension in ("docx", "pdf")]
    word = Document(docx_path)
    pages = pdf_locations(pdf_path, toc)
    for title, page in pages.items():
        check(any(p.text == f"{title}\t{page}" for p in word.paragraphs), f"Wordで{title}の目次頁が異なる。")
    with fitz.open(pdf_path) as pdf:
        check(all(abs(p.rect.width - 595.3) < 1 and abs(p.rect.height - 841.9) < 1 for p in pdf), "PDFがA4でない。")
        reference_index = pages["参考文献"] - 1
        toc_lines = {normalized(re.sub(r"\.{2,}", "", line)) for line in pdf[2].get_text().splitlines()}
        for title, page in pages.items():
            check(normalized(f"{title}{page}") in toc_lines, f"PDFで{title}の目次頁が異なる。")
        verify_front_and_references(text, word, pdf, reference_index)
        paragraphs = verify_body(chapters, word, pdf, reference_index)
        tables = verify_tables(text, word, pdf, cases)
        verify_figures(text, docx_path, pdf)
        manuscript = re.sub(r"^\*\*[図表][1-4]　.+\*\*$", "", chapters, flags=re.MULTILINE)
        for label in ("表1", "表2", "表3", "図1", "図2", "図3", "図4"):
            check(label in manuscript, f"{label}への本文参照がない。")
        check(not any("\ufffd" in page.get_text() for page in pdf), "PDFの文字に置換文字が含まれる。")
        page_count = len(pdf)
    if originals:
        verify_originals(originals, tables[2])
    print(f"本文{body_count(text):,}字、{paragraphs}ブロック、PDF {page_count}頁、目次{len(toc)}項目、"
          f"図4点、表3点、外部文献28項目、付録の研究資料2項目、証拠照合{len(ledger)}行。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-xls", nargs=2, type=Path, metavar=("XLS_2023", "XLS_2024"))
    verify(parser.parse_args().original_xls)
