"""Standalone test suite for v9-K Skill: 22 positive, negative, Probe 0~5 regression, and verify tests."""
from __future__ import annotations
import csv, hashlib, json, sqlite3, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from cleaning import measure, safe_left_join
from delivery import build
from guardrails import adapt_result_to_contract, ensure_disjoint_dirs
from profile_inputs import initialize
from clean_kit import verify_delivery
from units_engine import canonical_unit, resolve_conversion_fraction


def _make_xlsx(path: Path) -> None:
    """Create minimal valid .xlsx (pure stdlib zipfile) with sharedStrings + uncached formula."""
    ns_ct = "http://schemas.openxmlformats.org/package/2006/content-types"
    ns_rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    ns_ss = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    parts = {
        "[Content_Types].xml": f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{ns_ct}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>',
        "_rels/.rels": f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{ns_rel}"><Relationship Id="rId1" Type="{ns_r}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{ns_ss}" xmlns:r="{ns_r}"><sheets><sheet name="Assay" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{ns_rel}"><Relationship Id="rId1" Type="{ns_r}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{ns_r}/sharedStrings" Target="sharedStrings.xml"/></Relationships>',
        "xl/sharedStrings.xml": f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{ns_ss}" count="4" uniqueCount="4"><si><t>id</t></si><si><t>val</t></si><si><t>X1</t></si><si><t>X2</t></si></sst>',
        "xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns_ss}"><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row><row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>12.5</v></c></row><row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><f>B2*2</f></c></row></sheetData></worksheet>',
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for k, v in parts.items():
            zf.writestr(k, v)


class TestUnitsAndParsing(unittest.TestCase):
    def test_01_scientific_notation_zero_guard_and_thousands_comma(self):
        r1 = measure("1.20×10⁻³", scale="1000", digits=2)
        self.assertTrue(r1["valid"] and r1["value"] == "1.20")
        r2 = measure("1,250.5", decimal=".", digits=1)
        self.assertTrue(r2["valid"] and r2["value"] == "1250.5")
        r0 = measure("0", marks={"0": "nd", "ND": "nd"}, zero="zero")
        self.assertTrue(r0["valid"] and r0["flag"] == "zero")
        r0_doc = measure("0", marks={"0": "nd"}, documented_zero_code=True)
        self.assertFalse(r0_doc["valid"])
        self.assertEqual(r0_doc["flag"], "nd")

    def test_02_units_no_prefix_ton_and_ratio_isolation(self):
        self.assertIsNone(resolve_conversion_fraction("ft", "g"))
        self.assertIsNone(resolve_conversion_fraction("pt", "kg"))
        self.assertIsNone(resolve_conversion_fraction("ct", "mg"))
        self.assertIsNone(resolve_conversion_fraction("%", "mg/L"))
        self.assertIsNone(resolve_conversion_fraction("ppm", "mg/L"))
        self.assertIsNone(resolve_conversion_fraction("%", "ppm"))
        self.assertEqual(resolve_conversion_fraction("mg/L", "ug/L")[0].numerator, 1000)

    def test_03_exact_fraction_fahrenheit_boundary_no_false_high(self):
        r_boil = measure("212 °F", auto_units=True, target_unit="C", high="100", digits=2)
        self.assertTrue(r_boil["valid"])
        self.assertEqual((r_boil["value"], r_boil["flag"]), ("100.00", "ok"))
        r_freeze = measure("32 °F", auto_units=True, target_unit="C", low="0", digits=2)
        self.assertTrue(r_freeze["valid"])
        self.assertEqual((r_freeze["value"], r_freeze["flag"]), ("0.00", "ok"))
        self.assertEqual(resolve_conversion_fraction("J/(mol·K)", "kJ/(mol·K)")[0].numerator, 1)
        self.assertEqual(resolve_conversion_fraction("mg/L/d", "ug/L/d")[0].numerator, 1000)

    def test_04_unicode_unit_equivalence_and_dual_sided_expressions(self):
        self.assertEqual(canonical_unit("℃"), canonical_unit("°C"))
        self.assertEqual(canonical_unit("µg/L"), canonical_unit("μg/L"))
        r_eq = measure("25.0 ℃", auto_units=True, target_unit="K", col_unit="°C", digits=2)
        self.assertTrue(r_eq["valid"] and r_eq["value"] == "298.15")
        r_dual_u = measure("25.0 ℃ ± 0.5 ℃", auto_units=True, target_unit="K", digits=2)
        self.assertTrue(r_dual_u["valid"] and r_dual_u["value"] == "298.15 ± 0.50")
        r_dual_i = measure("10 mg/L – 20 mg/L", auto_units=True, target_unit="ug/L", digits=0)
        self.assertTrue(r_dual_i["valid"] and r_dual_i["value"] == "10000 – 20000")

    def test_05_sample_id_not_eaten_as_unit(self):
        r1 = measure("12C", auto_units=True, target_unit="K")
        self.assertFalse(r1["valid"])
        self.assertEqual(r1["flag"], "review")
        r2 = measure("10A", auto_units=True, target_unit="mA")
        self.assertFalse(r2["valid"])

    def test_06_inline_unit_conflict_and_bound_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "u.csv").write_text("id,val,u\n1,1.20×10⁻³ mg/L,\n2,< 0.50 mg/L,\n3,5.0 mW,MW\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "u.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"],
                "fields": {"val": {"source": "val", "rule_id": "U1", "unit_column": "u",
                                   "units": {"mg/L": "1000", "µg/L": "1", "mW": "0.001", "MW": "1000000"},
                                   "target_unit": "µg/L", "digits": 2, "preserve_censored_bound": True}},
            }), encoding="utf-8")
            build(sp, out, inp)
            with (out / "cleaned.csv").open(encoding="utf-8") as fh:
                rows = {r["id"]: r for r in csv.DictReader(fh)}
            self.assertEqual(rows["1"]["val"], "1.20")
            self.assertEqual((rows["2"]["val"], rows["2"]["val_flag"], rows["2"]["val_bound"]), ("", "below_lod", "<500.00"))
            self.assertEqual(rows["3"]["val_flag"], "review")

    def test_07_unitless_under_auto_units_without_unit_column_is_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "d.csv").write_text("id,val\n1,10.0\n2,10.0 mg/L\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "d.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"],
                "fields": {"val": {"source": "val", "rule_id": "U2", "auto_units": True, "target_unit": "ug/L", "digits": 1}},
            }), encoding="utf-8")
            build(sp, out, inp)
            with (out / "cleaned.csv").open(encoding="utf-8") as fh:
                rows = {r["id"]: r for r in csv.DictReader(fh)}
            self.assertEqual((rows["1"]["val"], rows["1"]["val_flag"]), ("", "review"))
            self.assertEqual((rows["2"]["val"], rows["2"]["val_flag"]), ("10000.0", "ok"))

    def test_08_date_parsing_and_ambiguous_isolation(self):
        self.assertEqual(measure("15-Mar-2024", field_type="date")["value"], "2024-03-15")
        d_amb = measure("03/04/2024", field_type="date")
        self.assertEqual((d_amb["flag"], d_amb["reason"]), ("review", "AMBIGUOUS_DATE"))

    def test_09_pure_stdlib_xlsx_and_uncached_formula(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            _make_xlsx(inp / "assay.xlsx")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "assay.xlsx", "sheet": "Assay"}],
                "key": ["id"], "keep": ["id"],
                "fields": {"val": {"source": "val", "rule_id": "X1", "digits": 1}},
            }), encoding="utf-8")
            build(sp, out, inp)
            with (out / "cleaned.csv").open(encoding="utf-8") as fh:
                rows = {r["id"]: r for r in csv.DictReader(fh)}
            self.assertEqual((rows["X1"]["val"], rows["X1"]["val_flag"]), ("12.5", "ok"))
            self.assertEqual((rows["X2"]["val"], rows["X2"]["val_flag"]), ("", "review"))


