"""Whose value is it (tools/factplace.py)."""
import pytest

from scale.factplace import (Homes, a_condition, at_quantity, bare, beside_the_value, named_in, other_quantity, printed_beside,
                             printed_label, relative, said_kind, words)

P = "ex:p/"


def homes():
    nodes = {P + i: {"label": lab, "props": {"name": name, **more}} for i, lab, name, more in [
        ("catalyst/a", "Catalyst", "Co/Co-Por", {}), ("catalyst/b", "Catalyst", "CoTMAP", {}),
        ("catalyst/flat", "Catalyst", "Cu(flat)", {}), ("catalyst/cubes", "Catalyst", "Cu(cubes)", {}),
        ("char/xps", "Characterization", "XPS of Co/Co-Por", {"technique": "xps"}),
        ("test/flat", "CatalyticTest", "CO2RR on Cu(flat) at -1.1 V vs RHE", {"test_kind": "electro"}),
        ("test/cubes", "CatalyticTest", "CO2RR on Cu(cubes) at -1.1 V vs RHE", {"test_kind": "electro"}),
        ("material/sio2", "Material", "SiO2", {}), ("cell/h", "ElectrochemicalCell", "H-cell", {})]}
    links = [("CHARACTERIZES", P + "char/xps", P + "catalyst/a"), ("USES_CATALYST", P + "test/flat", P + "catalyst/flat"),
             ("USES_CATALYST", P + "test/cubes", P + "catalyst/cubes")]
    h = Homes(nodes, links, ["CoTSPP | cobalt porphyrin complex | 1.1", "RHE | reference electrode scale | 1.2"],
              lambda i: i[len(P):], {"CHARACTERIZES": {"to": ["Catalyst"]}, "USES_CATALYST": {"to": ["Catalyst"]}})
    h.kept = {"CatalyticTest": ("test_kind",)}
    h.spelled = {words("CoTSPP"): "CoTSPP"}
    return h


def fact(subject, statement="x", context="", **more):
    return {"subject": subject, "statement": statement, "context": context, "type": "result", **more}


def test_names_are_found_whole():
    names = {bare("Co/Co-Por"), bare("CoTMAP"), bare("Cu"), bare("Cu(cubes) electrode")}
    assert named_in("Cu(cubes) and Co/Co–Por", names) == [("cu", "cubes"), ("co", "co", "por")]
    assert named_in("Cu₂O", names) == []


def test_a_value_of_its_own_sample_stays():
    h = homes()
    assert h.home(P + "char/xps", fact("Co/Co-Por")) == P + "char/xps"
    assert h.home(P + "char/xps", fact("the catalysts")) == P + "char/xps"
    assert h.home(P + "char/xps", fact("Co/Co-Por and CoTMAP")) == P + "char/xps"
    assert h.lines == []


def test_a_sample_without_a_record_gets_one_like_it_once():
    h = homes()
    new = h.home(P + "char/xps", fact("CoTMAP"))
    assert new == P + "char/xps-of-cotmap" and h.nodes[new]["props"] == {"technique": "xps", "name": "XPS of CoTMAP"}
    assert "L CHARACTERIZES char/xps-of-cotmap catalyst/b @{at}" in h.lines
    assert h.home(P + "char/xps", fact("CoTMAP")) == new and len(h.lines) == 2
    other = h.home(P + "char/xps", fact("CoTSPP"))       # on the names list only: no record to link with
    assert h.nodes[other]["props"]["name"] == "XPS of CoTSPP" and not any("cotspp" in x and x.startswith("L ") for x in h.lines)


def test_the_record_of_the_facts_sample_is_used_when_there_is_one():
    h = homes()
    assert h.home(P + "test/flat", fact("Cu(cubes)")) == P + "test/cubes" and h.lines == []


def test_a_value_at_another_potential_is_not_put_on_the_named_one():
    h = homes()
    new = h.home(P + "test/cubes", fact("Cu(cubes)", context="at -0.8 V vs RHE"))
    assert h.nodes[new]["props"]["name"] == "CO2RR on Cu(cubes) at -0.8 V vs RHE"
    assert "L USES_CATALYST " + new[len(P):] + " catalyst/cubes @{at}" in h.lines
    assert h.home(P + "test/cubes", fact("Cu(cubes)", context="at -1.1 V vs RHE")) == P + "test/cubes"


def test_a_property_goes_to_its_thing_or_nowhere():
    h = homes()
    assert h.home(P + "material/sio2", fact("atmospheric CO2 level", "industrial era value")) is None
    assert h.home(P + "catalyst/a", fact("CoTMAP", "loading")) == P + "catalyst/b"
    assert h.home(P + "material/sio2", fact("SiO2", "surface area")) == P + "material/sio2"
    assert h.home(P + "cell/h", fact("anything")) == P + "cell/h"


def test_printed_labels():
    said = "at 2.4 V; COCE 81.5 %, COEE 49.8 %, mass activity 1238.5 A/gAu"
    assert printed_label(said, "2.4") == ""
    assert printed_label(said, "81.5") == "COCE"
    assert printed_label(said, "1238.5") == "mass activity"


