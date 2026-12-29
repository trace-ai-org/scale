"""The original pictures of a source kept as files (tools/figurestore.py): pages drawn here, no model."""

import json

import pytest

fitz = pytest.importorskip("pymupdf")

from scale import docmap, figurestore  # noqa: E402
from scale.util import ScaleError  # noqa: E402

PROSE = "The rate was measured again after the cell had been left to settle overnight."


def plot(p, x0, y0, x1, y1, n=30):
    p.draw_rect(fitz.Rect(x0, y0, x1, y1), color=(0, 0, 0), width=1)
    p.draw_polyline([(x0 + (x1 - x0) * i / n, y1 - (y1 - y0) * (i / n) ** 2) for i in range(n + 1)], color=(0.8, 0, 0), width=1.2)
    for i in range(5):
        p.insert_text((x0 - 14, y1 - (y1 - y0) * i / 4 + 3), str(10 * i), fontsize=7)


def text(p, y, n=8, x=50):
    for i in range(n):
        p.insert_text((x, y + 12 * i), PROSE, fontsize=10)


def photo(p, rect, tone=90):
    pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40))
    pm.set_rect(pm.irect, (tone, 120, 200))
    pm.set_rect(fitz.IRect(10, 10, 30, 30), (240, 200, tone))
    p.insert_image(fitz.Rect(rect), pixmap=pm)


@pytest.fixture
def folder(tmp_path):
    doc = fitz.open()
    for k in range(4):
        p = doc.new_page(width=600, height=800)
        p.draw_line((50, 48), (550, 48), width=1)                 # the running head's rule, on every page
        p.insert_text((50, 40), "A running head", fontsize=8)
        if k == 0:
            text(p, 100, 30)
            photo(p, (350, 560, 520, 680))                        # a scheme with no caption of its own
        elif k == 1:
            plot(p, 100, 80, 400, 300)
            p.insert_text((50, 330), "Figure 1. Rate against time.", fontsize=8)
            text(p, 370, 25)
        elif k == 2:
            photo(p, (80, 80, 260, 200))
            photo(p, (300, 80, 480, 200), 30)
            p.insert_text((50, 225), "Figure 2. Two micrographs.", fontsize=8)
            text(p, 260, 20)
        else:
            text(p, 80, 20)
            p.insert_text((50, 500), "Figure 3. Nothing is drawn for this one.", fontsize=8)
            text(p, 540, 10)
    (tmp_path / "pdfs").mkdir()
    doc.save(str(tmp_path / "pdfs" / "paper.pdf"))
    (tmp_path / "source.json").write_text(json.dumps({"slug": "paper"}))
    docmap.write(tmp_path)
    return tmp_path


def test_every_picture_is_kept_and_a_missing_one_is_a_problem(folder):
    r = figurestore.save(folder)
    by = {f["key"]: f for f in r["figures"]}
    assert set(by) == {"pic1", "fig1", "fig2"}
    assert by["pic1"]["page"] == "1" and by["pic1"]["label"] is None
    assert all(f["same"] and not f["text_outside"] and not f["cut_words"] for f in by.values())
    x0, y0, x1, y1 = by["fig2"]["region"]                         # both micrographs
    assert x0 < 80 / 600 + 0.01 and x1 > 480 / 600 - 0.01 and y1 < 225 / 800
    assert len(r["problems"]) == 1 and r["problems"][0].startswith("fig3")


def test_a_kept_file_holds_the_drawing_and_none_of_the_page(folder):
    figurestore.save(folder)
    with fitz.open(str(folder / "work" / "facts" / "figures" / "fig1.pdf")) as doc:
        p = doc[0]
        words = " ".join(w[4] for w in p.get_text("words", clip=fitz.INFINITE_RECT()))
        assert words.split() and set(words.split()) <= {"0", "10", "20", "30", "40"}      # the ticks, whole
        assert not doc.metadata.get("title") and not p.get_links()
        curve = max(p.get_drawings(), key=lambda d: len(d["items"]))
        assert len(curve["items"]) == 30                          # still a curve, not pixels
    raw = (folder / "work" / "facts" / "figures" / "fig2.pdf").read_bytes()
    assert b"overnight" not in raw