class TestWorkflowInitAndContracts(unittest.TestCase):
    def test_10_init_never_auto_switches_multitable_or_misclassifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, work, out = t / "in", t / "w", t / "out"
            inp.mkdir()
            (inp / "water.csv").write_text("sample_id,turbidity,colony_count\nS1,3.2,45\n", encoding="utf-8")
            (inp / "site.csv").write_text("site_id,name\nA,North\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "C10", "output_contract": {"cleaned_table": "cleaned.csv"}}), encoding="utf-8")
            res = initialize(inp, work, output_dir=out)
            spec = json.loads((work / "clean-spec.json").read_text(encoding="utf-8"))
            summary_md = (work / "profile-summary.md").read_text(encoding="utf-8")
            self.assertNotIn("tables", spec)
            self.assertIn("turbidity", summary_md)
            self.assertIn("colony_count", summary_md)
            self.assertIsNone(res["early_checkpoint"])
            self.assertFalse((out / "result.json").exists())
            self.assertTrue((work / "corpus-digest.md").stat().st_size <= 32 * 1024)

    def test_11_early_checkpoint_clean_and_replaced_on_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, work, out = t / "in", t / "w", t / "out"
            inp.mkdir()
            (inp / "d.csv").write_text("id,v\n1,2.5\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({
                "case_id": "C11",
                "output_contract": {"type": "object", "properties": {"case_id": {}, "status": {}, "cleaned_table": {}}, "additionalProperties": False},
            }), encoding="utf-8")
            res = initialize(inp, work, output_dir=out)
            self.assertIsNotNone(res["early_checkpoint"])
            ckpt = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertNotIn("_early_checkpoint", ckpt)
            self.assertEqual(set(ckpt.keys()), {"case_id", "status"})
            self.assertEqual(verify_delivery(inp, out, work_dir=work)["exit_code"], 1)
            sp = work / "clean-spec.json"
            spec = json.loads(sp.read_text(encoding="utf-8"))
            spec["key"], spec["keep"], spec["fields"] = ["id"], ["id"], {"v": {"source": "v", "rule_id": "V1"}}
            sp.write_text(json.dumps(spec), encoding="utf-8")
            build(sp, out, inp, inp / "case.json")
            self.assertEqual(verify_delivery(inp, out, work_dir=work)["exit_code"], 0)
            final_res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(final_res["status"], "success")
            self.assertTrue(set(final_res.keys()).issubset({"case_id", "status", "cleaned_table"}))

    def test_12_cross_decimal_consistent_superset_and_numeric_equivalence(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "dot.csv").write_text("id,a,b\nS1,1.5,2.50\n", encoding="utf-8")
            (inp / "com.csv").write_text('id,a,b\nS1,"1,50",\n', encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".",
                "sources": [{"path": "dot.csv", "encoding": "utf-8", "sep": ",", "skip": 0, "decimal": "."},
                            {"path": "com.csv", "encoding": "utf-8", "sep": ",", "skip": 0, "decimal": ","}],
                "key": ["id"], "keep": ["id"],
                "dedupe": {"rule": "D_SUP", "tie_breaker": "consistent_superset"},
                "fields": {"a": {"source": "a", "rule_id": "A1", "digits": 2},
                           "b": {"source": "b", "rule_id": "B1", "digits": 2}},
            }), encoding="utf-8")
            summary = build(sp, out, inp)
            self.assertEqual(summary["removed_rows"], 1)
            with (out / "cleaned.csv").open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual((rows[0]["a"], rows[0]["a_flag"], rows[0]["b"], rows[0]["b_flag"]), ("1.50", "ok", "2.50", "ok"))

    def test_13_order_independent_dedupe_and_reproduce_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, o1, o2, rep = t / "in", t / "o1", t / "o2", t / "rep"
            inp.mkdir()
            (inp / "a.csv").write_text("id,v\n001,1.25\n001,\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"], "dedupe": {"rule": "D1", "tie_breaker": "most_complete"},
                "fields": {"v": {"source": "v", "rule_id": "V1", "digits": 2}},
            }), encoding="utf-8")
            build(sp, o1, inp)
            proc = subprocess.run([sys.executable, "-B", str(o1 / "reproduce_clean.py"), str(inp), str(rep)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(hashlib.sha256((o1 / "cleaned.csv").read_bytes()).hexdigest(),
                             hashlib.sha256((rep / "cleaned.csv").read_bytes()).hexdigest())
            (inp / "a.csv").write_text("id,v\n001,\n001,1.25\n", encoding="utf-8")
            build(sp, o2, inp)
            self.assertEqual((o1 / "cleaned.csv").read_text(encoding="utf-8"), (o2 / "cleaned.csv").read_text(encoding="utf-8"))

    def test_14_multitable_tables_mode_and_reproduce(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out, rep = t / "in", t / "out", t / "rep"
            inp.mkdir()
            (inp / "chem.csv").write_text("id,val\nS1,1.5 mg/L\n", encoding="utf-8")
            (inp / "site.csv").write_text("site_id,elev\nA1,120.5\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".",
                "tables": [
                    {"name": "chem", "sources": [{"path": "chem.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                     "key": ["id"], "keep": ["id"], "fields": {"val": {"source": "val", "rule_id": "C1", "auto_units": True, "target_unit": "ug/L", "digits": 1}}},
                    {"name": "site", "sources": [{"path": "site.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                     "key": ["site_id"], "keep": ["site_id"], "fields": {"elev": {"source": "elev", "rule_id": "S1", "digits": 1}}},
                ],
            }), encoding="utf-8")
            build(sp, out, inp)
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 0)
            proc = subprocess.run([sys.executable, "-B", str(out / "reproduce_clean.py"), str(inp), str(rep)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((out / "cleaned" / "chem_cleaned.csv").read_bytes(), (rep / "cleaned" / "chem_cleaned.csv").read_bytes())

    def test_15_dynamic_sqlite_and_utf16(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "u16.tsv").write_bytes("id\tv\nA1\t1.5\n".encode("utf-16"))
            db = sqlite3.connect(inp / "m.sqlite")
            db.execute("CREATE TABLE t1 (id TEXT, v TEXT)")
            db.execute("INSERT INTO t1 VALUES ('B1', '2.5')")
            db.commit()
            db.close()
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".",
                "sources": [{"path": "u16.tsv", "encoding": "utf-16", "sep": "\t", "skip": 0}, {"path": "m.sqlite", "table": "t1"}],
                "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1", "digits": 2}},
            }), encoding="utf-8")
            build(sp, out, inp)
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 0)

    def test_16_safe_left_join_blocks_many_to_many(self):
        joined = safe_left_join([{"id": "A", "v": 1}], [{"id": "A", "site": "S1"}], lambda r: r["id"])
        self.assertEqual(joined[0]["site"], "S1")
        with self.assertRaises(ValueError):
            safe_left_join([{"id": "A"}], [{"id": "A", "x": 1}, {"id": "A", "x": 2}], lambda r: r["id"])

    def test_17_schema_ref_and_additional_properties_false(self):
        case_obj = {
            "case_id": "C17",
            "output_contract": {
                "$defs": {"Res": {"type": "object", "properties": {"case_id": {}, "status": {}}, "additionalProperties": False}},
                "$ref": "#/$defs/Res",
            },
        }
        adapted = adapt_result_to_contract({"case_id": "C17", "status": "success", "extra": 123}, case_obj)
        self.assertEqual(adapted, {"case_id": "C17", "status": "success"})

    def test_18_dynamic_verify_custom_paths_nan_imputation_and_checknums(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "a.csv").write_text("id,v\n1,ND\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"],
                "fields": {"v": {"source": "v", "rule_id": "V1", "marks": {"ND": "nd"}}},
                "output_contract": {"cleaned_table": "custom_clean.csv", "change_log": "custom_log.csv",
                                    "record_map": "custom_map.csv", "quality_report": "custom_qr.json",
                                    "quality_report_md": "custom_report.md"},
            }), encoding="utf-8")
            build(sp, out, inp)
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 0)
            cf = out / "custom_clean.csv"
            orig_cf = cf.read_text(encoding="utf-8")
            cf.write_text(orig_cf.replace("1,,nd", "1,NaN,nd"), encoding="utf-8")
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 1)
            cf.write_text(orig_cf, encoding="utf-8")
            md = out / "custom_report.md"
            orig_md = md.read_text(encoding="utf-8")
            md.write_text(orig_md.replace("| Input Rows | 1 |", "| Input Rows | 999 |"), encoding="utf-8")
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 1)
            md.write_text(orig_md, encoding="utf-8")
            empty = t / "empty"
            empty.mkdir()
            self.assertEqual(verify_delivery(inp, empty)["exit_code"], 1)


