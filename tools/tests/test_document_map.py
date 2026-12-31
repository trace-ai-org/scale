"""The document map of a curation folder (scale source map; tools/docmap.py), on small PDFs made here with PyMuPDF:
a vector plot, a raster image, a table, a table continued over two pages, a figure drawn on the page before its
caption, and two supporting-information files found by their sha256."""

import importlib.util
import json
import shutil

import pytest

from conftest import REPO
from scale import curate, docmap, layout
from scale.cli import main
from scale.util import load_doc

pymupdf = pytest.importorskip("pymupdf")

BODY = ("The copper catalyst was tested in a fixed-bed reactor at several temperatures and pressures, "
        "and the products were analysed by gas chromatography during every run.")


def _si_pages():
    spec = importlib.util.spec_from_file_location("si_pages", REPO / "skills/curate-corpus/scripts/si_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def body(page, y, lines=4):
    for i in range(lines):
        page.insert_text((72, y + 14 * i), BODY[:80] if i % 2 == 0 else BODY[80:], fontsize=10)
    return y + 14 * lines


def plot(page, x0, y0, x1, y1, points=30):
    """A line plot drawn as paths: two axes, a curve of known points, tick labels."""
    page.draw_line((x0, y1), (x1, y1))
    page.draw_line((x0, y0), (x0, y1))
    pts = [(x0 + (x1 - x0) * i / (points - 1), y1 - (y1 - y0) * ((i * 7) % points) / points) for i in range(points)]
    page.draw_polyline(pts)
    for k in range(3):
        page.insert_text((x0 + (x1 - x0) * k / 2 - 4, y1 + 10), str(400 + 50 * k), fontsize=7)


def image(page, rect):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), 0)
    pix.clear_with(140)
    page.insert_image(pymupdf.Rect(*rect), pixmap=pix)


def grid(page, y0, rows, x=(72, 200, 320, 440), h=20):
    ys = [y0 + h * k for k in range(len(rows) + 1)]
    for xx in x:
        page.draw_line((xx, ys[0]), (xx, ys[-1]))
    for yy in ys:
        page.draw_line((x[0], yy), (x[-1], yy))
    for r, row in enumerate(rows):
        for c, t in enumerate(row):
            page.insert_text((x[c] + 4, ys[r] + 14), t, fontsize=9)
    return ys[-1]


def article(path):
    doc = pymupdf.open()
    p = doc.new_page()                                                   # 1: a vector plot
    y = body(p, 72)
    plot(p, 100, y + 20, 400, y + 220)
    p.insert_text((72, y + 250), "Figure 1. Conversion versus temperature over the copper catalyst.", fontsize=8)
    body(p, y + 280)
    p = doc.new_page()                                                   # 2: a raster image
    y = body(p, 72)
    image(p, (100, y + 20, 400, y + 220))
    p.insert_text((72, y + 240), "Figure 2. Electron micrograph of the copper catalyst.", fontsize=8)
    body(p, y + 270)
    p = doc.new_page()                                                   # 3: a table
    y = body(p, 72)
    p.insert_text((72, y + 20), "Table 1. Catalytic results of the samples.", fontsize=8)
    y = grid(p, y + 30, [["Sample", "T (K)", "X (%)"], ["Cu", "500", "12.5"], ["CuZn", "520", "8.1"]])
    body(p, y + 30)
    p = doc.new_page()                                                   # 4-5: a table continued over two pages
    y = body(p, 72, 35)
    p.insert_text((72, y + 20), "Table 2. Results of every run.", fontsize=8)
    grid(p, y + 30, [["Run", "P (bar)", "Y (%)"], ["1", "10", "3.2"], ["2", "20", "4.4"], ["3", "30", "5.0"]])
    p = doc.new_page()
    y = grid(p, 60, [["Run", "P (bar)", "Y (%)"], ["4", "40", "5.9"], ["5", "50", "6.3"]])
    body(p, y + 30)
    p = doc.new_page()                                                   # 6-7: a figure, its caption on the next page
    y = body(p, 72, 8)
    plot(p, 100, y + 40, 400, y + 300)
    p = doc.new_page()
    p.insert_text((72, 70), "Figure 3. Selectivity to methanol versus time on stream.", fontsize=8)
    body(p, 100, 10)
    doc.save(path)


