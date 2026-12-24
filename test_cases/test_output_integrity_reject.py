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

    def test_heading_bigrams_ignore_embedded_tables_and_br(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "src.idml"
            out = td / "out.idml"
            with zipfile.ZipFile(src, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "Stories/Story_u1.xml",
                    '<Story><ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/chapter_name01">'
                    '<CharacterStyleRange><Content>CASUALTIES AND DISEASES</Content><Br />'
                    '<Table><Row><Cell><ParagraphStyleRange><CharacterStyleRange>'
                    '<Content>Aged above 60 years</Content><Br />'
                    '</CharacterStyleRange></ParagraphStyleRange></Cell></Row></Table>'
                    '<Content>SCHEME C</Content><Br />'
                    '<Table><Row><Cell><ParagraphStyleRange><CharacterStyleRange>'
                    '<Content>Cat A items</Content><Br />'
                    '</CharacterStyleRange></ParagraphStyleRange></Cell></Row></Table>'
                    '</CharacterStyleRange></ParagraphStyleRange></Story>',
                )
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "Stories/Story_u1.xml",
                    '<Story>'
                    '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/chapter_name01">'
                    '<CharacterStyleRange><Content>CASUALTIES AND DISEASES</Content><Br /></CharacterStyleRange>'
                    '</ParagraphStyleRange>'
                    '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Sub-heading">'
                    '<CharacterStyleRange><Content>SCHEME C</Content><Br /></CharacterStyleRange>'
                    '</ParagraphStyleRange>'
                    '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Normal">'
                    '<CharacterStyleRange><Table><Row><Cell><ParagraphStyleRange><CharacterStyleRange>'
                    '<Content>Aged above 60 years Cat A items</Content><Br />'
                    '</CharacterStyleRange></ParagraphStyleRange></Cell></Row></Table></CharacterStyleRange>'
                    '</ParagraphStyleRange>'
                    '</Story>',
                )
            self.assertEqual(gate.check_missing_text(src, out), [])

    def test_epub_class_format_preserves_right_align_over_frontmatter_and_dominant_prose_flow(self):
        import xml.etree.ElementTree as ET
        from book_workflow.core.epub_class_format import _build_class_formats, apply_class_format
        from test_cases import epub_classes

        with tempfile.TemporaryDirectory() as td:
            epub = Path(td) / "book.epub"
            with zipfile.ZipFile(epub, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "OEBPS/styles/s.css",
                    ".right { text-align: right; }\n"
                    ".copy1 { text-align: center; }\n"
                    ".block { margin-left: 4em; margin-right: 4em; }\n",
                )
                paras = "".join(
                    f'<p class="block">Paragraph number {i} contains enough prose words to constitute normal running chapter text without line breaks.</p>\n'
                    for i in range(8)
                )
                zf.writestr(
                    "OEBPS/xhtml/chapter1.xhtml",
                    f'<html xmlns:epub="http://www.idpf.org/2007/ops"><body>{paras}<p class="right">J. Q. AUTHOR.</p></body></html>',
                )
                zf.writestr(
                    "OEBPS/xhtml/chapter2.xhtml",
                    '<html xmlns:epub="http://www.idpf.org/2007/ops"><body>'
                    '<p>Normal lead.</p><p>Second normal.</p><p>Third normal.</p>'
                    '<p>Fourth normal.</p><p>Fifth normal.</p><p>Sixth normal.</p>'
                    '<p class="block">Genuine short inset quote inside chapter two.</p>'
                    '</body></html>',
                )
                zf.writestr(
                    "OEBPS/xhtml/copy.xhtml",
                    '<html xmlns:epub="http://www.idpf.org/2007/ops"><body epub:type="frontmatter">'
                    '<section epub:type="copyright-page"><p class="copy1"><b>J. Q. AUTHOR</b></p></section></body></html>',
                )

            kf, ikf, fkf = _build_class_formats(epub)
            self.assertEqual(kf.get("jqauthor", {}).get("align"), "right")
            story = ET.fromstring(
                '<Story>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/quotes_normal">'
                '<CharacterStyleRange><Content>Paragraph number 0 contains enough prose words to constitute normal running chapter text without line breaks.</Content><Br /></CharacterStyleRange>'
                '</ParagraphStyleRange>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/quotes_normal">'
                '<CharacterStyleRange><Content>Genuine short inset quote inside chapter two.</Content><Br /></CharacterStyleRange>'
                '</ParagraphStyleRange>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/body_text" Justification="CenterAlign">'
                '<CharacterStyleRange><Content>J. Q. AUTHOR.</Content><Br /></CharacterStyleRange>'
                '</ParagraphStyleRange>'
                '</Story>'
            )
            self.assertTrue(apply_class_format(story, kf, index_key_fmt=ikf, front_key_fmt=fkf))
            psrs = list(story.findall("ParagraphStyleRange"))
            self.assertEqual(psrs[0].attrib.get("AppliedParagraphStyle"), "ParagraphStyle/body_text")
            self.assertEqual(psrs[0].attrib.get("LeftIndent"), "0")
            self.assertEqual(psrs[1].attrib.get("LeftIndent"), "48")
            self.assertEqual(psrs[2].attrib.get("Justification"), "RightAlign")

            ec = epub_classes.extract(str(epub))
            self.assertIn("jqauthor", ec["right"])
            self.assertNotIn("jqauthor", ec["center"])
            self.assertIn("genuineshortinsetquoteinsidechaptertwo", ec["block"])
            self.assertNotIn("paragraphnumber0containsenoughprosewordstoconstitutenormalru", ec["block"])

            # Front-matter and pre-TOC paragraphs must never be altered by apply_class_format.
            fm_story = ET.fromstring(
                '<Story>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/about_the_autherh"><CharacterStyleRange><Content>ABOUT THE AUTHOR</Content><Br /></CharacterStyleRange></ParagraphStyleRange>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/body_text" Justification="CenterAlign"><CharacterStyleRange><Content>J. Q. AUTHOR.</Content><Br /></CharacterStyleRange></ParagraphStyleRange>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/toc_normaltext"><CharacterStyleRange><Content>CHAPTER I\t9</Content><Br /></CharacterStyleRange></ParagraphStyleRange>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/body_text" Justification="CenterAlign"><CharacterStyleRange><Content>J. Q. AUTHOR.</Content><Br /></CharacterStyleRange></ParagraphStyleRange>'
                '</Story>'
            )
            self.assertTrue(apply_class_format(fm_story, kf, index_key_fmt=ikf, front_key_fmt=fkf))
            fm_psrs = list(fm_story.findall("ParagraphStyleRange"))
            self.assertEqual(fm_psrs[1].attrib.get("Justification"), "CenterAlign")
            self.assertEqual(fm_psrs[3].attrib.get("Justification"), "RightAlign")

            title_story = ET.fromstring(
                '<Story>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/main_page_title" Justification="CenterAlign"><CharacterStyleRange><Content>BOOK TITLE</Content><Br /></CharacterStyleRange></ParagraphStyleRange>'
                '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/author_name" Justification="CenterAlign"><CharacterStyleRange><Content>J. Q. AUTHOR.</Content><Br /></CharacterStyleRange></ParagraphStyleRange>'
                '</Story>'
            )
            self.assertFalse(apply_class_format(title_story, kf, index_key_fmt=ikf, front_key_fmt=fkf))
            self.assertEqual(list(title_story.findall("ParagraphStyleRange"))[1].attrib.get("Justification"), "CenterAlign")

    def test_copyright_long_author_uses_wrapped_leading(self):
        from book_workflow.paths import WorkflowPaths
        WorkflowPaths().register_on_syspath()
        from book_workflow.formatting.copyright import copyright_page_en, copyright_page_es

        for mod in (copyright_page_en, copyright_page_es):
            psrs = mod._build_copyright_psrs("The Philippine Islands", "Vol.- 46", "Ed. Emma Helen Blair and James Alexander Robertson", "2023", "ISBN: 978-93-59399-11-9")
            csrs = [e for e in psrs[0] if e.tag.endswith("CharacterStyleRange")]
            author_csr = next(c for c in csrs if any(x.text and "Robertson" in x.text for x in c))
            ld = author_csr.find(".//Leading").text
            self.assertEqual(float(ld), 17.5)

            psrs_short = mod._build_copyright_psrs("English Grammar", "", "G. H. Armstrong", "2023", "ISBN: 978-93-58710-93-9")
            csrs_short = [e for e in psrs_short[0] if e.tag.endswith("CharacterStyleRange")]
            short_csr = next(c for c in csrs_short if any(x.text and "Armstrong" in x.text for x in c))
            self.assertEqual(float(short_csr.find(".//Leading").text), 9.1)

    def test_toc_hierarchy_doubled_gaps_and_upright_bold(self):
        import xml.etree.ElementTree as ET
        from book_workflow.paths import WorkflowPaths
        WorkflowPaths().register_on_syspath()
        from book_workflow.core.toc_hierarchy_format import format_toc_story, ensure_toc_tab_styles
        from book_workflow.formatting.table_of_contents import toc_page_en, toc_page_es

        story = ET.fromstring(
            '<Story>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/content_ch" SpaceBefore="10" SpaceAfter="3">'
            '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/bolditalic" FontStyle="Bold Italic"><Content>VOLUME I.</Content><Br /></CharacterStyleRange>'
            '</ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/toc_normaltext">'
            '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/$ID/[No character style]" FontStyle="Bold"><Content>CHAPTER I. FROM 1820\t12</Content><Br /></CharacterStyleRange>'
            '</ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/content_ch" SpaceBefore="10" SpaceAfter="3">'
            '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/bolditalic" FontStyle="Bold Italic"><Content>PART V.</Content><Br /></CharacterStyleRange>'
            '</ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/toc_normaltext">'
            '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/bolditalic"><Content>SECCIÓN I. PALABRAS\t5</Content><Br /></CharacterStyleRange>'
            '</ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/toc_normaltext">'
            '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/$ID/[No character style]"><Content>BOOK I. PRELUDE\t3</Content><Br /></CharacterStyleRange>'
            '</ParagraphStyleRange>'
            '<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/toc_normaltext">'
            '<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/$ID/[No character style]"><Content>LESSON I. BASICS\t9</Content><Br /></CharacterStyleRange>'
            '</ParagraphStyleRange>'
            '</Story>'
        )
        self.assertTrue(format_toc_story(story))
        psrs = list(story.findall("ParagraphStyleRange"))
        self.assertEqual(len(psrs), 10)
        for idx in (0, 3, 6):
            self.assertEqual(psrs[idx].attrib.get("SpaceBefore"), "20")
            self.assertEqual(psrs[idx].attrib.get("SpaceAfter"), "6")
            csr = psrs[idx].find("CharacterStyleRange")
            self.assertEqual(csr.attrib.get("FontStyle"), "Bold")
            self.assertEqual(csr.attrib.get("PointSize"), "10.5")
            self.assertEqual(csr.attrib.get("AppliedCharacterStyle"), r"CharacterStyle/$ID/[No character style]")
        for idx in (1, 4, 8):
            self.assertEqual(psrs[idx].attrib.get("SpaceBefore"), "0")
            self.assertEqual(psrs[idx].attrib.get("SpaceAfter"), "6")
            csr = psrs[idx].find("CharacterStyleRange")
            self.assertEqual(csr.attrib.get("FontStyle"), "Regular")
            self.assertEqual(csr.attrib.get("PointSize"), "9.65")
            self.assertEqual(csr.attrib.get("AppliedCharacterStyle"), r"CharacterStyle/$ID/[No character style]")
        for idx in (2, 5, 7, 9):
            self.assertEqual(psrs[idx].attrib.get("SpaceBefore"), "0")
            self.assertEqual(psrs[idx].attrib.get("SpaceAfter"), "10")
            self.assertEqual(psrs[idx].attrib.get("LeftIndent"), "18")
            csr = psrs[idx].find("CharacterStyleRange")
            self.assertEqual(csr.attrib.get("FontStyle"), "Regular")
            self.assertEqual(csr.attrib.get("PointSize"), "9.65")
            self.assertNotIn("italic", csr.attrib.get("AppliedCharacterStyle", "").lower())

        styles_root = ET.fromstring(
            '<Root><ParagraphStyle Self="ParagraphStyle/content_ch" FontStyle="Bold Italic" PointSize="12" SpaceBefore="10" SpaceAfter="3" />'
            '<ParagraphStyle Self="ParagraphStyle/part_contents_text" FontStyle="Bold Italic" PointSize="12" SpaceBefore="10" SpaceAfter="3" />'
            '<ParagraphStyle Self="ParagraphStyle/toc_bold" FontStyle="Bold" SpaceBefore="0" SpaceAfter="5" />'
            '<ParagraphStyle Self="ParagraphStyle/toc_normaltext" SpaceBefore="0" SpaceAfter="5" /></Root>'
        )
        self.assertTrue(ensure_toc_tab_styles(styles_root))
        ch_ps = styles_root.find(".//ParagraphStyle[@Self='ParagraphStyle/content_ch']")
        self.assertEqual((ch_ps.attrib.get("SpaceBefore"), ch_ps.attrib.get("SpaceAfter"), ch_ps.attrib.get("PointSize"), ch_ps.attrib.get("FontStyle")), ("20", "6", "10.5", "Bold"))
        pc_ps = styles_root.find(".//ParagraphStyle[@Self='ParagraphStyle/part_contents_text']")
        self.assertEqual((pc_ps.attrib.get("SpaceBefore"), pc_ps.attrib.get("SpaceAfter"), pc_ps.attrib.get("PointSize"), pc_ps.attrib.get("FontStyle")), ("20", "6", "10.5", "Bold"))
        tb_ps = styles_root.find(".//ParagraphStyle[@Self='ParagraphStyle/toc_bold']")
        self.assertEqual((tb_ps.attrib.get("SpaceAfter"), tb_ps.attrib.get("PointSize"), tb_ps.attrib.get("FontStyle")), ("10", "9.65", "Regular"))
        tn_ps = styles_root.find(".//ParagraphStyle[@Self='ParagraphStyle/toc_normaltext']")
        self.assertEqual((tn_ps.attrib.get("SpaceBefore"), tn_ps.attrib.get("SpaceAfter"), tn_ps.attrib.get("PointSize"), tn_ps.attrib.get("FontStyle")), ("0", "10", "9.65", "Regular"))

        for mod in (toc_page_en, toc_page_es):
            p_part = mod._create_toc_psr("PART I.", is_part=True)
            self.assertEqual((p_part.attrib.get("SpaceBefore"), p_part.attrib.get("SpaceAfter")), ("20", "6"))
            c_part = p_part.find("CharacterStyleRange")
            self.assertEqual((c_part.attrib.get("FontStyle"), c_part.attrib.get("PointSize")), ("Bold", "10.5"))
            p_entry = mod._create_toc_psr("INTRO", page="5", is_part=False)
            self.assertEqual((p_entry.attrib.get("SpaceBefore"), p_entry.attrib.get("SpaceAfter")), ("0", "10"))
            c_entry = p_entry.find("CharacterStyleRange")
            self.assertEqual((c_entry.attrib.get("FontStyle"), c_entry.attrib.get("PointSize")), ("Regular", "9.65"))


if __name__ == "__main__":
    unittest.main()