def test_the_label_decides_only_when_it_says_another_quantity():
    assert other_quantity("faradaic_efficiency", "COCE", "CO conversion efficiency") == "co_conversion_efficiency"
    assert other_quantity("faradaic_efficiency", "COCE") == "coce"
    for key, said, what in [("faradaic_efficiency", "FE", ""), ("faradaic_efficiency", "COFE", ""), ("turnover_frequency", "TOF", ""),
                            ("partial_current_density", "jCO", "CO partial current density"), ("mass_activity", "mass activity", ""),
                            ("faradaic_efficiency", "FE of ethylene", ""), ("overpotential", "", ""), ("ph", "pH", "")]:
        assert other_quantity(key, said, what) is None, (key, said)


def test_a_numbered_thing_keeps_its_number():
    h = homes()
    for k in (1, 5):
        h.nodes[P + f"model/{k}"] = {"label": "Model", "props": {"name": f"model {k} power law"}}
    assert h.home(P + "model/1", fact("Table 3 model 5", "KH2")) == P + "model/5"
    assert h.home(P + "model/1", fact("model 9", "Ea")) is None
    assert h.home(P + "model/1", fact("row 3", "K")) is None
    assert h.home(P + "model/1", fact("model 1", "Ea")) == P + "model/1"


def test_a_computed_value_is_no_result_of_a_test():
    h = homes()
    h.nodes[P + "calc/1"] = {"label": "Computation", "props": {"name": "DFT of Cu(cubes)"}}
    assert h.home(P + "test/cubes", fact("Cu(cubes)", "theoretical overpotential", "DFT")) == P + "calc/1"
    assert h.home(P + "test/cubes", fact("Cu(cubes)", "overpotential")) == P + "test/cubes"


def test_a_change_is_not_the_quantity():
    assert relative("conversion", fact("Si-c", "CO2 conversion increase vs unfilled", unit="%")) == "conversion_increase"
    assert relative("energy_yield", fact("Si-a", "energy efficiency", "improvement vs unfilled at 20 W", unit="%")) == "energy_yield_improvement"
    assert relative("conversion", fact("Si-c", "CO2 conversion", "no change after 10 h", unit="%")) is None
    assert relative("faradaic_efficiency", fact("Cu", "CO faradaic efficiency", unit="%")) is None


def test_a_number_after_at_is_a_condition():
    assert a_condition("Faradaic efficiency at 1.5 mol L-1 KOH", "1.5") and not a_condition("COCE 81.5 %", "81.5")


def test_a_sample_in_other_words_a_blank_and_a_group():
    h = homes()
    for i, name in (("p7", "GDE with PTFE binder 7to1"), ("p3", "GDE with PTFE binder 3to1"), ("n3", "GDE with Nafion binder 3to1")):
        h.nodes[P + "sample/" + i] = {"label": "CatalystSample", "props": {"name": name}}
    h = Homes({**h.nodes, P + "char/cv": {"label": "Characterization", "props": {"name": "CV for ECSA", "technique": "cv"}}},
              [("CHARACTERIZES", P + "char/cv", P + "sample/p7")], [], lambda i: i[len(P):], {"CHARACTERIZES": {"to": ["CatalystSample"]}})
    h.kept, h.spelled = {}, {}
    new = h.home(P + "char/cv", fact("PTFE electrode 3:1", "ECSA"))
    assert ("CHARACTERIZES", new, P + "sample/p3") in h.links
    assert h.home(P + "char/cv", fact("PTFE electrode 7:1", "ECSA")) == P + "char/cv"
    everything = h.home(P + "char/cv", fact("all electrodes", "range"))
    assert everything != P + "char/cv" and not any(a == everything for _, a, _ in h.links)
    blank = h.home(P + "char/cv", fact("GDE without binder", "ECSA"))
    assert "without binder" in h.nodes[blank]["props"]["name"]


def test_numbers_in_brackets_and_after_at():
    names = {words("Al2O3"), words("Fe2O3")}
    assert printed_beside("higher than Al2O3 (0.3056) and Fe2O3 (0.7785)", "0.7785", names) == ("fe2o3",)
    assert printed_beside("higher than before (0.3)", "0.3", names) is None
    assert at_quantity("steam raises mineralization most at RH") == "RH" and at_quantity("CO faradaic efficiency") is None


def test_a_value_of_another_technique_leaves_the_record():
    h = homes()
    h.nodes[P + "char/ftir"] = {"label": "Characterization", "props": {"name": "FTIR of the powders", "technique": "infrared spectroscopy"}}
    assert h.home(P + "char/xps", fact("Co/Co-Por", "FTIR band")) == P + "char/ftir"
    assert h.home(P + "char/xps", fact("gas chromatograph", "GC column diameter")) is None
    assert h.home(P + "char/xps", fact("Co/Co-Por", "Co 2p binding energy", "XPS")) == P + "char/xps"