def si_file(path, pages):
    doc = pymupdf.open()
    for kind, caption in pages:
        p = doc.new_page()
        y = body(p, 72)
        if kind == "plot":
            plot(p, 100, y + 20, 400, y + 220)
            p.insert_text((72, y + 250), caption, fontsize=8)
        else:
            p.insert_text((72, y + 20), caption, fontsize=8)
            grid(p, y + 30, [["Element", "wt%", "Method"], ["Cu", "40", "ICP"], ["Zn", "20", "ICP"]])
        body(p, y + 300)
    doc.save(path)


@pytest.fixture()
def folder(tmp_path):
    article(tmp_path / "Paper.pdf")
    res = curate.start(tmp_path / "w", pdf=tmp_path / "Paper.pdf", repo=REPO)
    assert res["map"]["map"] == layout.SOURCE_MAP
    return tmp_path / "w"


def by_key(items):
    return {x["key"]: x for x in items}


def test_start_maps_figures_by_kind_and_tables_by_segment(folder):
    m = load_doc(folder / layout.SOURCE_MAP)
    assert m["format"] == docmap.FORMAT and [p["pages"] for p in m["pdfs"]] == [["1", "7"]]
    figs = by_key(m["figures"])
    assert set(figs) == {"fig1", "fig2", "fig3"}
    assert figs["fig1"]["kind"] == "vector" and figs["fig1"]["page"] == figs["fig1"]["caption_page"] == "1"
    assert figs["fig1"]["caption"] == "Figure 1. Conversion versus temperature over the copper catalyst."
    assert figs["fig1"]["caption_quotable"] is True
    x0, y0, x1, y1 = figs["fig1"]["region"]
    assert 0 < x0 < x1 < 1 and 0 < y0 < y1 < 1
    assert figs["fig2"]["kind"] == "raster" and figs["fig2"]["images"] == 1
    # drawn at the bottom of page 6, its caption opening page 7: both pages, the region on the page it is drawn on
    assert (figs["fig3"]["page"], figs["fig3"]["caption_page"], figs["fig3"]["pdf_page"]) == ("6", "7", 6)
    assert figs["fig3"]["kind"] == "vector" and figs["fig3"]["region"][1] > 0.2
    tabs = by_key(m["tables"])
    assert set(tabs) == {"tab1", "tab2"}
    assert tabs["tab1"]["mapped"] and len(tabs["tab1"]["segments"]) == 1
    seg = tabs["tab1"]["segments"][0]
    assert seg["header"] == ["Sample", "T (K)", "X (%)"] and seg["rows"] == 3
    assert (folder / seg["tsv"]).read_text().splitlines() == ["Sample\tT (K)\tX (%)", "Cu\t500\t12.5", "CuZn\t520\t8.1"]
    # a table continued over two pages keeps both segments, each with its own file
    segs = tabs["tab2"]["segments"]
    assert [(s["page"], s["continued"]) for s in segs] == [("4", False), ("5", True)]
    assert [s["tsv"] for s in segs] == [f"{layout.SOURCE_TABLES}/tab2.tsv", f"{layout.SOURCE_TABLES}/tab2-2.tsv"]
    assert "5\t50\t6.3" in (folder / segs[1]["tsv"]).read_text()
    assert "1\t10\t3.2" in (folder / segs[0]["tsv"]).read_text()
    md = (folder / layout.SOURCE_MAP_SUMMARY).read_text()
    assert "fig3 (Figure 3), drawn on p. 6, caption on p. 7, vector" in md and "tab2 (Table 2), p. 4, 2 segments" in md
    assert "document map" in (folder / "BRIEF.md").read_text()


