"""Save to Expedition: the app's marks saved into one group of Expedition's marks.xml."""

import json
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from server import expedition_marks as em
from tests.helpers import AppTestCase

# Laid out as Expedition writes it: the marks list, then routes that refer to marks by id_mark.
XML = """<?xml version="1.0" encoding="UTF-8"?>
<marksdb version="1.0" creator="Expedition - https://www.ExpeditionMarine.com">
  <active route_id="106" mark_index="0" />
  <marks>
    <mark id="1043" name="PSC O" group="CHPSC" comment="Outer Distance Mark" lat="52.879117" lon="-4.399333" mob="false" lock="true" draw="true" />
    <mark id="1044" name="PSC 1: Partington Marine" group="CHPSC" lat="52.878333" lon="-4.405000" mob="false" lock="true" draw="true" />
    <mark id="1045" name="PSC 2" group="CHPSC" lat="52.875000" lon="-4.426333" mob="false" lock="true" draw="true" />
    <mark id="1050" name="PSC 7: S&amp;S Tyres" group="CHPSC" lat="52.880667" lon="-4.392833" mob="false" lock="true" draw="true" />
    <mark id="1055" name="Causeway" group="CHPSC" lat="52.686833" lon="-4.422167" mob="false" lock="true" draw="true" />
    <mark id="1124" name="Causeway" group="Solent" lat="50.000000" lon="-1.000000" mob="false" lock="false" draw="false" />
    <mark id="1126" name="Mark 2" group="Solent" lat="50.100000" lon="-1.100000" mob="false" lock="false" draw="false" />
  </marks>
  <routes>
    <route id="1300" name="Race 1">
      <mark id_mark="1044" pass="2" />
      <mark id_mark="1045" pass="2" />
    </route>
  </routes>
</marksdb>
"""

# The app's marks as the Race Officer import leaves them: no link to Expedition.
MARKS = [
    {"id": "O", "name": "Outer Distance Mark (Welsh Water)", "lat": "52 52.747N", "lon": "04 23.960W"},
    {"id": "1", "name": "Partington Marine", "lat": "52 52.700N", "lon": "04 24.300W"},
    {"id": "2", "name": "Firmhelm Marine", "lat": "52 52.400N", "lon": "04 25.580W"},        # moved
    {"id": "7", "name": "S&S Tyres", "lat": "52 52.840N", "lon": "04 23.570W"},
    {"id": "C", "name": "Causeway", "lat": "52 41.210N", "lon": "04 25.330W"},
    {"id": "AA", "name": 'Carreg Y Trai "corner" Aa', "lat": "52.795118", "lon": "-4.47205"},  # new
]


def marks_by_id(text):
    return {m.get("id"): dict(m.attrib) for m in em.file_marks(ET.fromstring(text))}


