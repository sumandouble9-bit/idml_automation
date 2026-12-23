"""Unit & integration tests for output integrity rejection (overset / missing text) and InDesign CPU health monitor."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "test_cases") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "test_cases"))

import output_integrity_gate as gate
from book_workflow.core.indesign_health_monitor import InDesignHealthMonitor


def _make_idml(path: Path, story_paragraphs: list) -> Path:
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<idPkg:Story xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging" DOMVersion="19.0">',
        '<Story Self="u178">',
    ]
    for style, txt in story_paragraphs:
        parts.append(
            f'<ParagraphStyleRange AppliedParagraphStyle="{style}">'
            f'<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/$ID/[No character style]">'
            f'<Content>{txt}</Content><Br />'
            f'</CharacterStyleRange></ParagraphStyleRange>'
        )
    parts.append("</Story></idPkg:Story>")
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Stories/Story_u178.xml", "\n".join(parts))
    return path


class TestOutputIntegrityAndHealthMonitor(unittest.TestCase):
    """Verify overset/missing-text rejection routing and InDesign <5% CPU health monitoring."""

    def test_passes_when_all_source_text_and_about_editor_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_idml(
                root / "src.idml",
                [
                    ("ParagraphStyle/about_the_autherh", "ABOUT THE EDITOR"),
                    ("ParagraphStyle/body_text", "Emma Helen Blair was an American historian and author."),
                    ("ParagraphStyle/body_text", "James Alexander Robertson was born in Corry Pennsylvania."),
                ],
            )
            out = _make_idml(
                root / "out.idml",
                [
                    ("ParagraphStyle/about_the_autherh", "ABOUT THE EDITOR"),
                    ("ParagraphStyle/body_text", "Emma Helen Blair was an American histo\u00adrian and author."),
                    ("ParagraphStyle/body_text", "James Alexander Robertson was born in Corry Pennsylvania."),
                ],
            )
            self.assertEqual(gate.check_missing_text(src, out), [])

    def test_rejects_when_about_editor_or_body_text_is_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_idml(
                root / "src.idml",
                [
                    ("ParagraphStyle/about_the_autherh", "ABOUT THE EDITOR"),
                    ("ParagraphStyle/body_text", "Emma Helen Blair was an American historian who edited historical volumes on Philippine islands."),
                    ("ParagraphStyle/body_text", "James Alexander Robertson was born in Corry Pennsylvania."),
                ],
            )
            out_missing = _make_idml(
                root / "out_final.idml",
                [
                    ("ParagraphStyle/body_text", "James Alexander Robertson was born in Corry Pennsylvania."),
                ],
            )
            out_pdf = root / "out_final.pdf"
            out_pdf.write_bytes(b"%PDF-1.4\n")

            reasons = gate.check_missing_text(src, out_missing)
            self.assertTrue(reasons, "Expected MISSING_TEXT reason when editor bio is dropped")

            rej_root = root / "rejected_files"
            dest = gate.route_to_reject_folder(
                reject_root=rej_root,
                base_name="book_bad",
                reasons=reasons,
                idml_paths=[out_missing],
                pdf_paths=[out_pdf],
            )
            self.assertFalse(out_missing.exists())
            self.assertFalse(out_pdf.exists())
            self.assertTrue(dest.exists())
            self.assertTrue((rej_root / "pdf_files" / "book_bad.pdf").exists())
            self.assertTrue(Path(str(dest) + ".reasons.txt").exists())

    def test_rejects_when_heading_phrase_like_preface_to_second_edition_is_truncated(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_idml(
                root / "src.idml",
                [
                    ("ParagraphStyle/chapter_name", "PREFACE TO THE SECOND EDITION"),
                    ("ParagraphStyle/body_text", "The first edition was exhausted and a second was ordered."),
                ],
            )
            out_trunc = _make_idml(
                root / "out.idml",
                [
                    ("ParagraphStyle/chapter_name", "PREFACE"),
                    ("ParagraphStyle/body_text", "The first edition was exhausted and a second was ordered."),
                ],
            )
            out_pdf = root / "out.pdf"
            out_pdf.write_bytes(b"%PDF-1.4\n")

            reasons = gate.check_missing_text(src, out_trunc)
            self.assertTrue(any("MISSING_HEADING_TEXT" in r for r in reasons), f"Expected MISSING_HEADING_TEXT, got {reasons}")
            rej_root = root / "rejected_files"
            dest = gate.route_to_reject_folder(
                reject_root=rej_root,
                base_name="book_preface_trunc",
                reasons=reasons,
                idml_paths=[out_trunc],
                pdf_paths=[out_pdf],
            )
            self.assertTrue(dest.exists())
            self.assertTrue((rej_root / "pdf_files" / "book_preface_trunc.pdf").exists())
            self.assertFalse(out_trunc.exists())
            self.assertFalse(out_pdf.exists())

    def test_rejects_when_overset_or_table_cell_overset_remains(self):
        reasons = gate.check_overset_metrics({"overset_left": 1, "cell_overset": 6, "unresolved_jams": []})
        self.assertEqual(len(reasons), 2)
        self.assertTrue(any("OVERSET_FRAMES=1" in r for r in reasons))
        self.assertTrue(any("OVERSET_TABLE_CELLS=6" in r for r in reasons))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            idml_p = root / "book_ov.idml"
            pdf_p = root / "book_ov.pdf"
            idml_p.write_bytes(b"idml")
            pdf_p.write_bytes(b"pdf")
            rej_root = root / "rejected_files"
            dest = gate.route_to_reject_folder(
                reject_root=rej_root,
                base_name="book_ov",
                reasons=reasons,
                idml_paths=[idml_p],
                pdf_paths=[pdf_p],
            )
            self.assertTrue(dest.exists())
            self.assertTrue((rej_root / "pdf_files" / "book_ov.pdf").exists())
            self.assertIn("OVERSET_TABLE_CELLS=6", Path(str(dest) + ".reasons.txt").read_text(encoding="utf-8"))

    def test_ignores_insert_image_placeholders_while_preserving_body_check(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_paras = [
                ("ParagraphStyle/Normal", f"###Insert img_images_pl2-{i:03d}.jpeg here###")
                for i in range(1, 25)
            ] + [
                ("ParagraphStyle/body_text", "The temple images in South India are carved in stone."),
            ]
            out_ok = _make_idml(
                root / "out_ok.idml",
                [("ParagraphStyle/body_text", "The temple images in South India are carved in stone.")],
            )
            src = _make_idml(root / "src.idml", src_paras)
            self.assertEqual(gate.check_missing_text(src, out_ok), [])

            out_lost_body = _make_idml(
                root / "out_lost.idml",
                [("ParagraphStyle/body_text", "Unrelated filler text.")],
            )
            self.assertTrue(gate.check_missing_text(src, out_lost_body))

    def test_ignores_chained_normal_nav_landmark_while_catching_dropped_prose(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_idml(
                root / "src.idml",
                [
                    ("ParagraphStyle/toc_normaltext", "CHAPTER X THE PHONOGRAPH</Content><Br /><Content>CHAPTER XI THE LAMP"),
                    (
                        "ParagraphStyle/Normal",
                        "CHAPTER X THE PHONOGRAPH</Content><Br />"
                        "<Content>CHAPTER XI THE LAMP</Content><Br />"
                        "<Content>CHAPTER XII MENLO PARK</Content><Br />"
                        "<Content>CHAPTER XIII FILAMENT MATERIAL",
                    ),
                    ("ParagraphStyle/Normal", "INTRODUCTION TO THE APPENDIX</Content><Br /><Content>APPENDIX"),
                    ("ParagraphStyle/chapter_name", "CHAPTER X THE PHONOGRAPH"),
                    ("ParagraphStyle/chapter_name", "INTRODUCTION TO THE APPENDIX"),
                    ("ParagraphStyle/chapter_name", "APPENDIX"),
                    ("ParagraphStyle/body_text", "Edison built the phonograph in his workshop at Menlo Park."),
                ],
            )
            out_ok = _make_idml(
                root / "out_ok.idml",
                [
                    ("ParagraphStyle/chapter_name", "CHAPTER X THE PHONOGRAPH"),
                    ("ParagraphStyle/chapter_name", "INTRODUCTION TO THE APPENDIX"),
                    ("ParagraphStyle/chapter_name", "APPENDIX"),
                    ("ParagraphStyle/body_text", "Edison built the phonograph in his workshop at Menlo Park."),
                ],
            )
            self.assertEqual(gate.check_missing_text(src, out_ok), [])

            src_with_lost_prose = _make_idml(
                root / "src_prose.idml",
                [
                    ("ParagraphStyle/Normal", "Chapter 1 explains the early patents. Chapter 2 details Menlo Park experiments. Chapter 3 covers incandescent lighting."),
                    ("ParagraphStyle/body_text", "Other surviving content."),
                ],
            )
            out_lost_prose = _make_idml(
                root / "out_prose.idml",
                [("ParagraphStyle/body_text", "Other surviving content.")],
            )
            self.assertTrue(gate.check_missing_text(src_with_lost_prose, out_lost_prose))

    def test_rejects_when_placed_image_count_drops_below_source_placeholders(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = _make_idml(
                root / "src_img.idml",
                [
                    ("ParagraphStyle/centre_align", "Irula, Chingleput."),
                    ("ParagraphStyle/Normal", "###Insert img_images_pl2-387.jpeg here###"),
                    ("ParagraphStyle/centre_align", "Irula, Chingleput."),
                    ("ParagraphStyle/Normal", "###Insert img_images_pl2-389.jpeg here###"),
                ],
            )
            out_ok = _make_idml(
                root / "out_ok.idml",
                [
                    ("ParagraphStyle/Normal", '<Rectangle><Image><Link LinkResourceURI="file:/a/pl2-387.jpeg"/></Image></Rectangle>'),
                    ("ParagraphStyle/Normal", '<Rectangle><Image><Link LinkResourceURI="file:/a/pl2-389.jpeg"/></Image></Rectangle>'),
                ],
            )
            # Re-write out_ok with raw Link XML attributes inside Story_u178.xml directly
            with zipfile.ZipFile(out_ok, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("Stories/Story_u178.xml", '<Story><ParagraphStyleRange><CharacterStyleRange>'
                            '<Rectangle><Image><Link LinkResourceURI="file:/a/pl2-387.jpeg"/></Image></Rectangle>'
                            '<Rectangle><Image><Link LinkResourceURI="file:/a/pl2-389.jpeg"/></Image></Rectangle>'
                            '</CharacterStyleRange></ParagraphStyleRange></Story>')
            self.assertEqual(gate.check_missing_images(src, out_ok), [])

            out_drop = root / "out_drop.idml"
            with zipfile.ZipFile(out_drop, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("Stories/Story_u178.xml", '<Story><ParagraphStyleRange><CharacterStyleRange>'
                            '<Rectangle><Image><Link LinkResourceURI="file:/a/pl2-387.jpeg"/></Image></Rectangle>'
                            '</CharacterStyleRange></ParagraphStyleRange></Story>')
            reasons = gate.check_missing_images(src, out_drop)
            self.assertTrue(any("MISSING_IMAGES=1" in r for r in reasons), reasons)

    def test_caption_dedup_keeps_distinct_images_with_identical_caption(self):
        import xml.etree.ElementTree as ET
        from book_workflow.core.caption_dedup import dedup_captions

        xml_diff = ET.fromstring(
            '<Story>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Normal"><CharacterStyleRange><Rectangle><Image><Link LinkResourceURI="file:/x/pl2-387.jpeg"/></Image></Rectangle><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Caption"><CharacterStyleRange><Content>Irula, Chingleput.</Content><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Normal"><CharacterStyleRange><Rectangle><Image><Link LinkResourceURI="file:/x/pl2-389.jpeg"/></Image></Rectangle><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Caption"><CharacterStyleRange><Content>Irula, Chingleput.</Content><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '</Story>'
        )
        self.assertFalse(dedup_captions(xml_diff))
        self.assertEqual(len(xml_diff.findall(".//Link")), 2)

        xml_same = ET.fromstring(
            '<Story>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Normal"><CharacterStyleRange><Rectangle><Image><Link LinkResourceURI="file:/x/pl2-387.jpeg"/></Image></Rectangle><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Caption"><CharacterStyleRange><Content>Irula, Chingleput.</Content><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Normal"><CharacterStyleRange><Rectangle><Image><Link LinkResourceURI="file:/x/pl2-387.jpeg"/></Image></Rectangle><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Caption"><CharacterStyleRange><Content>Irula, Chingleput.</Content><Br/></CharacterStyleRange></ParagraphStyleRange>'
            '</Story>'
        )
        self.assertTrue(dedup_captions(xml_same))
        self.assertEqual(len(xml_same.findall(".//Link")), 1)

    def test_chapter_heading_split_ignores_title_hyphens_and_em_dashes(self):
        from book_workflow.core.chapter_heading_format import _split_heading_text

        self.assertEqual(
            _split_heading_text("CHAPTER XIII A WORLD-HUNT FOR FILAMENT MATERIAL"),
            "CHAPTER XIII\u2028A WORLD-HUNT FOR FILAMENT MATERIAL",
        )
        self.assertEqual(
            _split_heading_text("CHAPTER XVII OTHER EARLY STATIONS—THE METER"),
            "CHAPTER XVII\u2028OTHER EARLY STATIONS—THE METER",
        )
        self.assertEqual(
            _split_heading_text("CHAPTER IV.—THE BOYHOOD"),
            "CHAPTER IV\u2028THE BOYHOOD",
        )
        self.assertEqual(
            _split_heading_text("PART TWO — HISTORICAL SUMMARY"),
            "PART TWO\u2028HISTORICAL SUMMARY",
        )

    def test_health_monitor_triggers_restart_below_5pct_during_active_step(self):
        mon = InDesignHealthMonitor(cpu_threshold_pct=5.0, poll_interval_s=0.25, low_cpu_streak=2, startup_grace_s=0.0)
        seq = mon.begin_step("test_step")
        with mock.patch.object(mon, "sample_cpu_percent", return_value=(1.2, 30.0)), \
             mock.patch("book_workflow.core.indesign_health_monitor.kill_indesign_processes") as kill_mock:
            mon._stop_event.wait(0.8)
            mon.end_step()
            mon.stop()
            self.assertGreaterEqual(kill_mock.call_count, 1)
            self.assertGreaterEqual(mon.restart_count, 1)
            self.assertTrue(mon.triggered_restart_for(seq))


if __name__ == "__main__":
    unittest.main()
