"""Standalone test suite for v7-I Skill: 12 positive, negative, and disk-verification tests."""
from __future__ import annotations
import csv, json, sqlite3, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from cleaning import measure, safe_left_join
from delivery import build
from profile_inputs import initialize
from clean_kit import verify_delivery


class TestV7Capabilities(unittest.TestCase):
    def test_scientific_notation_and_zero_guard(self):
        r1 = measure("1.20×10⁻³", scale="1000", digits=2)
        self.assertTrue(r1["valid"])
        self.assertEqual(r1["value"], "1.20")
        r0 = measure("0", marks={"0": "nd", "ND": "nd"}, zero="zero")
        self.assertTrue(r0["valid"])
        self.assertEqual(r0["flag"], "zero")
        r0_doc = measure("0", marks={"0": "nd"}, documented_zero_code=True)
        self.assertFalse(r0_doc["valid"])
        self.assertEqual(r0_doc["flag"], "nd")

    def test_inline_unit_conflict_and_bound_column(self):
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
            self.assertEqual(rows["2"]["val"], "")
            self.assertEqual(rows["2"]["val_flag"], "below_lod")
            self.assertEqual(rows["2"]["val_bound"], "<500.00")
            self.assertEqual(rows["3"]["val_flag"], "review")

    def test_censored_uncertainty_interval_and_date(self):
        u1 = measure("25.0 ± 0.5", scale="1", offset="273.15", digits=2)
        self.assertEqual(u1["value"], "298.15 ± 0.50")
        iv = measure("10 – 20", scale="1000", digits=0)
        self.assertEqual(iv["value"], "10000 – 20000")
        self.assertEqual(measure("15-Mar-2024", field_type="date")["value"], "2024-03-15")
        d_amb = measure("03/04/2024", field_type="date")
        self.assertEqual((d_amb["flag"], d_amb["reason"]), ("review", "AMBIGUOUS_DATE"))

    def test_cross_source_decimal_and_order_independent_dedupe(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, work, out1, out2 = t / "in", t / "w", t / "o1", t / "o2"
            inp.mkdir()
            (inp / "a.csv").write_text("id,v\n001,1.25\n001,\n", encoding="utf-8")
            (inp / "b.csv").write_text('id,v\n002,"2,50"\n', encoding="utf-8")
            initialize(inp, work)
            spec = {
                "input": ".",
                "sources": [
                    {"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0, "decimal": "."},
                    {"path": "b.csv", "encoding": "utf-8", "sep": ",", "skip": 0, "decimal": ","},
                ],
                "key": ["id"], "keep": ["id"],
                "dedupe": {"rule": "D1", "tie_breaker": "most_complete"},
                "fields": {"v": {"source": "v", "rule_id": "V1", "digits": 2}},
            }
            sp = work / "clean-spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            build(sp, out1, inp)
            (inp / "a.csv").write_text("id,v\n001,\n001,1.25\n", encoding="utf-8")
            build(sp, out2, inp)
            self.assertEqual((out1 / "cleaned.csv").read_text(encoding="utf-8"),
                             (out2 / "cleaned.csv").read_text(encoding="utf-8"))

    def test_dynamic_sqlite_and_utf16_multitable(self):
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
                "sources": [{"path": "u16.tsv", "encoding": "utf-16", "sep": "\t", "skip": 0},
                            {"path": "m.sqlite", "table": "t1"}],
                "key": ["id"], "keep": ["id"],
                "fields": {"v": {"source": "v", "rule_id": "V1", "digits": 2}},
            }), encoding="utf-8")
            build(sp, out, inp)
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 0)

    def test_init_profile_summary_and_case_prefill(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, work = t / "in", t / "w"
            inp.mkdir()
            (inp / "data.csv").write_text("id,v\n001,1.25\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "CASE-77", "status": "success"}), encoding="utf-8")
            res = initialize(inp, work)
            self.assertEqual(res["summary"], "profile-summary.md")
            self.assertTrue((work / "profile-summary.md").is_file())
            spec = json.loads((work / "clean-spec.json").read_text(encoding="utf-8"))
            self.assertEqual(spec["output_contract"]["result"]["metadata"]["case_id"], "CASE-77")

    def test_safe_left_join_blocks_many_to_many(self):
        joined = safe_left_join([{"id": "A", "v": 1}], [{"id": "A", "site": "S1"}], lambda r: r["id"])
        self.assertEqual(joined[0]["site"], "S1")
        with self.assertRaises(ValueError):
            safe_left_join([{"id": "A"}], [{"id": "A", "x": 1}, {"id": "A", "x": 2}], lambda r: r["id"])

    def test_disk_verify_catches_tampering_and_imputation(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "a.csv").write_text("id,v\n1,ND\n", encoding="utf-8")
            (inp / "case.json").write_text(json.dumps({"case_id": "C9"}), encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "a.csv", "encoding": "utf-8", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"],
                "fields": {"v": {"source": "v", "rule_id": "V1", "marks": {"ND": "nd"}}},
                "output_contract": {"cleaned_table": "cleaned.csv", "change_log": "change-log.csv",
                                    "record_map": "record-map.csv", "quality_report": "quality-report.json",
                                    "result": {"path": "result.json", "metadata": {"case_id": "C9", "status": "success"}, "links": {"cleaned_table": "cleaned_table"}}},
            }), encoding="utf-8")
            build(sp, out, inp)
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 0)
            # Tamper change-log to simulate silent imputation
            cl = out / "change-log.csv"
            cl.write_text(cl.read_text(encoding="utf-8").replace(",ND,,", ",ND,0.0,"), encoding="utf-8")
            self.assertEqual(verify_delivery(inp, out)["exit_code"], 1)


class TestNegativeAndFailurePaths(unittest.TestCase):
    def test_path_traversal_and_nonempty_output_leave_no_partial_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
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

    def test_unresolved_dedupe_retained_as_review_never_deleted(self):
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

    def test_join_excess_only_explicit_row_and_rejects_unauthorized_ragged(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "bad.csv").write_text("id,v\n1,3,25\n2,4,50\n", encoding="utf-8")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".",
                "sources": [{"path": "bad.csv", "encoding": "utf-8", "sep": ",", "skip": 0, "decimal": ",", "join_excess": {"1": "v"}}],
                "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1"}},
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                build(sp, out, inp)
            self.assertFalse(out.exists())

    def test_corrupted_encoding_rejected_without_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            inp, out = t / "in", t / "out"
            inp.mkdir()
            (inp / "mojibake.csv").write_bytes("id,v\n1,1.0\n".encode("utf-8") + b"\xef\xbf\xbd")
            sp = t / "spec.json"
            sp.write_text(json.dumps({
                "input": ".", "sources": [{"path": "mojibake.csv", "sep": ",", "skip": 0}],
                "key": ["id"], "keep": ["id"], "fields": {"v": {"source": "v", "rule_id": "V1"}},
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                build(sp, out, inp)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