class PlanTests(unittest.TestCase):
    def plan(self, marks=MARKS, group="CHPSC", xml=XML):
        return em.plan(xml, marks, group)

    def test_mark_codes(self):
        self.assertEqual(em.mark_code("PSC 1: Partington Marine"), "1")
        self.assertEqual(em.mark_code("PSC O"), "O")
        self.assertEqual(em.mark_code("Causeway"), "CAUSEWAY")
        self.assertEqual(em.mark_code("  "), "")

    def test_matches_by_code_and_name_within_the_group(self):
        _, result = self.plan()
        self.assertEqual(result["links"]["1"]["id"], "1044")       # "PSC 1: Partington Marine" is mark 1
        self.assertEqual(result["links"]["O"]["id"], "1043")       # "PSC O" is O
        self.assertEqual(result["links"]["7"]["id"], "1050")       # "PSC 7: S&S Tyres"
        self.assertEqual(result["links"]["C"]["id"], "1055")       # "Causeway" in CHPSC, not the Solent one
        self.assertEqual(result["updated"], ["2"])
        self.assertEqual(result["added"], ["AA"])
        self.assertEqual(sorted(result["unchanged"]), ["1", "7", "C", "O"])

    def test_moved_mark_keeps_its_expedition_name(self):
        text, _ = self.plan()
        after = marks_by_id(text)["1045"]
        self.assertEqual((after["name"], after["lat"], after["lon"]), ("PSC 2", "52.873333", "-4.426333"))
        self.assertEqual(after["lock"], "true")                # other attributes kept

    def test_added_mark(self):
        text, _ = self.plan()
        new = marks_by_id(text)["1301"]                        # after the highest id, routes included
        self.assertEqual(new, {"id": "1301", "name": 'AA: Carreg Y Trai "corner" Aa', "group": "CHPSC",
                               "lat": "52.795118", "lon": "-4.472050", "mob": "false", "lock": "false",
                               "draw": "false"})
        # On its own line, indented like the others, just before </marks>.
        self.assertIn('\n    <mark id="1301" name="AA: Carreg Y Trai &quot;corner&quot; Aa" group="CHPSC"', text)
        self.assertIn('draw="false" />\n  </marks>', text)

    def test_nothing_else_in_the_file_changes(self):
        text, _ = self.plan()
        before, after = XML.splitlines(), text.splitlines()
        changed = [line for line in after if line not in before]
        self.assertEqual(len(changed), 2)                      # mark 2's line, and the new AA line
        self.assertEqual(len(after), len(before) + 1)
        self.assertIn('<mark id_mark="1045" pass="2" />', text)  # routes untouched
        self.assertIn('lat="50.100000"', text)                 # the Solent group untouched

    def test_rounding_is_not_a_change(self):
        # Expedition keeps six decimals of a degree, the app three of a minute:
        # a mark only imported and saved back is left exactly as it was.
        marks = [{"id": "1", "name": "PSC 1: Partington Marine", "lat": "52 52.700N", "lon": "04 24.300W"},
                 {"id": "O", "name": "PSC O", "lat": "52 52.747N", "lon": "04 23.960W"}]
        text, result = self.plan(marks=marks)
        self.assertEqual(text, XML)
        self.assertEqual(result["updated"], [])

    def test_mark_imported_from_expedition_and_renamed_in_the_app(self):
        # Imported as "PSC 1: Partington Marine" (expedition_name), then renamed here.
        marks = [{"id": "PSC1", "name": "PSC 1: Partington", "lat": "52 52.700N", "lon": "04 24.300W",
                  "expedition_id": "1044", "expedition_group": "CHPSC",
                  "expedition_name": "PSC 1: Partington Marine"}]
        text, result = self.plan(marks=marks)
        self.assertEqual(marks_by_id(text)["1044"]["name"], "PSC 1: Partington")
        self.assertEqual(result["updated"], ["PSC1"])
        self.assertEqual(result["links"]["PSC1"], {"id": "1044", "name": "PSC 1: Partington"})

    def test_names_differing_by_nature_are_never_copied(self):
        # A Race Officer mark linked by an earlier save: its own name, no expedition_name.
        marks = [{"id": "1", "name": "Partington Marine", "lat": "52 52.700N", "lon": "04 24.300W",
                  "expedition_id": "1044", "expedition_group": "CHPSC"}]
        text, result = self.plan(marks=marks)
        self.assertEqual(text, XML)
        self.assertEqual(result["links"]["1"], {"id": "1044", "name": None})

    def test_renamed_in_expedition_too_keeps_expeditions_name(self):
        marks = [{"id": "PSC1", "name": "Renamed here", "lat": "52 52.700N", "lon": "04 24.300W",
                  "expedition_id": "1044", "expedition_group": "CHPSC", "expedition_name": "PSC 1 old name"}]
        text, _ = self.plan(marks=marks)
        self.assertEqual(marks_by_id(text)["1044"]["name"], "PSC 1: Partington Marine")

    def test_link_to_another_group_does_not_move_that_mark(self):
        marks = [{"id": "C", "name": "Causeway", "lat": "52 41.210N", "lon": "04 25.330W",
                  "expedition_id": "1124", "expedition_group": "Solent"}]
        text, result = self.plan(marks=marks)
        self.assertEqual(result["links"]["C"]["id"], "1055")
        self.assertEqual(marks_by_id(text)["1124"]["lat"], "50.000000")

    def test_new_group(self):
        text, result = self.plan(group="Pwllheli 2026")
        self.assertEqual(len(result["added"]), len(MARKS))
        self.assertEqual(sum(m["group"] == "Pwllheli 2026" for m in marks_by_id(text).values()), len(MARKS))

    def test_two_app_marks_never_share_an_expedition_mark(self):
        marks = [{"id": "1", "name": "A", "lat": "52.9", "lon": "-4.4"},
                 {"id": "X1", "name": "PSC 1: Partington Marine", "lat": "52.9", "lon": "-4.4"}]
        _, result = self.plan(marks=marks)
        self.assertNotEqual(result["links"]["1"]["id"], result["links"]["X1"]["id"])

    def test_start_and_finish_line_centres_are_never_saved(self):
        # From a Race Officer v1.022 import: START and FIN are places on lines, not marks.
        marks = MARKS + [{"id": "START", "name": "Start", "lat": "52.88059", "lon": "-4.40017", "line": "start"},
                         {"id": "FIN", "name": "Middle of the finish line", "lat": "52.88059", "lon": "-4.40017",
                          "line": "finish"}]
        text, result = self.plan(marks=marks)
        self.assertEqual(result["skipped"], ["START", "FIN"])
        self.assertNotIn("START", result["links"])
        self.assertNotIn("Start", text.replace("PSC", ""))
        self.assertNotIn("finish line", text)
        # Also from an import made before the "line" tag was recorded.
        _, result = self.plan(marks=[{"id": "FIN", "name": "Middle of the finish line", "lat": "52.9", "lon": "-4.4"}])
        self.assertEqual(result["skipped"], ["FIN"])

    def test_errors(self):
        for xml, group, message in [(XML, " ", "choose an Expedition group"),
                                    ("<gpx></gpx>", "CHPSC", "not an Expedition marks file"),
                                    ("<marksdb><marks>", "CHPSC", "not valid XML")]:
            with self.assertRaises(em.SaveError) as caught:
                em.plan(xml, MARKS, group)
            self.assertIn(message, str(caught.exception))
        with self.assertRaises(em.SaveError):
            em.plan(XML, [{"id": "Z", "name": "Z", "lat": "somewhere", "lon": "-4.4"}], "CHPSC")


