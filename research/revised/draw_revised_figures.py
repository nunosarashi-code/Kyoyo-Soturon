"""改訂稿の模式図と、表3の公表値に基づく棒グラフを生成する。"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "final"))
from draw_figures import GRAY, GREEN, INK, PALE, TEAL, WHEAT, arrow, box, canvas, label, save

import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter


def workflow(path):
    figure, axis = canvas((9, 2.16))
    starts = (0.022, 0.272, 0.522, 0.772)
    width = 0.206
    steps = (
        ("記載を抽出", "呼称・対象・時期・地域\n話者・用途・資料の箇所"),
        ("大きさと呼称", "体長や成長段階との\n対応が記されているか"),
        ("同じ対象の用途", "対象の範囲、時期、地域、\n利用者・集計単位を照合"),
        ("区別する理由", "用途で基準が変わるか\n話者の説明と時系列を確認"),
    )
    for index, (x, (heading, detail)) in enumerate(zip(starts, steps)):
        box(axis, x, 0.16, width, 0.68, fill=PALE if index == 0 else GREEN)
        label(axis, x + width / 2, 0.65, heading, size=13, weight="bold")
        label(axis, x + width / 2, 0.37, detail, size=10.3)
        if index < len(starts) - 1:
            arrow(axis, x + width + 0.006, starts[index + 1] - 0.006, 0.50)
    save(figure, path)


def dohoku(path, rows):
    figure, axis = canvas((9, 2.69))
    starts = (0.040, 0.368, 0.696)
    width = 0.266
    for x, heading in zip(starts, ("解説の呼称と大きさ", "解説にある漁法", "解説にある用途")):
        label(axis, x + width / 2, 0.90, heading, color=TEAL, weight="bold")
    gears = ("棒受け網など", "沖合底びき網・定置網など")
    uses = ("食用", "主に養殖餌料")
    for y, row, gear, use in zip((0.58, 0.32), rows, gears, uses):
        box(axis, 0.039, y, 0.923, 0.204, fill=PALE)
        for x, value in zip(starts, (f"{row[1]}\n{row[2]}", gear, use)):
            label(axis, x + width / 2, y + 0.102, value, size=12.5)
    box(axis, 0.039, 0.037, 0.923, 0.165, fill=WHEAT, dashed=True)
    label(axis, 0.5, 0.12, "別資料のオオナゴの食用例　燻製・かば焼きなど", size=12)
    save(figure, path)


def shipments(path, rows):
    figure, axis = plt.subplots(figsize=(8.9, 4.8))
    figure.subplots_adjust(left=0.11, right=0.97, bottom=0.26, top=0.94)
    indices = range(3)
    for row, offset, color, pattern in zip(rows, (-0.19, 0.19), ("#234868", "#a6d2cd"), ("", "//")):
        year, *values, _total = row
        bars = axis.bar([index + offset for index in indices],
                        [int(v.replace(",", "")) for v in values], width=0.33,
                        color=color, edgecolor=INK, linewidth=0.8, hatch=pattern, label=year)
        axis.bar_label(bars, labels=values, padding=4, fontsize=11, color=INK)
    axis.set_ylim(0, 3000)
    axis.set_yticks(range(0, 3001, 500))
    axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    axis.set_xticks(indices, ("生鮮食用向け", "その他の\n食用加工品向け", "養殖用又は漁業用\n餌料向け"))
    axis.set_ylabel("出荷量（t）", fontsize=12, labelpad=8, color=INK)
    axis.set_xlabel("用途区分", fontsize=11, labelpad=6, color=INK)
    axis.tick_params(axis="both", labelsize=11, colors=INK, length=0, pad=5)
    axis.set_axisbelow(True)
    axis.grid(axis="y", color="#d9e1e8", linewidth=0.8)
    axis.spines[["top", "right"]].set_visible(False)
    axis.spines[["left", "bottom"]].set_color(GRAY)
    axis.legend(title="対象年", frameon=True, loc="upper left", ncols=2, facecolor="white", fontsize=11)
    figure.text(0.11, 0.065, "出典　農林水産省（2024，2025）表2の公表値。回答欠損時は前年等の構成比で補完する。",
                fontsize=9.2, color=GRAY)
    save(figure, path)


def evidence(path):
    figure, axis = canvas((9, 2.84))
    starts = (0.224, 0.481, 0.738)
    width = 0.239
    headings = ("呼称と大きさ", "同じ対象の用途", "区別基準の変化・\n成立の理由")
    for x, heading in zip(starts, headings):
        label(axis, x + width / 2, 0.88, heading, color=TEAL, weight="bold", size=11.5)
    rows = (
        ("道北\nイカナゴ属", "記載あり", "同じ解説に記載", "判断保留"),
        ("福島\nマイワシ", "記載あり", "港・品目別の統計\n呼称別は未確認", "判断保留"),
        ("福島\nマダラ", "記載あり", "市況・加工の記事\n呼称別は未確認", "判断保留"),
    )
    for index, (y, row) in enumerate(zip((0.54, 0.29, 0.04), rows)):
        box(axis, 0.026, y, 0.178, 0.197, fill=PALE)
        label(axis, 0.115, y + 0.099, row[0], weight="bold")
        colors = (GREEN, GREEN if index == 0 else WHEAT, PALE)
        for x, value, fill in zip(starts, row[1:], colors):
            box(axis, x, y, width, 0.197, fill=fill)
            label(axis, x + width / 2, y + 0.099, value, size=11.5)
    save(figure, path)


def draw(destination, tables):
    destination.mkdir(exist_ok=True)
    with plt.rc_context({"font.family": ["Noto Sans CJK JP"], "axes.unicode_minus": False}):
        workflow(destination / "figure_1_workflow.png")
        dohoku(destination / "figure_2_dohoku.png", tables[1][1:3])
        shipments(destination / "figure_3_onahama_shipments.png", tables[2][1:])
        evidence(destination / "figure_4_evidence.png")
