"""Whose value is it (tools/factplace.py)."""
from scale.factplace import (Homes, a_condition, at_quantity, bare, named_in, other_quantity, printed_beside, printed_label,
                             relative, words)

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