class TestNegativeAndFailurePaths(unittest.TestCase):
    def test_19_disjoint_dirs_and_path_traversal_leave_no_partial_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            with self.assertRaises(ValueError):
                ensure_disjoint_dirs(inp, inp / "sub", out)
            (inp / "a.csv").write_text("id,v\n1,2.0\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1"}},
                "output_contract": {"cleaned_table": "../escape.csv"},
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                build(sp, out, inp)
            self.assertFalse(out.exists())
            out.mkdir()
            (out / "existing.txt").write_text("keep", encoding="utf-8")
            sp2 = t / "spec2.json"
            sp2.write_text(json.dumps({
                "input": ".", "sources": [{"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1"}},
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                build(sp2, out, inp)
            self.assertEqual([p.name for p in out.iterdir()], ["existing.txt"])

    def test_20_unresolved_dedupe_retained_as_review_never_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "a.csv").write_text("id,rev,v\n001,final,1.0\n001,final,2.0\n002,unknown,3.0\n002,final,4.0\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"],
                "dedupe": {"by": "rev", "priority": ["final", "draft"], "rule": "D1"},
                "fields": {"v": {"source": "v", "rule_id": "V1"}},
            }), encoding="utf-8")
            summary = build(sp, out, inp)
            self.assertEqual((summary["removed_rows"], summary["review_rows"]), (0, 4))

    def test_21_join_excess_rejects_unauthorized_ragged(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp); inp, out = t / "in", t / "out"; inp.mkdir()
            (inp / "bad.csv").write_text("id,v\n1,3,25\n2,4,50\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({"input": ".", "sources": [{"path": "bad.csv", "encoding": "utf-8", "sep": ",", "skip": 0, "decimal": ",", "join_excess": {"1": "v"}}],
                                      "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1"}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                build(sp, out, inp)
            self.assertFalse(out.exists())

    def test_22_corrupted_encoding_rejected_without_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp); inp, out = t / "in", t / "out"; inp.mkdir()
            (inp / "mojibake.csv").write_bytes("id,v\n1,1.0\n".encode("utf-8") + b"\xef\xbf\xbd")
            sp = t / "spec.json"
            sp.write_text(json.dumps({"input": ".", "sources": [{"path": "mojibake.csv", "sep": ",", "skip": 0}],
                                      "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1"}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                build(sp, out, inp)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
