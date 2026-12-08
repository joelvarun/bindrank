"""Tests for the rank model, the INF parser, and the shipped corpus."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bindrank import corpus as corpus_mod
from bindrank.bind import bind, packages_needed, rank_agreement, score
from bindrank.devices import Device
from bindrank.index import DriverIndex, IndexEntry, entries_for_inf
from bindrank.inf import InfFile, expand_tokens, parse_sections, strip_comment
from bindrank.osver import Decoration, OsContext
from bindrank.rank import compute_rank, decode_rank

CORPUS = os.path.join(ROOT, "data", "corpus.json.gz")
BS = chr(92)

SAMPLE_INF = r"""
[Version]
Signature="$WINDOWS NT$"
Class=Sample
Provider=%VENDOR%
DriverVer=03/09/2020,26.20.100.7985

[Manufacturer]
%VENDOR%=Models,NTamd64,NTamd64.10.0...16299

[Models.NTamd64]
%D1%=Old_Inst,PCI\VEN_8086&DEV_1234

[Models.NTamd64.10.0...16299]
%D1%=New_Inst,PCI\VEN_8086&DEV_1234
%D2%=Raw_Inst,, HID_DEVICE_UPR:FF00-FFFF
%D3%=Swc_Inst,SWC\%ComponentId%_VEN8086

[New_Inst]
FeatureScore=0x80