def test_a_form_of_a_material_the_record_does_not_have():
    h = Homes({P + "sample/flat": {"label": "CatalystSample", "props": {"name": "CuZn(flat)"}},
               P + "sample/mix": {"label": "CatalystSample", "props": {"name": "Hybrid-1"}},
               P + "species/dye": {"label": "ChemicalSpecies", "props": {"name": "CoTMAP"}},
               P + "char/eds": {"label": "Characterization", "props": {"name": "SEM-EDS", "technique": "EDS"}},
               P + "char/xps": {"label": "Characterization", "props": {"name": "XPS of Hybrid-1", "technique": "XPS"}}},
              [("CHARACTERIZES", P + "char/eds", P + "sample/flat")], [], lambda i: i[len(P):], {"CHARACTERIZES": {"to": ["CatalystSample"]}})
    h.kept, h.spelled = {}, {}
    cubes = h.home(P + "char/eds", fact("CuZn(cubes)", "Zn content"))
    assert cubes != P + "char/eds" and "CuZn(cubes)" in h.nodes[cubes]["props"]["name"]
    assert h.home(P + "char/eds", fact("CuZn(cubes)", "Cu content")) == cubes
    assert h.home(P + "char/eds", fact("CuZn(flat)", "Zn content")) == P + "char/eds"
    dye = h.home(P + "char/xps", fact("CoTMAP", "Co 2p binding energy"))
    assert "CoTMAP" in h.nodes[dye]["props"]["name"] and "Hybrid" not in h.nodes[dye]["props"]["name"]


def test_a_copy_for_another_sample_is_named_with_it_where_the_first_stood():
    def named(name, own, new):
        nodes = {P + f"sample/{k}": {"label": "CatalystSample", "props": {"name": x}} for k, x in enumerate([*own, new])}
        nodes[P + "char/a"] = {"label": "Characterization", "props": {"name": name}}
        h = Homes(nodes, [], [], lambda i: i[len(P):], {"CHARACTERIZES": {"from": ["Characterization"], "to": ["CatalystSample"]}})
        got = h._make(P + "char/a", bare(new), {bare(o) for o in own}, None)
        assert any(x.startswith("L CHARACTERIZES") for x in h.lines)      # and tied to it
        return nodes[got]["props"]["name"]
    assert named("CO2RR on BiCuSeO in 1 M KOH", ["BiCuSeO"], "Cu2Se") == "CO2RR on Cu2Se in 1 M KOH"
    assert named("XANES of BiCuSeO and BiCuSeOR", ["BiCuSeO", "BiCuSeOR"], "Cu2Se") == "XANES of Cu2Se"
    assert named("XANES of BiCuSeOR", ["BiCuSeO"], "Cu2Se") == "XANES of BiCuSeOR, Cu2Se"      # no piece of a longer formula
    assert named("contact angle of thiol-treated Cu", ["Cu"], "Cu") == "contact angle of Cu"


def test_a_sample_is_known_with_its_words_in_another_order():
    nodes = {P + "state/a": {"label": "CatalystState", "props": {"name": "H2-p FeCo/CeO2"}},
             P + "sample/a": {"label": "CatalystSample", "props": {"name": "FeCo/CeO2"}},
             P + "sample/b": {"label": "CatalystSample", "props": {"name": "Fe/CeO2"}}}
    h = Homes(nodes, [], ["FeCo/CeO2 H2-p | reduced catalyst | 1.1"], lambda i: i[len(P):], {})
    assert h.subject(fact("FeCo/CeO2 H2-p")) == bare("H2-p FeCo/CeO2")


def test_a_copys_name_keeps_what_is_not_the_sample():
    def named(name, own, new):
        nodes = {P + f"sample/{k}": {"label": "CatalystSample", "props": {"name": x}} for k, x in enumerate([*own, new])}
        nodes[P + "char/a"] = {"label": "Characterization", "props": {"name": name}}
        h = Homes(nodes, [], [], lambda i: i[len(P):], {})
        return nodes[h._make(P + "char/a", bare(new), {bare(o) for o in own}, None)]["props"]["name"]
    assert named("Cu 2p XPS of Cu", ["Cu"], "Cu2O") == "Cu 2p XPS of Cu2O"
    assert named("CO oxidation on Co", ["Co"], "Ni") == "CO oxidation on Ni"
    assert "Ag/ZnO" not in named("XRD of Cu/ZnO", ["Cu"], "Ag")
    assert named("XRD of PTFE-coated Cu", ["PTFE-coated Cu"], "Cu2O") == "XRD of Cu2O"


def test_the_plain_sample_of_a_treated_record_goes_to_no_other_treated_one():
    nodes = {P + "sample/cu": {"label": "CatalystSample", "props": {"name": "Cu"}}}
    for k in ("thiol-treated", "plasma-treated", "untreated"):
        nodes[P + "char/" + k] = {"label": "Characterization", "props": {"name": f"contact angle of {k} Cu"}}
    edges = {"CHARACTERIZES": {"from": ["Characterization"], "to": ["CatalystSample"]}}
    links = [("CHARACTERIZES", i, P + "sample/cu") for i in nodes if "/char/" in i]
    h = Homes(nodes, links, [], lambda i: i[len(P):], edges)
    assert h.home(P + "char/untreated", fact("Cu")) == P + "char/untreated"
    assert h.home(P + "char/thiol-treated", fact("Cu")) == P + "char/untreated"
    del nodes[P + "char/untreated"]
    h = Homes(nodes, [x for x in links if x[1] in nodes], [], lambda i: i[len(P):], edges)
    assert nodes[h.home(P + "char/thiol-treated", fact("Cu"))]["props"]["name"] == "contact angle of Cu"


def test_a_plural_description_of_a_sample_moves_nothing():
    h = homes()
    assert h.home(P + "test/cubes", fact("copper nanowire electrodes")) == P + "test/cubes"
    assert h.home(P + "test/cubes", fact("bimetallic catalysts")) != P + "test/cubes"