def test_the_check_sees_a_file_that_is_not_the_picture(folder):
    figurestore.save(folder)
    d = folder / "work" / "facts" / "figures"
    with fitz.open(str(folder / "pdfs" / "paper.pdf")) as doc:
        box = fitz.Rect(98, 78, 402, 302)
        page = doc[1]
        good = figurestore.cut(fitz, doc, 1, box, d / "x.pdf")
        page.draw_rect(fitz.Rect(150, 100, 200, 150), fill=(0, 0, 0))
        assert good["same"] and not figurestore.checked(fitz, page, box, d / "x.pdf")["same"]


def test_the_map_is_put_right_and_can_be_again(folder):
    m = json.loads((folder / "work" / "doc_map.json").read_text())
    f1 = next(f for f in m["figures"] if f["key"] == "fig1")
    f1.update(region=[0.08, 0.05, 0.9, 0.06], pdf_page=1, page="1")        # a rule taken for the figure
    (folder / "work" / "doc_map.json").write_text(json.dumps(m))
    kept = figurestore.keep(folder)
    m = json.loads((folder / "work" / "doc_map.json").read_text())
    f1 = next(f for f in m["figures"] if f["key"] == "fig1")
    assert f1["pdf_page"] == 2 and f1["kind"] == "vector" and f1["region"][3] - f1["region"][1] > 0.25
    assert [f["key"] for f in m["figures"] if f.get("unnamed")] == ["pic1"]
    again = figurestore.keep(folder)
    assert [f["key"] for f in again["kept"]] == [f["key"] for f in kept["kept"]] and again["problems"] == kept["problems"]


def test_a_folder_without_a_pdf_keeps_nothing(tmp_path):
    (tmp_path / "source.json").write_text(json.dumps({"slug": "x"}))
    assert figurestore.keep(tmp_path) is None


def test_a_figure_of_small_pieces_is_one_picture(tmp_path):
    doc = fitz.open()
    p = doc.new_page(width=600, height=800)
    for i in range(4):
        for j in range(3):
            photo(p, (100 + 45 * i, 90 + 45 * j, 118 + 45 * i, 108 + 45 * j))
    p.insert_text((50, 250), "Figure 1. How the parts fit together.", fontsize=8)
    text(p, 290, 25)
    photo(p, (400, 700, 412, 712))                                # a lone mark
    (tmp_path / "pdfs").mkdir()
    doc.save(str(tmp_path / "pdfs" / "paper.pdf"))
    (tmp_path / "source.json").write_text(json.dumps({"slug": "paper"}))
    docmap.write(tmp_path)
    r = figurestore.save(tmp_path)
    assert [f["key"] for f in r["figures"]] == ["fig1"] and not r["problems"]
    x0, y0, x1, y1 = r["figures"][0]["region"]
    assert x0 < 0.17 and x1 > 0.42 and y0 < 0.12 and y1 > 0.24
    assert [x["why"] for x in r["left_out"]] == ["a small mark"]


def test_an_axis_title_drawn_as_shapes_is_kept_with_its_plot(tmp_path):
    doc = fitz.open()
    p = doc.new_page(width=600, height=800)
    plot(p, 130, 80, 400, 300)
    for k in range(5):                                             # letters as outlines, left of the ticks
        p.draw_polyline([(98, 150 + 14 * k), (108, 153 + 14 * k), (98, 158 + 14 * k)], color=(0, 0, 0))
    p.insert_text((50, 330), "Figure 1. Rate against time.", fontsize=8)
    text(p, 370, 25)
    (tmp_path / "pdfs").mkdir()
    doc.save(str(tmp_path / "pdfs" / "paper.pdf"))
    (tmp_path / "source.json").write_text(json.dumps({"slug": "paper"}))
    docmap.write(tmp_path)
    r = figurestore.save(tmp_path)
    assert [f["key"] for f in r["figures"]] == ["fig1"] and r["figures"][0]["region"][0] * 600 <= 98 and not r["left_out"]