class SaveApiTests(AppTestCase):
    def setUp(self):
        super().setUp()
        (self.dir / "marks.xml").write_text(XML, encoding="utf-8", newline="\n")
        self.write_json("marks.json", MARKS)
        self.running = False
        patch = mock.patch.object(em, "expedition_running", lambda: self.running)
        patch.start()
        self.addCleanup(patch.stop)

    def save(self, group="CHPSC"):
        return self.client.post("/api/expedition_marks/save", json={"group": group})

    def test_saves_into_the_file_with_a_backup(self):
        resp = self.save()
        data = resp.get_json()
        self.assertEqual(resp.status_code, 200, data)
        self.assertEqual((data["updated"], data["added"]), (["2"], ["AA"]))
        self.assertEqual(marks_by_id((self.dir / "marks.xml").read_text(encoding="utf-8"))["1045"]["lat"], "52.873333")
        backups = list((self.dir / "runtime" / "expedition_backups").glob("marks-*.xml"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), XML)

    def test_remembers_the_links_and_a_second_save_changes_nothing(self):
        self.save()
        links = {m["id"]: (m.get("expedition_id"), m.get("expedition_group"), m.get("expedition_name"))
                 for m in self.read_json("marks.json")}
        self.assertEqual(links["1"], ("1044", "CHPSC", None))     # named differently: names not linked
        self.assertEqual(links["AA"], ("1301", "CHPSC", None))
        data = self.save().get_json()
        self.assertEqual((data["updated"], data["added"], data["backup"]), ([], [], None))
        self.assertIn("PSC 1: Partington Marine", (self.dir / "marks.xml").read_text(encoding="utf-8"))

    def test_import_records_the_link(self):
        self.client.post("/api/expedition_marks/import", json={"group": "CHPSC", "replace": True})
        imported = {m["name"]: m for m in self.read_json("marks.json")}
        self.assertEqual((imported["PSC 2"]["expedition_id"], imported["PSC 2"]["expedition_name"]), ("1045", "PSC 2"))
        self.assertEqual(len(imported), 5)                            # not the route's marks

    def test_refused_while_expedition_is_running(self):
        self.running = True
        resp = self.save()
        self.assertEqual(resp.status_code, 409)
        self.assertIn("Close it", resp.get_json()["error"])
        self.assertEqual((self.dir / "marks.xml").read_text(encoding="utf-8"), XML)

    def test_missing_file_and_group(self):
        self.assertEqual(self.save(group="").status_code, 400)
        (self.dir / "marks.xml").unlink()
        self.assertIn("was not found", self.save().get_json()["error"])

    def test_saving_marks_keeps_the_expedition_link(self):
        marks = [dict(MARKS[1], expedition_id="1044", expedition_group="CHPSC"), MARKS[0]]
        self.client.post("/api/marks", json={"marks": marks})
        saved = self.read_json("marks.json")
        self.assertEqual((saved[0]["expedition_id"], saved[0]["expedition_group"]), ("1044", "CHPSC"))
        self.assertNotIn("expedition_id", saved[1])

    def test_groups_and_import_ignore_the_marks_in_routes(self):
        groups = {g["name"]: g["count"] for g in self.client.get("/api/expedition_marks/groups").get_json()["groups"]}
        self.assertEqual(groups, {"CHPSC": 5, "Solent": 2})    # no "(no group)" from the route's marks


if __name__ == "__main__":
    unittest.main()