def test_two_names_of_the_same_words_are_two_samples_when_the_order_says_so():
    nodes = {P + "sample/a": {"label": "CatalystSample", "props": {"name": "Cu/ZnO"}}}
    assert Homes(nodes, [], [], lambda i: i[len(P):], {})._known(bare("ZnO/Cu")) == bare("ZnO/Cu")


def runs(names, samples, label="Characterization", tied=0):
    """A graph of samples and of runs, each linked to one sample: names = {id: (name, sample's name)}."""
    nodes = {P + f"sample/{k}": {"label": "CatalystSample", "props": {"name": x}} for k, x in enumerate(samples)}
    links = []
    for k, (name, of) in names.items():
        nodes[P + k] = {"label": label, "props": {"name": name}}
        links.append(("CHARACTERIZES", P + k, P + f"sample/{samples.index(of)}"))
    edges = {"CHARACTERIZES": {"from": [label], "to": ["CatalystSample", "Material"]}}
    return Homes(nodes, links, [], lambda i: i[len(P):], edges)


def test_a_reference_material_has_a_record_of_its_own():
    h = runs({"char/x": ("Fe K-edge XANES of Fe/CeO2", "Fe/CeO2")}, ["Fe/CeO2", "Fe/Al2O3"])
    got = h.home(P + "char/x", fact("Fe foil reference", "pre-edge shoulder", "Fe K-edge"))
    assert h.nodes[got]["props"]["name"] == "Fe K-edge XANES of Fe foil"
    assert ("CHARACTERIZES", got, P + "material/fe-foil") in h.links
    assert h.home(P + "char/x", fact("Fe foil", "main peak")) == got
    for subject in ("Fe/CeO2", "Fe/CeO 2", "reference electrode", "Fe metal fraction"):      # none of these is the foil
        assert h.home(P + "char/x", fact(subject, "edge position")) == P + "char/x"


def test_a_foil_goes_to_the_record_of_its_own_edge():
    h = runs({"char/bi": ("Bi L3-edge EXAFS of BiCuSeO", "BiCuSeO"), "char/cu": ("Cu K-edge EXAFS of BiCuSeO", "BiCuSeO")}, ["BiCuSeO"])
    assert h.nodes[h.home(P + "char/bi", fact("Cu foil map", "main maximum"))]["props"]["name"] == "Cu K-edge EXAFS of Cu foil"
    assert h.home(P + "char/bi", fact("BiCuSeO", "first shell", "Cu K-edge")) == P + "char/cu"
    assert h.home(P + "char/bi", fact("BiCuSeO", "first shell", "Bi L3-edge")) == P + "char/bi"


def test_another_treatment_of_one_catalyst_is_another_sample():
    names = {"char/h": ("XRD of FeCo-CeO2-H2p", "FeCo-CeO2-H2p"), "char/c": ("XRD of FeCo-CeO2-CO2p", "FeCo-CeO2-CO2p")}
    h = runs(names, ["FeCo-CeO2-H2p", "FeCo-CeO2-CO2p"])
    f = lambda context: h.home(P + "char/h", fact("FeCo/CeO2", "crystallite size", context))  # noqa: E731
    assert f("spent CO2-p catalyst after RWGS") == P + "char/c"
    assert f("spent H2-p catalyst") == P + "char/h"
    assert f("larger than the CO2-p one") == P + "char/h"                   # a comparison is no name
    assert f("feed CO2/H2/Ar, 1 bar") == P + "char/h"                       # nor is a gas


def test_a_treated_form_leaves_the_record_of_the_plain_one():
    h = runs({"char/a": ("LSV in 1 M KOH of Cu", "Cu"), "char/b": ("LSV in 1 M KOH of Cu-12C", "Cu-12C")}, ["Cu", "Cu-12C"])
    assert "hydrophobic-treated Cu" in h.nodes[h.home(P + "char/a", fact("hydrophobic-treated Cu", "LSV current"))]["props"]["name"]
    assert h.home(P + "char/b", fact("alkanethiol-treated Cu", "LSV current")) == P + "char/b"


@pytest.mark.parametrize("sample, name, subject, context", [
    ("Cu/ZnO/Al2O3", "XRD of Cu/ZnO/Al2O3", "Cu/ZnO/Al2O3 powder", ""), ("Pt/C", "XRD of Pt/C", "Pt/C powder", ""),
    ("g-C3N4", "XRD of g-C3N4", "g-C3N4 powder", ""), ("Cu2O nanocubes", "XRD of Cu2O nanocubes", "Cu2O powder", ""),
    ("Ni/CeO2", "XRD of Ni/CeO2", "The standard deviation", ""), ("Ni/CeO2", "XRD of Ni/CeO2", "The reference catalyst", ""),
    ("Ni/CeO2", "XRD of Ni/CeO2", "JCPDS standard card", ""), ("Ni/CeO2", "XRD of Ni/CeO2", "XRD powder pattern", ""),
    ("Ni/CeO2", "XANES of Ni/CeO2", "XANES standard", ""), ("Ni/CeO2", "LSV of Ni/CeO2", "RHE reference", ""),
    ("Cu nanowires", "SEM of Cu nanowires", "Cu foil substrate", "thickness")])
def test_a_powder_or_an_ordinary_word_is_no_reference(sample, name, subject, context):
    h = runs({"char/x": (name, sample)}, [sample])
    assert h.home(P + "char/x", fact(subject, "x", context)) == P + "char/x" and not h.lines