def test_a_body_sentence_opening_with_a_label_never_takes_the_captions_place(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()                     # a body line wrapping to open with "Fig. 2." on the page before the figure
    y = body(p, 72, 6)
    p.insert_text((72, y), "Fig. 2. The conversion rises with the temperature over the whole range we tested.",
                  fontsize=10)
    p.insert_text((72, y + 14), "Table 1. The rates follow the same trend, as the next page shows in detail.",
                  fontsize=10)
    body(p, y + 28, 6)
    p = doc.new_page()
    y = body(p, 72)
    image(p, (100, y + 20, 400, y + 220))
    p.insert_text((72, y + 240), "Figure 2. Electron micrograph of the copper catalyst.", fontsize=8)
    p.insert_text((72, y + 270), "Table 1. Catalytic results of the samples.", fontsize=8)
    grid(p, y + 280, [["Sample", "T (K)", "X (%)"], ["Cu", "500", "12.5"]])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    m = load_doc(tmp_path / "w" / layout.SOURCE_MAP)
    assert [(f["key"], f["caption_page"], f["page"], f["kind"]) for f in m["figures"]] == [("fig2", "2", "2", "raster")]
    assert m["figures"][0]["caption"] == "Figure 2. Electron micrograph of the copper catalyst."
    assert [(t["key"], t["caption_page"], [s["page"] for s in t["segments"]]) for t in m["tables"]] == [
        ("tab1", "2", ["2"])]


def test_a_table_ending_mid_page_does_not_continue_onto_the_next_grid(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    y = body(p, 72)
    p.insert_text((72, y + 20), "Table 1. Catalytic results of the samples.", fontsize=8)
    y = grid(p, y + 30, [["Sample", "T (K)", "X (%)"], ["Cu", "500", "12.5"]])
    body(p, y + 30, 20)
    p = doc.new_page()                                      # a grid at the top that no caption names
    y = grid(p, 60, [["a", "b", "c"], ["1", "2", "3"]])
    body(p, y + 30)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    m = load_doc(tmp_path / "w" / layout.SOURCE_MAP)
    assert [(t["key"], [s["page"] for s in t["segments"]]) for t in m["tables"]] == [("tab1", ["1"])]


def test_captions_set_above_their_figures_take_the_figure_below(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 70), "Figure S1. X-ray diffraction patterns of the catalysts.", fontsize=8)
    plot(p, 100, 90, 400, 290)
    p.insert_text((72, 330), "Figure S2. Electron micrograph of the spent catalyst.", fontsize=8)
    image(p, (100, 350, 400, 550))
    body(p, 600, 6)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    figs = by_key(load_doc(tmp_path / "w" / layout.SOURCE_MAP)["figures"])
    assert figs["figS1"]["caption_at"] == "top" and figs["figS1"]["kind"] == "vector"
    assert figs["figS2"]["kind"] == "raster" and figs["figS2"]["region"][1] > figs["figS1"]["region"][3]


def mapped(tmp_path, doc):
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    return by_key(load_doc(tmp_path / "w" / layout.SOURCE_MAP)["figures"])


def head(page):
    """A running head and its rule, inside the page's margin band's edge, as many journals print it."""
    w, h = page.rect.width, page.rect.height
    page.insert_text((60, 0.055 * h), "Journal of Examples", fontsize=7)
    page.draw_line((60, 0.063 * h), (w - 60, 0.063 * h))


def test_a_running_heads_rule_is_never_a_figure_nor_part_of_one(tmp_path):
    doc = pymupdf.open()
    for k in (1, 2, 3):
        p = doc.new_page()
        head(p)
        image(p, (330, 60, 530, 260))                            # in the right column
        p.insert_text((330, 275), f"Figure {k}. A micrograph.", fontsize=8)
        for i in range(30):
            p.insert_text((60, 90 + 14 * i), BODY[:45], fontsize=10)
    figs = mapped(tmp_path, doc)
    w, h = 595, 842
    for f in figs.values():
        x0, y0, x1, y1 = f["region"]
        assert f["kind"] == "raster" and abs(x0 * w - 330) < 8 and abs(x1 * w - 530) < 8
        assert abs(y0 * h - 60) < 8 and abs(y1 * h - 260) < 8


def test_a_figure_beside_its_caption_is_found(tmp_path):
    doc = pymupdf.open()
    for k in (1, 2):
        p = doc.new_page()
        head(p)
        image(p, (220, 80, 440, 300))
        p.insert_text((60, 95), f"Fig. {k}. Side caption.", fontsize=8)      # in the margin, level with the figure's top
        p.draw_rect(pymupdf.Rect(490, 785, 530, 795), fill=(0.5, 0.5, 0.5))      # a badge at the foot
        body(p, 340, 20)
    figs = mapped(tmp_path, doc)
    assert [f["kind"] for f in figs.values()] == ["raster", "raster"]
    assert all(f["region"][1] < 0.11 and f["region"][3] > 0.35 and f["region"][3] < 0.4 for f in figs.values())


def test_a_label_set_apart_and_a_framed_page_do_not_hide_a_figure(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.draw_rect(pymupdf.Rect(25, 60, 560, 780))                   # a frame around the page
    image(p, (200, 80, 400, 280))
    p.insert_text((60, 300), "Fig. 1", fontsize=8)                # the label is a piece of its own, left of the figure
    p.insert_text((88, 300), "The reactor and the parts that it was built from, as they were put together.", fontsize=8)
    body(p, 340, 20)
    f = mapped(tmp_path, doc)["fig1"]
    assert f["kind"] == "raster" and f["region"][0] > 0.3 and f["region"][2] < 0.7


def test_two_figures_side_by_side_keep_their_own_columns(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    image(p, (60, 80, 280, 240))
    image(p, (320, 80, 540, 200))
    p.insert_text((60, 255), "Figure 1. The fresh catalyst.", fontsize=8)
    p.insert_text((320, 215), "Figure 2. The spent catalyst.", fontsize=8)
    body(p, 300, 20)
    figs = mapped(tmp_path, doc)
    assert figs["fig1"]["region"][2] < 0.5 < figs["fig2"]["region"][0]
    assert figs["fig1"]["images"] == figs["fig2"]["images"] == 1


@pytest.mark.parametrize("header, factor", [
    ("i0 (×10⁻⁵ mA cm⁻²)", 1e-5), ("i0 (*10-5 mA/cm2)", 1e-5), ("j / 10⁻³ A cm⁻²", 1e-3), ("D (10−15 cm2 s-1)", 1e-15),
    ("Rate [×10^4 mol/g/h]", 1e4),                                       # with the unit: the unit is scaled
    ("k × 10³ (s⁻¹)", 1e-3), ("Kp × 10⁵", 1e-5), ("σ2×103 (Å2)", 1e-3),  # beside the quantity: the cell is q × 10^k
    ("T (K)", None), ("(105 °C)", None), ("x (10-20 nm)", None), ("(10 mM)", None), ("H2 × 10 (mL)", None)])
def test_a_column_header_power_of_ten_gives_the_factor_its_cells_need(header, factor):
    assert docmap.column_factor(header) == (pytest.approx(factor) if factor else None)


def test_a_table_column_printed_with_a_power_of_ten_is_listed_with_its_factor(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    y = body(p, 72)
    p.insert_text((72, y + 20), "Table 1. Kinetic results of the samples.", fontsize=8)
    grid(p, y + 30, [["Sample", "i0 (x10-5 mA/cm2)", "k x 10-3 (s-1)"], ["Cu", "3.2", "4.1"], ["CuZn", "1.7", "2.5"]])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    seg = load_doc(tmp_path / "w" / layout.SOURCE_MAP)["tables"][0]["segments"][0]
    assert [(c["column"], c["factor"]) for c in seg["column_factors"]] == [(1, pytest.approx(1e-5)),
                                                                           (2, pytest.approx(1e3))]
    assert (tmp_path / "w" / seg["tsv"]).read_text().splitlines()[1] == "Cu\t3.2\t4.1"   # the cells stay as printed
    md = (tmp_path / "w" / layout.SOURCE_MAP_SUMMARY).read_text()
    assert "'i0 (x10-5 mA/cm2)' prints a power of ten: the quantity is the printed cell x 1e-05" in md


def test_a_caption_with_nothing_drawn_is_listed_unmapped(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    y = body(p, 72, 10)
    p.insert_text((72, y + 20), "Figure 1. A scheme the map cannot place.", fontsize=8)
    p.insert_text((72, y + 40), "Table 1. A table without ruling.", fontsize=8)
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    m = load_doc(tmp_path / "w" / layout.SOURCE_MAP)
    f = m["figures"][0]
    assert (f["kind"], f["region"], f["page"], f["caption_page"]) == ("unmapped", None, "1", "1") and f["note"]
    t = m["tables"][0]
    assert (t["key"], t["mapped"], t["segments"], t["page"]) == ("tab1", False, [], "1")
    assert "no grid found" in (tmp_path / "w" / layout.SOURCE_MAP_SUMMARY).read_text()


def scanned_page(doc):
    """A photographed page: one image over the whole page, its text an invisible OCR layer (render mode 3)."""
    p = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 50), 0)
    pix.clear_with(230)
    p.insert_image(p.rect, pixmap=pix, keep_proportion=False)
    return p


def ocr(page, x, y, text, size=10):
    page.insert_text((x, y), text, fontsize=size, render_mode=3)


def test_a_figure_on_a_scanned_page_is_the_space_between_the_text_above_and_its_caption(tmp_path):
    doc = pymupdf.open()
    p = scanned_page(doc)                  # two columns; the right one runs a little past the middle
    for i in range(30):                    # the left column fills the page
        ocr(p, 40, 60 + 14 * i, BODY[:60] if i % 2 == 0 else BODY[60:120])
    for i in range(6):                     # the right column: text, then a figure, then its caption
        ocr(p, 320, 60 + 14 * i, BODY[:48] if i % 2 == 0 else BODY[48:96])
    ocr(p, 330, 420, "Figure 1. Conversion versus pressure.", size=8)
    ocr(p, 330, 380, "500 atm")         # the figure's own short text
    p = scanned_page(doc)                  # a caption across the middle: a figure set across the columns
    for i in range(4):
        ocr(p, 40, 60 + 14 * i, BODY[:90] if i % 2 == 0 else BODY[90:])
    ocr(p, 220, 400, "Figure 2. Battery of reaction chambers.", size=8)
    for i in range(4):
        ocr(p, 40, 430 + 14 * i, BODY[:90] if i % 2 == 0 else BODY[90:])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    figs = by_key(load_doc(tmp_path / "w" / layout.SOURCE_MAP)["figures"])
    f1, f2 = figs["fig1"], figs["fig2"]
    assert (f1["kind"], f1["scanned"], f1["page"]) == ("raster", True, "1")
    x0, y0, x1, y1 = f1["region"]
    h = doc[0].rect.height
    assert (x0, x1) == (0.5, 1.0)                                        # the caption's column
    assert abs(y0 - (60 + 14 * 5 + 3) / h) < 0.02                        # below the right column's last line, not
    assert abs(y1 - (420 - 8) / h) < 0.02                                # the left column's that runs past the middle
    assert f2["kind"] == "raster" and f2["region"][0] == 0.0 and f2["region"][2] == 1.0
    assert f2["region"][1] < 120 / h


def test_a_table_on_a_scanned_page_is_rebuilt_from_its_ocr_layer(tmp_path):
    doc = pymupdf.open()
    p = scanned_page(doc)
    for i in range(4):
        ocr(p, 40, 60 + 14 * i, BODY[:90] if i % 2 == 0 else BODY[90:])
    ocr(p, 120, 140, "Table II. Methanol Produced over the Catalysts", size=8)   # numbered as older papers do
    for x, t in [(60, "Catalyst"), (200, "Volume"), (300, "Methanol"), (400, "Conversion")]:
        ocr(p, x, 160, t, size=7)
    for x, t in [(70, "(1)"), (205, "(2)"), (310, "(3)"), (410, "(4)")]:      # the column numbers under the header
        ocr(p, x, 170, t, size=7)
    for x, t in [(200, "Cc."), (300, "G./hr."), (400, "%")]:
        ocr(p, x, 180, t, size=7)
    for k, (cat, vol, meoh, conv) in enumerate([("Zinc oxide", "250", "87", "8.2"), ("Basic zinc", "", "", ""),
                                                ("chromate", "250", "137.5", "7.4")]):
        y = 192 + 10 * k
        for x, t in [(60, cat), (205, vol), (305, meoh), (410, conv)]:
            if t:
                ocr(p, x, y, t, size=7)
    ocr(p, 60, 230, "Kp [X 10-]", size=7)                 # a power of ten whose exponent the OCR lost
    for x, t in [(205, "60.6"), (305, "17.8"), (410, "6.62")]:
        ocr(p, x, 230, t, size=7)
    for i in range(3):                                      # the body text again
        ocr(p, 40, 270 + 14 * i, BODY[:90] if i % 2 == 0 else BODY[90:])
    doc.save(tmp_path / "p.pdf")
    curate.start(tmp_path / "w", pdf=tmp_path / "p.pdf", repo=REPO)
    t = load_doc(tmp_path / "w" / layout.SOURCE_MAP)["tables"][0]
    assert (t["key"], t["label"]) == ("tab2", "Table II")
    seg = t["segments"][0]
    assert seg["ocr"] is True and "page image" in seg["note"]
    rows = [line.split("\t") for line in (tmp_path / "w" / seg["tsv"]).read_text().splitlines()]
    assert rows[0] == ["Catalyst (1)", "Volume (2) Cc.", "Methanol (3) G./hr.", "Conversion (4) %"]
    assert rows[1] == ["Zinc oxide", "250", "87", "8.2"]
    assert rows[2] == ["Basic zinc chromate", "250", "137.5", "7.4"]   # a label over two lines is one row
    assert seg["powers_unread"] == [{"row": 3, "header": "Kp [X 10-]"}]
    md = (tmp_path / "w" / layout.SOURCE_MAP_SUMMARY).read_text()
    assert "exponent the text does not hold: read it on the page image" in md and "OCR text of a scanned page" in md


@pytest.mark.parametrize("line, key", [("Table II\u2014Comparative Hourly Production", "tab2"),
                                       ("TABLE IV. Life of the catalysts", "tab4"), ("Table 3\u2013Rates", "tab3"),
                                       ("Figure 5\u2014Approximate Rates of Pressure Drop", "fig5"),
                                       ("Table I gives the results", None), ("Table Illustrated", None)])
def test_a_caption_numbered_in_roman_numerals_or_set_off_by_a_dash_is_read(line, key):
    lines = [{"text": line, "box": (72, 100, 400, 110), "size": 10.0, "bold": False, "block": line}]
    got = docmap._captions(lines, 10.0, False)
    assert [c["id"] for c in got] == ([key] if key else [])


@pytest.mark.parametrize("text, ids", [("p. 4, Table II", {"tab2"}), ("Tables III and IV", {"tab3", "tab4"}),
                                       ("Figure XIV", {"fig14"}), ("Table I gives", {"tab1"}), ("Table Is", set())])
def test_a_figure_or_table_numbered_in_roman_numerals_is_named_by_its_number(text, ids):
    assert docmap.refs(text) == ids


def test_a_row_header_with_a_power_of_ten_is_listed_with_its_factor():
    got = docmap._factors([["", "300 C", "350 C"], ["Kp × 10⁵", "1.93", "5.61"], ["Kp [X 10·]", "60.6", "17.8"]])
    assert got["row_factors"] == [{"row": 1, "header": "Kp × 10⁵", "factor": pytest.approx(1e-5)}]
    assert got["powers_unread"] == [{"row": 2, "header": "Kp [X 10·]"}] and "column_factors" not in got


def test_every_si_file_is_mapped_by_its_recorded_identity(folder, tmp_path, capsys):
    side = tmp_path / "files"
    side.mkdir()
    si_file(side / "supporting.pdf", [("plot", "Figure S1. X-ray diffraction patterns."),
                                      ("table", "Table S1. Composition of the catalysts.")])
    si_file(side / "extra-data.pdf", [("plot", "Figure S1. Raman spectra of the spent catalysts.")])
    files = _si_pages().append(folder / "work/texts/paper.txt", [side / "supporting.pdf", side / "extra-data.pdf"])
    (folder / layout.SOURCE_SI).write_text(json.dumps({"files": files}))
    res = docmap.write(folder)
    assert res["pdfs"] == 3 and res["not_mapped"] == []
    m = load_doc(folder / layout.SOURCE_MAP)
    assert [(p["role"], p["file"], p["pages"]) for p in m["pdfs"]][1:] == [
        ("supporting_information", "supporting.pdf", ["S1", "S2"]),
        ("supporting_information", "extra-data.pdf", ["S3", "S3"])]
    figs = by_key(m["figures"])
    # both files print Figure S1: neither replaces the other, each keyed by its caption page
    assert {"figS1@S1", "figS1@S3"} <= set(figs)
    assert figs["figS1@S1"]["caption"] == "Figure S1. X-ray diffraction patterns." and figs["figS1@S1"]["pdf_page"] == 1
    assert figs["figS1@S3"]["caption_page"] == "S3" and figs["figS1@S3"]["pdf_page"] == 1
    assert figs["figS1@S3"]["caption_quotable"] is True
    assert by_key(m["tables"])["tabS1"]["segments"][0]["page"] == "S2"
    # moved and renamed: found again by its sha256 among the files given, never by its name
    shutil.move(side / "extra-data.pdf", tmp_path / "renamed.pdf")
    assert docmap.write(folder)["not_mapped"][0]["file"] == "extra-data.pdf"
    capsys.readouterr()
    assert main(["source", "map", str(folder), "--si", str(tmp_path / "renamed.pdf")]) in (0, None)
    out = json.loads(capsys.readouterr().out)
    assert out["pdfs"] == 3 and out["not_mapped"] == []
    # a file given that the page texts do not hold is not mapped, and says why
    si_file(tmp_path / "other.pdf", [("plot", "Figure S9. Not appended.")])
    left = docmap.write(folder, [tmp_path / "renamed.pdf", tmp_path / "other.pdf"])["not_mapped"]
    assert [x["file"] for x in left] == ["other.pdf"] and "append it" in left[0]["reason"]


def test_start_without_pymupdf_writes_the_folder_without_a_map(tmp_path, monkeypatch):
    (tmp_path / "paper.txt").write_text("[page 1]\nSome text of the paper, long enough.\n", encoding="utf-8")
    article(tmp_path / "Paper.pdf")
    monkeypatch.setattr(docmap, "available", lambda: False)
    res = curate.start(tmp_path / "w", pdf=tmp_path / "Paper.pdf", text=tmp_path / "paper.txt", repo=REPO)
    assert res["map"] is None and not (tmp_path / "w" / layout.SOURCE_MAP).exists()
    assert any("no document map" in n for n in res["notes"])
    # with PyMuPDF the PDF is mapped, saying that the page texts given as text were not read from it
    monkeypatch.undo()
    docmap.write(tmp_path / "w")
    m = load_doc(tmp_path / "w" / layout.SOURCE_MAP)
    assert m["pdfs"][0]["page_texts_from"] == "not_checked"
    assert "were not read from this PDF" in (tmp_path / "w" / layout.SOURCE_MAP_SUMMARY).read_text()


def test_a_list_of_figures_at_the_front_is_not_taken_for_the_captions(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    for k in range(1, 7):
        p.insert_text((60, 80 + 20 * k), f"Figure {k}. A micrograph of sample {k}. ........ {k + 1}", fontsize=10)
    for k in range(1, 7):
        p = doc.new_page()
        image(p, (150, 80, 450, 330))
        p.insert_text((150, 350), f"Figure {k}. A micrograph of sample {k}.", fontsize=10)
        body(p, 420, 12)
    figs = mapped(tmp_path, doc)
    assert [figs[f"fig{k}"]["pdf_page"] for k in range(1, 7)] == [2, 3, 4, 5, 6, 7]
    assert all(f["kind"] == "raster" for f in figs.values())


def test_a_label_in_a_font_of_its_own_opens_a_caption_and_a_sentence_does_not(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    image(p, (150, 80, 450, 330))
    p.insert_text((150, 350), "Fig. 1", fontsize=10, fontname="tiro")     # another font, no bold flag, no full stop
    p.insert_text((178, 350), "Decomposition of the electrodes over time", fontsize=10, fontname="helv")
    p.insert_text((72, 420), "Fig. 2 shows that the electrodes decompose while the current is drawn from them all", fontsize=10)
    body(p, 434, 14)
    figs = mapped(tmp_path, doc)
    assert set(figs) == {"fig1"} and figs["fig1"]["kind"] == "raster"


def test_a_figure_of_small_pieces_is_found_whole_with_its_labels(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    for i in range(4):
        image(p, (150 + 60 * i, 120, 178 + 60 * i, 148))          # icons, each too small to be a picture
        image(p, (150 + 60 * i, 170, 178 + 60 * i, 198))
    p.insert_text((120, 160), "Step", fontsize=8)
    p.insert_text((60, 230), "Figure 1. The steps of the synthesis.", fontsize=8)
    body(p, 270, 20)
    f = mapped(tmp_path, doc)["fig1"]
    x0, y0, x1, y1 = f["region"]
    assert x0 * 595 <= 121 and x1 * 595 >= 357 and y0 * 842 <= 121 and 197 <= y1 * 842 < 222


def test_a_picture_across_a_page_break_goes_only_to_a_caption_at_the_break(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()                                            # 1: a figure whose plain caption opens page 2
    body(p, 72, 10)
    image(p, (150, 500, 450, 760))
    p = doc.new_page()
    p.insert_text((72, 80), "Figure 1. Drawn on the page before.", fontsize=10)
    y = body(p, 110, 10)
    p.insert_text((72, y + 20), "Figure 2. Nothing is drawn for it.", fontsize=8)
    body(p, y + 50, 10)
    p = doc.new_page()                                            # 3: a scheme no caption names
    image(p, (150, 60, 450, 260))
    body(p, 300, 10)
    figs = mapped(tmp_path, doc)
    assert (figs["fig1"]["pdf_page"], figs["fig1"]["kind"]) == (1, "raster")
    assert figs["fig2"]["kind"] == "unmapped" and figs["fig2"]["region"] is None


@pytest.mark.parametrize("strips", [1, 5])
def test_a_scan_with_margins_or_in_strips_is_no_picture(tmp_path, strips):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 50), 0)
    pix.clear_with(230)
    doc = pymupdf.open()
    for k in (1, 2):
        p = doc.new_page()
        top, tall = 30, 780 / strips
        for i in range(strips):
            p.insert_image(pymupdf.Rect(25, top + i * tall, 570, top + (i + 1) * tall), pixmap=pix, keep_proportion=False)
        for i in range(6):
            ocr(p, 40, 60 + 14 * i, BODY[:90])
        ocr(p, 200, 420, f"Figure {k}. Conversion versus pressure.", size=8)
        for i in range(12):
            ocr(p, 40, 460 + 14 * i, BODY[:90])
    figs = mapped(tmp_path, doc)
    assert [(f["pdf_page"], f.get("scanned")) for f in figs.values()] == [(1, True), (2, True)]
    assert all(f["region"][3] < 0.55 for f in figs.values())


def test_the_whole_caption_comes_from_the_pages_text(tmp_path):
    d = tmp_path / docmap.layout.SOURCE_TEXTS
    d.mkdir(parents=True)
    (d / "a.txt").write_text("[page 1]\nFig. 2 shows it.\n\n[page 2]\nFig. 2 | Rates of the cata-\nlysts. a Cu-300 and b Cu-200 at\n20 °C.\n"
                             "Fig. 3 | Other. a Ni.\n\n[page 3]\nmore\n", encoding="utf-8")
    fig = {"caption": "Fig. 2 | Rates of the", "caption_page": "2"}
    assert docmap.caption_text(tmp_path, fig) == "Fig. 2 | Rates of the catalysts. a Cu-300 and b Cu-200 at 20 °C."
    assert docmap.caption_text(tmp_path, {**fig, "caption_page": "9"}) == fig["caption"]
    assert docmap.caption_text(tmp_path, {"caption": "", "page": "2"}) == ""


def test_a_caption_starts_at_its_own_label_and_ends_before_the_next(tmp_path):
    (tmp_path / "work/texts").mkdir(parents=True)
    page = tmp_path / "work/texts/p.txt"

    def text(body, caption):
        page.write_text(f"[page 2]\n{body}\n", encoding="utf-8")
        return docmap.caption_text(tmp_path, {"caption": caption, "caption_page": "2"})
    assert text("As in (Fig. 21) and Fig. 2, body.\nFig. 2\nRates of as-\nprepared NiFe-\nlayered cata-\nlysts.", "Fig. 2") == \
        "Fig. 2 Rates of as-prepared NiFe-layered catalysts."
    for nxt in ("Fig. 3 Other title", "Figure 3\nOther", "Scheme 1. Other", "Supp. Fig. 3. Other", "Table II. Other", "Extended Data Fig. 3 | Other"):
        assert text(f"Fig. 2. Rates. a, Cu.\n{nxt}", "Fig. 2. Rates.") == "Fig. 2. Rates. a, Cu."
    for word in ("same as in", "compared with", "(same as", "as shown,"):
        assert text(f"Fig. 2. Rates. a, {word}\nFig. 1. b, Cu-300.", "Fig. 2. Rates.").endswith("b, Cu-300."), word
