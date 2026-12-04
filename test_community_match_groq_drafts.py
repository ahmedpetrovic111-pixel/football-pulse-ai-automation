#!/usr/bin/env python3
"""Fast offline regression tests for the 7.SPORT match-draft safety checks."""
import unittest

import community_match_groq_drafts as drafts


class MatchDraftSafetyTests(unittest.TestCase):
    def test_match_filter_accepts_indonesian_workflow_label(self):
        requested, unknown = drafts.parse_match_filter("match filter dengan liverpool")
        self.assertEqual(requested, ["Liverpool"])
        self.assertEqual(unknown, [])

    def test_match_filter_accepts_multiple_teams_and_rejects_unknown(self):
        requested, unknown = drafts.parse_match_filter("Liverpool, Aston Villa, tim tidak dikenal")
        self.assertEqual(requested, ["Liverpool", "Aston Villa"])
        self.assertEqual(unknown, ["tim tidak dikenal"])

    def test_score_progression_for_liverpool(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Liverpool")
        timeline = drafts.score_progression(match)
        self.assertEqual(
            [x["score_after_goal"] for x in timeline],
            ["1-0", "1-1", "2-1"],
        )

    def test_zero_zero_is_deterministic_and_has_no_llm_dependency(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Bournemouth")
        result = drafts.draft_one(match)
        self.assertEqual(result["status"], "draft_created")
        self.assertEqual(result["generation_method"], "deterministic_verified_facts")
        self.assertIn("0-0", result["article"]["title"])

    def test_rejects_unsupported_points_claim(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Liverpool")
        article = {
            "title": "Liverpool menang 2-1",
            "lead": "Liverpool menambah satu poin.",
            "paragraphs": [
                "Florian Wirtz mencetak gol pada menit ke-9.",
                "Wilson Isidor mencetak gol pada menit ke-33.",
                "Bradley Barcola mencetak gol pada menit 90+5.",
            ],
        }
        violations = drafts.audit_generated_article(
            article, drafts.score_progression(match), match
        )
        self.assertIn("table_or_points", violations)

    def test_rejects_unverified_defensive_narrative(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Bournemouth")
        article = {
            "title": "Bournemouth dan Brighton imbang 0-0",
            "lead": "Kedua tim bermain imbang 0-0.",
            "paragraphs": [
                "Pertahanan kedua tim tampil sangat disiplin sepanjang laga.",
                "Tidak ada gol tercipta.",
            ],
        }
        violations = drafts.audit_generated_article(article, [], match)
        self.assertIn("unsupported_match_narrative", violations)

    def test_rejects_wrong_scorer_minute_pair(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Liverpool")
        article = {
            "title": "Liverpool menang 2-1",
            "lead": "Liverpool mengalahkan Sunderland.",
            "paragraphs": [
                "Florian Wirtz mencetak gol pada menit ke-33.",
                "Wilson Isidor mencetak gol pada menit ke-9.",
                "Bradley Barcola mencetak gol pada menit 90+5.",
            ],
        }
        violations = drafts.audit_generated_article(
            article, drafts.score_progression(match), match
        )
        self.assertIn("scorer_minute_mismatch", violations)

    def test_iso_date_is_not_misread_as_score(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Bournemouth")
        article = {
            "title": "Bournemouth dan Brighton imbang 0-0",
            "lead": "Laga berlangsung pada 2026-12-02 dan berakhir 0-0.",
            "paragraphs": ["Pertandingan berakhir tanpa gol."],
        }
        violations = drafts.audit_generated_article(article, [], match)
        self.assertNotIn("unsupported_score_claim", violations)


    def test_private_issue_body_includes_draft_and_audit_sources(self):
        payload = {
            "generated_at": "2026-12-05T00:00:00+00:00",
            "model": "test-model",
            "draft_count": 1,
            "selected_match_count": 1,
            "matches": [{
                "match": {"home": "Test FC", "away": "Sample FC", "score": "1-0",
                          "competition": "League", "date": "2026-12-05"},
                "groq": {"status": "draft_created",
                         "article": {"title": "Judul uji", "lead": "Lead uji",
                                     "paragraphs": ["Paragraf uji"]}},
                "audit_sources": ["https://example.com/match"]
            }]
        }
        body = drafts.build_private_issue_body(payload)
        self.assertIn("Judul uji", body)
        self.assertIn("Paragraf uji", body)
        self.assertIn("https://example.com/match", body)
        self.assertIn("DRAF INTERNAL", body)

    def test_accepts_stoppage_time_wording(self):
        match = next(x for x in drafts.MATCHES if x["home"] == "Liverpool")
        article = {
            "title": "Liverpool menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor 2-1.",
            "paragraphs": [
                "Florian Wirtz mencetak gol pada menit ke-9.",
                "Wilson Isidor menyamakan kedudukan pada menit ke-33.",
                "Bradley Barcola mencetak gol pada menit tambahan ke-5 babak kedua (90+5).",
            ],
        }
        violations = drafts.audit_generated_article(
            article, drafts.score_progression(match), match
        )
        self.assertNotIn("missing_verified_goal_minute", violations)
        self.assertNotIn("scorer_minute_mismatch", violations)


if __name__ == "__main__":
    unittest.main(verbosity=2)