@pytest.mark.parametrize("own, other, subject, context", [
    ("Ni/CeO2", "Cu/CeO2", "CeO2", "(111) reflection, Cu Kα radiation"), ("Cu/CeO2", "Cu/Al2O3", "Cu", "diluted with Al2O3"),
    ("Cu/ZnO", "Cu/ZrO2", "Cu", "ZrO2 internal standard"), ("Cu-KCl", "Cu-KOH", "Cu", "1 M KOH"), ("Au/TiO2", "Pt/TiO2", "TiO2", "Pt counter electrode"),
    ("CeO2-air", "CeO2-Ar", "CeO2", "cooled in Ar"), ("NiFe-LDH", "NiFe-foam", "NiFe", "on Ni foam")])
def test_a_word_of_the_setup_names_no_other_sample(own, other, subject, context):
    h = runs({"char/a": (f"XRD of {own}", own), "char/b": (f"XRD of {other}", other)}, [own, other])
    assert h.home(P + "char/a", fact(subject, "peak", context)) == P + "char/a"


@pytest.mark.parametrize("sample, subject", [("Pt/TiO2", "Pt-decorated TiO2"), ("Ag/ZnO", "Ag-modified ZnO"), ("Fe3O4@C", "carbon-coated Fe3O4"),
                                             ("Cu-PTFE", "PTFE-coated Cu"), ("TiO2-PDA", "PDA-modified TiO2"), ("Pd/C", "acid-treated C")])
def test_a_composite_in_other_words_is_itself(sample, subject):
    h = runs({"char/a": (f"XRD of {sample}", sample)}, [sample])
    assert h.home(P + "char/a", fact(subject, "peak")) == P + "char/a"
    base = subject.split()[-1]
    if sample != "Pd/C":                                 # and leaves the record of its base for its own
        h = runs({"char/a": (f"XRD of {sample}", sample), "char/b": (f"XRD of {base}", base)}, [sample, base])
        assert h.home(P + "char/b", fact(subject, "peak")) == P + "char/a"


def test_an_edge_moves_no_value_to_another_sample():
    h = runs({"char/a": ("Fe K-edge XANES of FeCu-A", "FeCu-A"), "char/b": ("Cu K-edge XANES of FeCu-B", "FeCu-B"),
              "char/c": ("Cu K-edge XANES of FeCu-A", "FeCu-A")}, ["FeCu-A", "FeCu-B"])
    assert h.home(P + "char/a", fact("FeCu-A", "E0 shift", "energy calibrated to the Cu K-edge of a foil")) == P + "char/a"
    assert h.home(P + "char/a", fact("FeCu-A", "white line", "Cu K-edge")) == P + "char/c"
    h = runs({"char/a": ("Fe K-edge XANES of FeCu-A", "FeCu-A"), "char/b": ("Cu K-edge XANES of FeCu-B", "FeCu-B")}, ["FeCu-A", "FeCu-B"])
    assert h.home(P + "char/a", fact("the catalyst", "white line", "Cu K-edge")) == P + "char/a"


def test_a_reference_named_by_the_review_gets_the_same_record():
    h = runs({"char/x": ("Cu K-edge XANES of BiCuSeO and BiCuSeOR", "BiCuSeO")}, ["BiCuSeO"])
    got = h.reference(P + "char/x", "Cu foil")
    assert h.nodes[got]["props"]["name"] == "Cu K-edge XANES of Cu foil"
    assert h.reference(got, "Cu foil reference") == got == h.home(P + "char/x", fact("Cu foil", "main peak"))
    assert h.reference(P + "char/x", "Cu2Se nanosheets") is None


def test_a_reference_record_drops_the_sample_named_before_the_edge():
    h = runs({"char/x": ("operando XANES of Fe/CeO2 at Fe K-edge", "Fe/CeO2")}, ["Fe/CeO2"])
    assert h.nodes[h.home(P + "char/x", fact("Fe foil", "main peak"))]["props"]["name"] == "operando XANES of Fe foil at Fe K-edge"


@pytest.mark.parametrize("sample, name, subject, context", [
    ("Fe/CeO2", "Fe K-edge XANES of Fe/CeO2", "Fe/CeO2 vs Fe foil", ""), ("Fe/CeO2", "Fe K-edge XANES of Fe/CeO2", "Fe/CeO2 (Fe foil calibrated)", ""),
    ("La-Cu", "Cu K-edge XANES of La-Cu", "Cu foil, La-Cu", "shoulder"), ("plasma-activated Cu", "XANES of plasma-activated Cu", "O2-plasma-treated Cu foil", ""),
    ("CuO nanowires", "XANES of CuO nanowires", "CuO nanowires on Cu foil", ""), ("SnO2", "XPS of SnO2", "SnO2 on Cu foil", "C 1s reference 284.8 eV"),
    ("Fe/CeO2", "Fe K-edge XANES of Fe/CeO2", "As reference", "")])
def test_a_foil_beside_something_else_moves_nothing(sample, name, subject, context):
    h = runs({"char/x": (name, sample)}, [sample])
    h.home(P + "char/x", fact(subject, "shoulder", context))
    assert not any("material/" in i for i in h.nodes)


