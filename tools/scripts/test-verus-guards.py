#!/usr/bin/env python3
"""Test the Verus upgrade's erasure and trust checks without a solver."""
import runpy
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
erasure = runpy.run_path(str(HERE / "erasure-check.py"))
strip_ghost = erasure["strip_ghost"]
tokenize = erasure["tokenize"]
check_trust = runpy.run_path(str(HERE / "check-verus-trust.py"))["check"]
EXEC = "fn f() -> u8 { 1 }"
PROPHECY = "#[verifier::prophetic]"
GHOST = "open spec fn wf() -> bool { true }"


class Erasure(unittest.TestCase):
    def test_only_verifier_attributes_on_ghost_items_disappear(self):
        for decl in (GHOST, "spec fn wf() -> bool;", "pub proof fn lemma() {}"):
            with self.subTest(decl=decl):
                attr = "#[verifier::rlimit(100)] " + PROPHECY
                self.assertEqual(strip_ghost(f"{attr} {decl} {EXEC}"), tokenize(EXEC))

    def test_visible_edits_survive_erasure(self):
        for twin in (f"{PROPHECY} {EXEC}", f"{GHOST} {PROPHECY} {EXEC}",
                     f"#[other::flag] {GHOST} {EXEC}", f"{GHOST} {EXEC} fn extra() {{}}",
                     f"{GHOST} fn f() -> u8 {{ 2 }}"):
            with self.subTest(twin=twin):
                self.assertNotEqual(strip_ghost(twin), tokenize(EXEC))


class Trust(unittest.TestCase):
    def test_only_the_top_level_trust_file_is_exempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            (src / "lib.rs").write_text(f"{PROPHECY} {GHOST}")
            (src / "trusted.rs").write_text("#[verifier::assume_external_impl]")
            self.assertEqual(check_trust(src), [])
            nested = src / "nested module" / "trusted.rs"
            nested.parent.mkdir()
            for construct in ("assume(false);", "admit \n ();", "assume_specification",
                              "#[verifier::external_body]", "#[verifier::external_type_specification]",
                              "#[verifier::external_fn_specification]", "#[verifier::assume_external_impl]",
                              "#[verifier::assume_future_annotation]"):
                with self.subTest(construct=construct):
                    nested.write_text(construct)
                    self.assertEqual(len(check_trust(src)), 1)

    def test_missing_sources_are_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                check_trust(Path(tmp))


if __name__ == "__main__":
    unittest.main()
