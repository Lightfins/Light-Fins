"""
Submits applications to both backends' code and reads the PDF back.
Run from the repo root: python -m unittest discover tests
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

from pypdf import PdfReader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "backend")]
os.chdir(ROOT)

import server
from pdf_service import FormDataError, PDFService

WIZARD_TEMPLATE = "backend/assets/TR4407-SDM-MP40-SANLAM-INDIVIDUAL-VALUE-FUNERAL-PLA-ELECTRONIC upd.pdf"
WIZARD_MAPPING = "backend/pdf_fill/mapping.json"
SERVER_TEMPLATE = "Sanlam application.pdf"
SERVER_MAPPING = "execution/mapping.json"

# What WizardContainer.jsx holds after the required questions are answered
WIZARD_DATA = {
    "flow": {"popiaAccepted": True},
    "complianceChecklist": {"advice": {"q2a_policyNameAndType": "YES", "q2b_premium": "NO"}},
    "policyholder": {
        "firstNames": "Nomsa", "surname": "Dlamini", "idNumber": "9001015000087",
        "birthDate": "1990-01-31", "gender": "F",
        "telephoneNumbers": {"cellphone": "+27 82 555 1234", "email": "nomsa@example.com"},
    },
    "livesCovered": {
        "principal": {"premium": "0"}, "spouse": {"enabled": False},
        "children": [{"firstNames": "Thabo", "surname": "", "idNumber": "", "premium": "0"}],
        "parents": [], "widerFamily": [],
    },
    "beneficiaries": [{"firstNames": "Sipho", "surname": "Dlamini", "idNumber": "", "relationship": "Brother", "share": "100"}],
}


def filled_fields(path):
    fields = PdfReader(path).get_fields()
    return {k: str(v["/V"]) for k, v in fields.items() if v.get("/V") not in (None, "", "/Off")}


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.service = PDFService(WIZARD_TEMPLATE, WIZARD_MAPPING)
        self.data = copy.deepcopy(WIZARD_DATA)

    def fill(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.pdf")
            self.service.fill_pdf(self.data, path)
            self.assertEqual(len(PdfReader(path).pages), 16)
            return filled_fields(path)

    def test_only_the_answers_given_are_printed_and_in_their_own_boxes(self):
        self.assertEqual(self.fill(), {
            "undefined_11": "Nomsa", "undefined_12": "Dlamini", "D": "9001015000087",
            "Policyholder": "19900131", "Group021": "/Choice2",
            "Cellphone": "0825551234", "Email": "nomsa@example.com",
            "Group008": "/Choice1", "Group009": "/Choice2",
            "1": "Thabo",
            "1_4": "Sipho", "Surname_5": "Dlamini", "Relationship_2": "Brother", "Percent": "100",
        })

    def test_the_selected_option_is_the_one_shown(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.pdf")
            self.service.fill_pdf(self.data, path)
            shown = [
                widget["/AS"]
                for annot in PdfReader(path).pages[6]["/Annots"]
                for widget in [annot.get_object()]
                if "/Parent" in widget and widget["/Parent"].get("/T") == "Group021"
            ]
        self.assertEqual(sorted(shown), ["/Choice2", "/Off"])

    def test_a_removed_spouse_is_not_printed(self):
        self.data["livesCovered"]["spouse"] = {"enabled": False, "firstNames": "Removed"}
        self.assertNotIn("Removed", self.fill().values())
        self.data["livesCovered"]["spouse"]["enabled"] = True
        self.assertEqual(self.fill()["Spouse Category"], "Removed")

    def test_data_that_does_not_fit_is_refused_instead_of_cut(self):
        for change in (
            lambda d: d["policyholder"].update(firstNames="N" * 32),
            lambda d: d["policyholder"].update(idNumber="90010150000871"),
            lambda d: d["policyholder"].update(birthDate="31/01/1990"),
            lambda d: d["policyholder"].update(gender="X"),
            lambda d: d["livesCovered"].update(children=[{"firstNames": "C"}] * 9),
        ):
            self.data = copy.deepcopy(WIZARD_DATA)
            change(self.data)
            with self.assertRaises(FormDataError):
                self.fill()


class ServerTests(unittest.TestCase):
    ANSWERS = {"name": "Nomsa Dlamini", "age": 30, "id": "9001015000087", "cover": "R20,000", "plan": "value"}

    def fill(self, answers):
        with tempfile.TemporaryDirectory() as folder:
            data, out = os.path.join(folder, "data.json"), os.path.join(folder, "out.pdf")
            with open(data, "w") as f:
                json.dump(server.build_application(answers), f)
            subprocess.run([sys.executable, "execution/fill_sanlam_pdf.py", SERVER_TEMPLATE, data, SERVER_MAPPING, out],
                           check=True, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            return filled_fields(out)

    def test_nothing_is_invented(self):
        self.assertEqual(self.fill(self.ANSWERS), {
            "undefined_11": "Nomsa", "undefined_12": "Dlamini", "D": "9001015000087",
            "Name of Prospective Policyholder": "Nomsa Dlamini", "Monthly Premium R": "80",
        })

    def test_family_is_listed_without_made_up_people_or_a_guessed_premium(self):
        filled = self.fill({**self.ANSWERS, "family": {"aunt": 2, "gogo": 0}})
        self.assertEqual([filled.get("Relationship"), filled.get("undefined_115"), filled.get("undefined_119")], ["Aunt", "Aunt", None])
        self.assertNotIn("Monthly Premium R", filled)

    def test_premium_uses_the_plan_and_any_thousands_separator(self):
        for cover in ("R20,000", "R20 000", "R20\u00a0000", "20000"):
            self.assertEqual(server.calculate_principal_premium({**self.ANSWERS, "cover": cover}), "80")
        self.assertEqual(server.calculate_principal_premium({**self.ANSWERS, "plan": "all_in_one"}), "250")

    def test_more_family_than_rows_is_refused(self):
        with self.assertRaises(ValueError):
            server.build_application({**self.ANSWERS, "family": {"aunt": 9}})


class MappingTests(unittest.TestCase):
    def check(self, template, names):
        missing = set(names) - set(PdfReader(template).get_fields())
        self.assertEqual(missing, set(), "mapped to boxes that are not on the form")
        self.assertEqual(len(names), len(set(names)), "two answers share one box")

    def test_wizard_mapping_matches_the_form(self):
        with open(WIZARD_MAPPING) as f:
            self.check(WIZARD_TEMPLATE, [field["pypdf_name"] for field in json.load(f).values()])

    def test_server_mapping_matches_the_form(self):
        with open(SERVER_MAPPING, encoding="utf-8") as f:
            self.check(SERVER_TEMPLATE, [name for key, name in json.load(f).items() if not key.startswith("_")])


if __name__ == "__main__":
    unittest.main()
