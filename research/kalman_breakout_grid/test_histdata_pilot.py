import unittest
import tempfile
import zipfile
from pathlib import Path
from histdata_pilot import parse_stamp, parse_archive, Token, check_origin, hold_record, run

class HistDataTests(unittest.TestCase):
    def test_fixed_offset(self):
        self.assertEqual(parse_stamp("20240109 180000123").isoformat(),"2024-01-09T23:00:00.123000+00:00")
    def test_month_boundary(self):
        self.assertEqual(parse_stamp("20240131 235959999").isoformat(),"2024-02-01T04:59:59.999000+00:00")
    def test_bad_stamp(self):
        for s in ("20240201 000000000","20240109 180000","20240109 250000000"):
            with self.assertRaises(ValueError): parse_stamp(s)
    def test_token(self):
        p=Token();p.feed('<input id="tk" value="abc">')
        self.assertEqual(p.values,["abc"])
    def test_origin(self):
        for u in ("http://www.histdata.com/get.php","https://other.example/get.php"):
            with self.assertRaises(ValueError): check_origin(u)
    def archive(self,rows,name="DAT_ASCII_EURUSD_T_202401.csv"):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"a.zip"
            with zipfile.ZipFile(p,"w") as z: z.writestr(name,rows)
            return parse_archive(p)
    def test_select(self):
        a,n,d=self.archive("20240109 180000123,1.1,1.2,0\n20240109 180000123,1.1,1.2,0\n20240109 190000000,1.1,1.2,0\n")
        self.assertEqual((n,d,len(a["2024-01-09T23"]),len(a["2024-01-10T00"])),(3,1,2,1))
    def test_crossed(self):
        with self.assertRaises(ValueError): self.archive("20240109 180000123,1.2,1.1,0\n")
    def test_wrong_member(self):
        with self.assertRaises(ValueError): self.archive("x","other.csv")
    def test_unordered(self):
        with self.assertRaises(ValueError): self.archive("20240109 180000123,1,2,0\n20240109 180000122,1,2,0\n")

    def test_hold_diagnostic(self):
        self.assertEqual(hold_record(ValueError("non-ZIP response HOLD"),"ZIP_SIGNATURE")["reason"],"non-ZIP response HOLD")
        self.assertEqual(hold_record(ValueError("secret token example"),"PARSE_FORM")["reason"],"UNCLASSIFIED_REDACTED")
        self.assertEqual(hold_record(ValueError("x"),"CONTINUITY")["stage"],"CONTINUITY")

    def test_offline_complete_block(self):
        import json
        from datetime import datetime, timedelta
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            src=root/"source.zip"
            first=datetime(2024,1,9,18)
            lines=[(first+timedelta(minutes=i)).strftime("%Y%m%d %H%M%S")+"000,1.1,1.2,0\n" for i in range(180)]
            with zipfile.ZipFile(src,"w") as z: z.writestr("DAT_ASCII_EURUSD_T_202401.csv","".join(lines))
            stages=[]
            with patch("histdata_pilot.download",side_effect=AssertionError("network forbidden")):
                run(root/"out",source=src,progress=stages.append)
            report=json.loads((root/"out"/"manifest.json").read_text())
            self.assertEqual((report["history_ticks"],report["target_ticks"]),(120,60))
            self.assertEqual(report["acquisition"],"local_original_zip")
            self.assertEqual(stages,["SOURCE_HASH","PARSE_ARCHIVE","CONTINUITY","WRITE_REPORT"])
            self.assertEqual(len(list((root/"out").glob("*.csv"))),3)