@pytest.mark.parametrize("name, out", [
    ("XAS, Fe/CeO2", "XAS, Fe foil"), ("Fe/CeO2 Fe K-edge XANES", "Fe foil Fe K-edge XANES"), ("Fe K-edge XANES (Fe/CeO2)", "Fe K-edge XANES (Fe foil)"),
    ("XANES on Fe/CeO2", "XANES on Fe foil"), ("Fe K-edge XANES of Fe/CeO2 at 400 °C", "Fe K-edge XANES of Fe foil")])
def test_a_reference_stands_where_the_sample_stood(name, out):
    h = runs({"char/x": (name, "Fe/CeO2")}, ["Fe/CeO2"])
    assert h.nodes[h.home(P + "char/x", fact("Fe foil", "main peak"))]["props"]["name"] == out


def test_a_reference_has_one_record():
    h = runs({"char/x": ("Fe K-edge XANES of Fe/CeO2 at 400 °C", "Fe/CeO2"), "char/y": ("Fe K-edge XANES of Fe/CeO2 after reduction in H2", "Fe/CeO2")}, ["Fe/CeO2"])
    assert h.home(P + "char/x", fact("Fe foil", "main peak")) == h.home(P + "char/y", fact("Fe foil", "main peak"))
    h = runs({"char/x": ("Fe K-edge XANES of Fe/CeO2", "Fe/CeO2"), "char/r": ("Fe K-edge XANES of FeO reference", "FeO reference")}, ["Fe/CeO2", "FeO reference"])
    assert h.home(P + "char/x", fact("FeO reference", "main peak")) == P + "char/r"


@pytest.mark.parametrize("context", ["similar to the CO2-p catalyst", "as in the CO2-p sample", "close to that of the CO2-p catalyst", "larger on the CO2-p catalyst"])
def test_a_sample_only_compared_with_takes_no_value(context):
    h = runs({"char/h": ("XRD of FeCo-CeO2-H2p", "FeCo-CeO2-H2p"), "char/c": ("XRD of FeCo-CeO2-CO2p", "FeCo-CeO2-CO2p")}, ["FeCo-CeO2-H2p", "FeCo-CeO2-CO2p"])
    assert h.home(P + "char/h", fact("FeCo/CeO2", "crystallite size", context)) == P + "char/h"


@pytest.mark.parametrize("subject", ["pretreated Ni/CeO2", "H2-pretreated Ni/CeO2 catalyst", "H2-treated Ni/CeO2", "treated Ni/CeO2", "Nafion-coated Ni/CeO2 electrode"])
def test_the_usual_pretreatment_names_no_other_sample(subject):
    h = runs({"char/x": ("XRD of Ni/CeO2", "Ni/CeO2")}, ["Ni/CeO2"])
    assert h.home(P + "char/x", fact(subject, "peak")) == P + "char/x"


def test_a_name_with_two_edges_is_of_both():
    h = runs({"char/x": ("Cu and Zn K-edge XANES of CuZn", "CuZn"), "char/y": ("Cu K-edge EXAFS of CuZn", "CuZn")}, ["CuZn"])
    assert h.home(P + "char/x", fact("CuZn", "white line", "Cu K-edge")) == P + "char/x"


def test_a_value_of_cobalt_never_goes_to_carbon_monoxide():
    gas = {"species/co": {"label": "ChemicalSpecies", "props": {"name": "CO"}}, "species/h2": {"label": "ChemicalSpecies", "props": {"name": "H2"}}}
    metal = {"material/co": {"label": "Material", "props": {"name": "metallic Co"}}}
    listed = ["Co | catalyst, metallic cobalt"]
    h = Homes({**gas, **metal}, [], listed, lambda i: i, {})
    assert h.of[("co",)] == ["material/co"] and h.of[("h2",)] == ["species/h2"]
    assert ("co",) not in Homes(gas, [], listed, lambda i: i, {}).of                    # no record of the metal: not the gas's
    fe = {"material/fe": {"label": "Material", "props": {"name": "metallic Fe"}}}
    h = Homes({**gas, **metal, **fe}, [], [], lambda i: i, {})
    f = {"subject": "Co", "statement": "mass magnetization", "value": "217 vs 162", "context": "Co vs Fe"}
    assert h.home("material/co", f) == "material/co" and h.home("material/fe", f) == "material/fe"
    assert h.home("species/co", {**f, "value": "3", "subject": "CO", "context": ""}) == "species/co"
    assert Homes(gas, [], ["CO | catalyst"], lambda i: i, {}).of[("co",)] == ["species/co"]


def test_levels_are_no_change():
    f = {"statement": "FE decreases with contact angle", "value": "14.5 to 5.1", "unit": "%", "context": ""}
    assert relative("faradaic_efficiency", f) is None and relative("faradaic_efficiency", {**f, "value": "12"}) == "faradaic_efficiency_decrease"
    for statement, value, want in (("FE increase", "5 to 10", "_increase"), ("FE increase over bare Cu", "12, 15, 20", "_increase"), ("FE peaks at 130° and drops at 158°", "86, 83", None),
                                   ("gains in conversion vs unfilled", "56.7, 68.4", "_gain")):
        got = relative("faradaic_efficiency", {**f, "statement": statement, "value": value})
        assert got == (want and "faradaic_efficiency" + want) or want == "_gain" and got is None, (statement, got)