[Strings]
VENDOR="Test Vendor"
ComponentId="100.7985"
D1="First device"
D2="Raw device"
D3="Component"
"""

NEW_SECTION = "models.ntamd64.10.0...16299"


class RankEncodingTests(unittest.TestCase):
    def test_hardware_id_match_is_rank_zero(self):
        self.assertEqual(compute_rank(0xFF, 0, 0, False), 0x00FF0000)

    def test_fields_round_trip(self):
        rank = compute_rank(0x80, 3, 7, True)
        parts = decode_rank(rank)
        self.assertEqual(parts["feature_score"], 0x80)
        self.assertEqual(parts["match_class"], 3)
        self.assertEqual(parts["inf_compat_pos"], 2)
        self.assertEqual(parts["device_pos"], 7)

    def test_known_kernel_values(self):
        # bthleenum.inf on a generic ATT service, recorded as 0x00ff2001
        self.assertEqual(compute_rank(0xFF, 0, 1, True), 0x00FF2001)
        # input.inf on a USB input device, second compatible id, 0x00ff3104
        self.assertEqual(compute_rank(0xFF, 2, 4, True), 0x00FF3104)
        # input.inf raw HID entry with an empty hardware id slot, 0x00ff1004
        self.assertEqual(compute_rank(0xFF, 1, 4, False), 0x00FF1004)

    def test_feature_score_outranks_position(self):
        trusted = compute_rank(0x00, 2, 9, True)
        default = compute_rank(0xFF, 0, 0, False)
        self.assertLess(trusted, default)

    def test_lower_rank_beats_newer_driver(self):
        index = DriverIndex(OsContext(build=26100))
        device = Device(instance_id="d", hardware_ids=["pci" + BS + "a", "pci" + BS + "b"])
        index.add_entries([
            IndexEntry("old.inf", "s", "ntamd64", "pci" + BS + "a", 0, 0xFF,
                       (2019, 1, 1), (1,), "p"),
            IndexEntry("new.inf", "s", "ntamd64", "pci" + BS + "b", 0, 0xFF,
                       (2025, 1, 1), (9,), "p"),
        ])
        self.assertEqual(bind(index, device, "rank").inf, "old.inf")
        self.assertEqual(bind(index, device, "newest").inf, "new.inf")


class InfParsingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        path = os.path.join(self.tmp, "sample.inf")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(SAMPLE_INF)
        self.inf = InfFile.load(path)

    def models(self, section):
        return dict((install, ids) for install, ids in self.inf.models_lines(section))

    def test_strip_comment_keeps_quoted_semicolon(self):
        self.assertEqual(strip_comment('a="x;y" ; tail'), 'a="x;y" ')

    def test_line_continuation(self):
        text = "[s]\na=1," + BS + "\n2\n"
        self.assertEqual(parse_sections(text)["s"], ["a=1,2"])

    def test_driver_ver_and_provider(self):
        self.assertEqual(self.inf.driver_ver, ((2020, 3, 9), (26, 20, 100, 7985)))
        self.assertEqual(self.inf.provider, "Test Vendor")

    def test_empty_hardware_id_slot_shifts_positions(self):
        self.assertEqual(self.models(NEW_SECTION)["Raw_Inst"],
                         ["", "hid_device_upr:ff00-ffff"])

    def test_token_expansion(self):
        self.assertEqual(expand_tokens("a%ComponentId%b", {"componentid": "1.2"}), "a1.2b")
        self.assertEqual(self.models(NEW_SECTION)["Swc_Inst"],
                         ["swc" + BS + "100.7985_ven8086"])

    def test_unknown_token_is_left_alone(self):
        self.assertEqual(expand_tokens("a%nope%b", {}), "a%nope%b")

    def test_feature_score_defaults_and_overrides(self):
        self.assertEqual(self.inf.feature_score("New_Inst", "ntamd64.10.0...16299"), 0x80)
        self.assertEqual(self.inf.feature_score("Old_Inst", "ntamd64"), 0xFF)

    def test_most_specific_decoration_wins(self):
        entries = entries_for_inf(self.inf, OsContext(arch="amd64", major=10, minor=0, build=26100))
        sections = {e.install_section for e in entries}
        self.assertIn("New_Inst", sections)
        self.assertNotIn("Old_Inst", sections)

    def test_older_decoration_used_on_older_os(self):
        entries = entries_for_inf(self.inf, OsContext(arch="amd64", major=10, minor=0, build=10240))
        sections = {e.install_section for e in entries}
        self.assertIn("Old_Inst", sections)
        self.assertNotIn("New_Inst", sections)

    def test_empty_ids_are_not_indexed(self):
        entries = entries_for_inf(self.inf, OsContext(arch="amd64", major=10, minor=0, build=26100))
        self.assertTrue(all(e.device_id for e in entries))
        raw = [e for e in entries if e.install_section == "Raw_Inst"]
        self.assertEqual([e.inf_pos for e in raw], [1])


class DecorationTests(unittest.TestCase):
    def test_parse_positional_fields(self):
        deco = Decoration.parse("NTamd64.10.0...17134")
        self.assertEqual((deco.arch, deco.major, deco.minor, deco.build), ("amd64", 10, 0, 17134))

    def test_product_type_field(self):
        deco = Decoration.parse("NTamd64...1")
        self.assertEqual(deco.product_type, 1)
        self.assertTrue(deco.applies_to(OsContext(product_type=1)))
        self.assertFalse(deco.applies_to(OsContext(product_type=3)))

    def test_architecture_must_match(self):
        self.assertFalse(Decoration.parse("NTx86").applies_to(OsContext(arch="amd64")))
        self.assertTrue(Decoration.parse("").applies_to(OsContext(arch="amd64")))

    def test_future_build_does_not_apply(self):
        deco = Decoration.parse("NTamd64.10.0...99999")
        self.assertFalse(deco.applies_to(OsContext(major=10, minor=0, build=26100)))

    def test_specificity_order(self):
        wide = Decoration.parse("NTamd64")
        narrow = Decoration.parse("NTamd64.10.0...22000")
        self.assertGreater(narrow.specificity(), wide.specificity())


@unittest.skipUnless(os.path.exists(CORPUS), "corpus not collected")
class CorpusRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = corpus_mod.load(CORPUS)

    def test_every_recorded_rank_is_reproduced(self):
        result = rank_agreement(self.corpus.index, self.corpus.devices)
        self.assertEqual(result["mismatch"], 0)
        self.assertEqual(result["not_in_index"], 0)
        self.assertEqual(result["exact"], result["total"])

    def test_rank_strategy_beats_both_baselines(self):
        ranked = score(self.corpus.index, self.corpus.devices, "rank")
        for baseline in ("newest", "specific"):
            other = score(self.corpus.index, self.corpus.devices, baseline)
            self.assertGreater(ranked.inf_correct, other.inf_correct)

    def test_model_never_ranks_the_kernel_choice_below_its_own(self):
        for device in self.corpus.devices:
            result = bind(self.corpus.index, device, "rank")
            self.assertIsNotNone(result.match)
            self.assertLessEqual(result.match.rank, device.recorded_rank)

    def test_minimal_set_is_exactly_the_winners(self):
        keep = packages_needed(self.corpus.index, self.corpus.devices)
        winners = set()
        for device in self.corpus.devices:
            result = bind(self.corpus.index, device, "rank")
            if result.match:
                winners.add(result.match.inf)
        self.assertEqual(set(keep), winners)
        self.assertLess(self.corpus.store.total_size(keep), self.corpus.store.total_size())


if __name__ == "__main__":
    unittest.main(verbosity=2)