def test_only_the_wanted_pictures_stay_and_the_others_are_listed(folder):
    r = figurestore.save(folder)
    x0, y0, x1, y1 = next(f["region"] for f in r["figures"] if f["key"] == "fig2")
    left = [x0, y0, (x0 + x1) / 2, y1]
    got = figurestore.only(folder, [{"key": "fig2", "name": "p1", "panel": "a", "region": left, "why": "a micrograph"}],
                           [{"key": "fig1", "panel": "", "why": "its points are recorded"}])
    d = folder / "work" / "facts" / "figures"
    assert [p.name for p in d.glob("*.pdf")] == [got["kept"][0]["file"]] and got["kept"][0]["panel"] == "a"
    assert got["dropped"][0]["key"] == "fig1" and got["bytes"] == sum(p.stat().st_size for p in d.glob("*.pdf"))
    assert [p.split(" ")[0] for p in got["problems"]] == ["fig3"]
    with fitz.open(str(d / got["kept"][0]["file"])) as doc:
        assert abs(doc[0].rect.width / 600 - (left[2] - left[0])) < 0.02 and PROSE[:20] not in doc[0].get_text()


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_what_a_crop_box_hides_is_not_in_the_kept_file(tmp_path, turn):
    doc = fitz.open()
    p = doc.new_page(width=600, height=800)
    p.insert_text((20, 30), "HIDDEN in the margin", fontsize=10)
    p.insert_text((60, 90), PROSE, fontsize=10)
    photo(p, (200, 300, 400, 500))
    p.insert_text((210, 320), "inside", fontsize=10)
    p.set_cropbox(fitz.Rect(40, 50, 560, 760))
    p.set_rotation(turn)
    box = (fitz.Rect(200, 300, 400, 500) - (40, 50, 40, 50)) * p.rotation_matrix
    r = figurestore.cut(fitz, doc, 0, box.normalize(), tmp_path / "x.pdf")
    assert r["same"] and r["text_outside"] == 0 and r["words"] == 1
    with fitz.open(str(tmp_path / "x.pdf")) as kept:
        q = kept[0]
        assert q.rotation == turn and abs(q.rect.width - 204) < 2 and abs(q.rect.height - 204) < 2
        q.set_rotation(0)
        q.set_cropbox(q.mediabox)
        assert q.get_text().split() == ["inside"]


def test_a_part_is_cut_from_its_own_pdf_and_one_not_mapped_is_a_problem(folder, monkeypatch):
    figurestore.save(folder)
    m = json.loads((folder / "work" / "doc_map.json").read_text())
    own, blank = docmap.pdfs_of(folder)[0], folder / "blank.pdf"
    with fitz.open() as doc:
        for _ in range(4):
            doc.new_page(width=600, height=800)
        doc.save(str(blank))
    monkeypatch.setattr(docmap, "pdfs_of", lambda f: ([{"file": "blank.pdf", "path": blank}, *own], []))      # listed first, not in the map
    m["not_mapped"] = [{"file": "blank.pdf", "reason": "its pages do not match"}]
    (folder / "work" / "doc_map.json").write_text(json.dumps(m))
    r = figurestore.save(folder)
    assert any(p.startswith("blank.pdf: not mapped") for p in r["problems"])
    region = next(f["region"] for f in r["figures"] if f["key"] == "fig2")
    got = figurestore.only(folder, [{"key": "fig2", "name": "p1", "region": region, "why": "a micrograph"}], [])
    with fitz.open(str(folder / "work" / "facts" / "figures" / got["kept"][0]["file"])) as doc:
        assert len(doc[0].get_images()) == 2


def test_a_second_run_leaves_no_file_of_the_first(folder):
    d = folder / "work" / "facts" / "figures"
    region = next(f["region"] for f in figurestore.save(folder)["figures"] if f["key"] == "fig2")
    part = {"key": "fig2", "name": "p1", "region": region, "why": "a micrograph"}
    figurestore.only(folder, [part], [])
    with pytest.raises(ScaleError, match="run save again"):
        figurestore.only(folder, [{"key": "fig2", "why": "x"}], [])
    r = figurestore.save(folder)
    assert {p.name for p in d.glob("*.pdf")} == {f["file"] for f in r["figures"]}
    with pytest.raises(ScaleError, match="two parts"):
        figurestore.only(folder, [part, part], [])