def test_a_part_of_a_samples_name_is_not_the_sample():
    names = {"cat/cu": "Cu", "cat/cuzno": "Cu/ZnO", "cat/foil": "Cu foil", "cat/fe": "Fe", "cat/feceo2": "Fe/CeO2", "species/co": "CO", "material/co": "metallic Co"}
    h = Homes({i: {"label": "ChemicalSpecies" if i.startswith("species") else "Material" if i.startswith("mat") else "Catalyst", "props": {"name": n}} for i, n in names.items()}, [], [], lambda i: i, {})
    f = lambda subject, value="5", statement="loading": {"subject": subject, "statement": statement, "value": value, "context": ""}  # noqa: E731
    assert h.home("cat/cu", f("Cu/ZnO")) == "cat/cuzno" and h.home("cat/cu", f("Cu")) == "cat/cu"
    assert h.home("cat/fe", f("Fe/CeO2", "217 vs 162", "mass before vs after")) == "cat/feceo2"
    assert h.home("species/co", f("Co")) == "material/co" == h.home("species/co", f("metallic Co")) and h.home("material/co", f("CO")) == "species/co"


def graph(nodes, links, listed=()):
    edges = {"CHARACTERIZES": {"from": ["Characterization"], "to": ["Catalyst"]}, "USES_CATALYST": {"from": ["CatalyticTest"], "to": ["Catalyst"]}}
    return Homes({P + i: {"label": lab, "props": {"name": name}} for i, lab, name in nodes}, [(t, P + a, P + b) for t, a, b in links],
                 list(listed), lambda i: i[len(P):], edges)


def test_a_fresh_sample_is_not_the_activated_one():
    h = graph([("catalyst/a", "Catalyst", "activated CuFeO2"), ("char/x", "Characterization", "XPS of activated CuFeO2")],
              [("CHARACTERIZES", "char/x", "catalyst/a")], ["CuFeO2 | oxide catalyst", "activated CuFeO2 | reduced catalyst"])
    new = h.home(P + "char/x", fact("fresh CuFeO2", "O 1s peak"))
    assert new != P + "char/x" and "fresh CuFeO2" in h.nodes[new]["props"]["name"]
    assert h.home(P + "char/x", fact("activated CuFeO2", "O 1s peak")) == P + "char/x"
    both = graph([("catalyst/a", "Catalyst", "activated CuFeO2"), ("char/x", "Characterization", "XPS of fresh and activated CuFeO2")],
                 [("CHARACTERIZES", "char/x", "catalyst/a")])
    assert both.home(P + "char/x", fact("fresh CuFeO2")) == P + "char/x"


def test_a_compound_is_not_the_composite_it_is_in():
    h = graph([("catalyst/c", "Catalyst", "CuS-Bi2S3"), ("char/x", "Characterization", "XRD of CuS-Bi2S3")], [("CHARACTERIZES", "char/x", "catalyst/c")],
              ["CuS-Bi2S3 | precursor catalyst", "Bi2S3 | sulfide catalyst"])
    h.spelled.update({words("Bi2S3"): "Bi2S3", words("CuS-Bi2S3"): "CuS-Bi2S3"})
    new = h.home(P + "char/x", fact("Bi2S3", "peak position"))
    assert h.nodes[new]["props"]["name"] == "XRD of Bi2S3" and h.home(P + "char/x", fact("CuS-Bi2S3")) == P + "char/x"


def test_a_run_named_after_a_sample_is_linked_with_it():
    nodes = [("catalyst/er", "Catalyst", "Er SAC"), ("catalyst/fe", "Catalyst", "Fe SAC"), ("char/x", "Characterization", "EXAFS of Er SAC")]
    h = graph(nodes, [("CHARACTERIZES", "char/x", "catalyst/fe")])
    h.tie_named()
    assert h.lines == ["L CHARACTERIZES char/x catalyst/er @{at}"]
    h.tie_named()
    assert len(h.lines) == 1
    h = graph(nodes, [("CHARACTERIZES", "char/x", "catalyst/er"), ("CHARACTERIZES", "char/x", "catalyst/fe")])
    h.tie_named()
    assert h.lines == []


def test_a_list_for_several_samples_is_put_on_none_alone():
    h = graph([("catalyst/a", "Catalyst", "Cu-1"), ("catalyst/b", "Catalyst", "Cu-2"), ("char/x", "Characterization", "XPS of Cu-1")],
              [("CHARACTERIZES", "char/x", "catalyst/a")])
    many = fact("Cu-1, Cu-2", value="1, 2, 3, 4", unit="eV")
    assert h.of_several(fact("Cu-1, Cu-2", value="H2:CO2 = 3:1; 1 bar; 320 °C", unit=None), 4) == []      # what all were run at
    xs = h.of_several(many, 4)
    assert len(xs) == 2 and h.of_several(many, 2) == [] and h.of_several(fact("Cu-1", value="1, 2, 3", unit="eV"), 3) == []
    assert h.of_several(fact("Cu-1 coated with Cu-2", value="1, 2, 3", unit="eV"), 3) == []
    new = h.for_all(P + "char/x", xs)
    assert {x for x in h.lines if x.startswith("L ")} == {f"L CHARACTERIZES {new[len(P):]} catalyst/{c} @{{at}}" for c in "ab"}
    assert h.nodes[new]["props"]["name"] == "XPS of Cu-1 and Cu-2" and h.for_all(P + "char/x", xs) == new


