import copy
import unittest
import source_gate as g

RAW = b"project-authored synthetic raw"
CANON = b"project-authored synthetic canonical"
RECORD = dict(asset_id="test-only", source="Reactome", version="fixture",
              asset_name="fixture", release_doi="test-only-not-real-doi",
              release_record="https://zenodo.org/test", terms_url="https://reactome.org/license/",
              download_url="https://download.reactome.org/test",
              license="CC0-1.0", commercial_allowed=True, redistribution_allowed=True,
              derivatives_allowed=True, attribution="test", scope="synthetic unit test only",
              review_ref="test-only", review_status="APPROVED",
              raw_sha256=g.digest(RAW), canonical_sha256=g.digest(CANON))
POLICY = dict(schema_version=1, default="DENY", external_ingestion_enabled=True, assets=[RECORD])


class GateTests(unittest.TestCase):
    def check(self, policy=POLICY, asset_id="test-only", source="Reactome", version="fixture",
              raw=RAW, canon=CANON):
        return g.authorize(policy, asset_id, source, version, raw, canon)

    def test_control(self):
        self.assertEqual(self.check()["raw_sha256"], g.digest(RAW))

    def test_repository_denies_all(self):
        report = g.report()
        self.assertFalse(report["external_ingestion_enabled"])
        indexed = g.index_policy(g.unique_json(g.POLICY_PATH.read_bytes()))
        self.assertEqual(report["candidate_assets"], len(indexed))
        self.assertTrue({"reactome-v98-ensembl-all-levels", "go-2024-01-17-human-gaf",
                         "reactome-v98-human-gmt"} <= set(indexed))
        self.assertEqual(report["approved_assets"], 0)
        for aid in (*indexed, "test-only"):
            with self.assertRaises(ValueError):
                g.authorize_repository_asset(aid, "Reactome", "98", RAW, CANON)

    def test_global_disabled(self):
        with self.assertRaises(ValueError):
            self.check({**POLICY, "external_ingestion_enabled":False})

    def test_unknown_and_identity(self):
        for kw in (dict(asset_id="unknown"), dict(source="GO"), dict(version="different")):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.check(**kw)

    def test_byte_tampering(self):
        for kw in (dict(raw=RAW+b"!"), dict(canon=CANON+b"!")):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.check(**kw)

    def test_rights_and_license(self):
        for patch in (dict(commercial_allowed=False), dict(redistribution_allowed=None),
                      dict(derivatives_allowed="true"), dict(license="CC-BY-NC-4.0"),
                      dict(review_status="CANDIDATE"), dict(attribution=""),
                      dict(raw_sha256=None), dict(review_ref=None), dict(release_doi="")):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.check({**POLICY, "assets":[{**RECORD, **patch}]})

    def test_url_restrictions(self):
        for url in ("http://reactome.org/test","https://reactome.org.evil.invalid/test",
                    "https://reactome.org@evil.invalid/test","https://reactome.org:999/test",
                    "https://reactome.org/test#fragment", "https://evil.invalid/test"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.check({**POLICY,"assets":[{**RECORD,"download_url":url}]})

    def test_duplicate_keys_and_ids(self):
        with self.assertRaises(ValueError):
            g.unique_json(b'{"x":1,"x":2}')
        with self.assertRaises(ValueError):
            self.check({**POLICY,"assets":[RECORD,copy.deepcopy(RECORD)]})

    def test_schema_fails_closed(self):
        for patch in (dict(schema_version=99),dict(default="ALLOW"),dict(external_ingestion_enabled=1)):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.check({**POLICY,**patch})

if __name__ == "__main__":
    unittest.main()