@pytest.mark.parametrize("statement, value, unit, context, number, own, key, want", [
    ("Raman peak wavenumber", "241.2 → 237.8", "cm-1", "shifted, 150-350 cm-1 region", "150-350", "cm-1", "wavenumber", "range_examined"),
    ("Overpotential for ethanol", "0.48", "V", "in KCl at -0.4 V vs RHE", "-0.4", "V vs RHE", "overpotential", "applied_potential"),
    ("charge-transfer resistance", "2.1", "Ω", "lower than the plain film (5.9 Ω)", "5.9", "Ω", "resistance", "resistance_of_plain_film"),
    ("cross-section feature position", "10.25", "eV", "rapid rise above 10.3 eV", "10.3", "eV", "feature_position", ""),
    ("onset potential", "0.95", "V", "half-wave potential 0.85 V vs RHE", "0.85", "V vs RHE", "half_wave_potential", ""),
    ("overpotential for CO", "0.48", "V", "at -0.6 V vs RHE", "-0.6", "V vs RHE", "electrode_potential", ""),
    ("T50", "180", "°C", "full conversion window 250-400 °C", "250-400", "°C", "full_conversion_temperature", ""),
    ("double-layer current", "1", "V", "CV potential window 0.2-1.2 V", "0.2-1.2", "V", "potential_window", ""),
    ("CO faradaic efficiency", "94", "%", "30 % CO2 in the feed", "30", "%", "co2_share", ""),
    ("CO faradaic efficiency", "94", "%", "with 30 % CO2", "30", "%", "faradaic_efficiency", ""),
    ("CO faradaic efficiency", None, None, "94 % at first", "94", "%", "faradaic_efficiency", ""),
    ("CO faradaic efficiency", "94", "%", "10 h", "10", "h", "faradaic_efficiency", "")])
def test_a_number_beside_the_value_is_not_the_value(statement, value, unit, context, number, own, key, want):
    assert beside_the_value(fact("Cu", statement, context, value=value, unit=unit), number, own, key) == want


@pytest.mark.parametrize("key, statement, unit, record, want", [
    ("activation_free_energy", "Free-energy levels on the H2 path", "eV", "DFT", "free_energy_level"), ("activation_free_energy", "maximum free energy change ΔGmax, H2 pathway", "eV", "DFT", "free_energy_change"),
    ("activation_free_energy", "free energy barrier level", "eV", "DFT", None),
    ("electron_binding_energy", "peaks labelled pyridinic N", "eV", "N K-edge XANES", "photon_energy"), ("electron_binding_energy", "N 1s peak", "eV", "XPS", None),
    ("nitrate_amount", "co-precipitation with molar ratios of 9:1", ":1", "", "molar_ratio"), ("nitrate_amount", "used", "g", "", None),
    ("activation_energy", "apparent Eₐ of CO oxidation; Langmuir-Hinshelwood pathway", "kJ mol-1", "", None), ("activation_energy", "E_a on the energy diagram", "eV", "", None),
    ("electron_binding_energy", "valence band maximum referenced to the Fermi edge", "eV", "UPS", None)])
def test_a_key_says_no_more_than_the_fact(key, statement, unit, record, want):
    assert said_kind(key, fact("Cu", statement), unit, record) == want


def test_what_happens_as_something_else_falls_is_no_fall():
    f = fact("Er SAC", "FE remains above 90% as CO2 flow rate decreases", value="94", unit="%")
    assert relative("faradaic_efficiency", f) is None
    assert relative("faradaic_efficiency", fact("Er SAC", "FE decrease after 10 h", value="4", unit="%")) == "faradaic_efficiency_decrease"
    assert relative("co_selectivity", fact("Cu", "CO selectivity with K as promoter, increase", value="15", unit="%")) == "co_selectivity_increase"
    assert relative("co2_conversion", fact("Cu", "CO2 conversion while keeping selectivity, improvement over Cu-2", value="15", unit="%")) == "co2_conversion_improvement"


@pytest.mark.parametrize("catalyst, listed, subject", [
    ("Cu2O NCs", ["Cu2O | oxide catalyst"], "Cu2O"), ("Fe SAs/N-C", ["Fe/N-C | catalyst"], "Fe/N-C"), ("Pd1/CeO2", ["Pd1 | single-atom catalyst"], "Pd1"),
    ("Ru/activated carbon", [], "fresh Ru catalyst")])
def test_the_short_name_of_a_sample_is_that_sample(catalyst, listed, subject):
    h = graph([("catalyst/a", "Catalyst", catalyst), ("test/x", "CatalyticTest", f"CO2RR on {catalyst}")], [("USES_CATALYST", "test/x", "catalyst/a")],
              [f"{catalyst} | catalyst", *listed])
    h.spelled.update({bare(x.partition(" |")[0]): x.partition(" |")[0] for x in [catalyst, *listed]})
    assert h.home(P + "test/x", fact(subject)) == P + "test/x" and h.lines == []


def test_a_precursor_in_a_runs_name_is_not_its_sample():
    h = graph([("catalyst/a", "Catalyst", "Fe-N-C-900"), ("catalyst/z", "Catalyst", "ZIF-8"), ("test/x", "CatalyticTest", "CO2RR on ZIF-8-derived Fe-N-C")],
              [("USES_CATALYST", "test/x", "catalyst/a")])
    h.tie_named()
    assert h.lines == []
