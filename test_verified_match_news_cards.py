import unittest

# Regression coverage for half-time score enrichment and image-license metadata.

from verified_match_news_cards import (
    already_covered,
    fallback_article,
    verified_goal_events,
    make_card,
    validate_article,
    verify_match,
)


def fixture(home=2, away=1, half_time=None, goals=None):
    return {
        "id": 12345,
        "utcDate": "2026-12-02T19:30:00Z",
        "status": "FINISHED",
        "competition": {"code": "PL", "name": "Premier League"},
        "homeTeam": {"id": 1, "name": "Liverpool FC", "shortName": "Liverpool"},
        "awayTeam": {"id": 2, "name": "Sunderland AFC", "shortName": "Sunderland"},
        "score": {"fullTime": {"home": home, "away": away}, **({"halfTime": half_time} if half_time is not None else {})},
        "goals": goals or [],
    }


def event(home=2, away=1):
    return {
        "matchDateTimeUTC": "2026-12-02T19:30:00Z",
        "team1": {"teamName": "Liverpool"},
        "team2": {"teamName": "Sunderland"},
        "matchResults": [{
            "resultName": "Endergebnis",
            "pointsTeam1": home,
            "pointsTeam2": away,
        }],
    }


class VerificationTests(unittest.TestCase):
    def test_matching_score_passes(self):
        self.assertEqual(verify_match(fixture(), [event()]), ("MATCH", "SCORE_AGREES"))

    def test_mismatching_score_is_held(self):
        self.assertEqual(verify_match(fixture(), [event(1, 0)]), ("MISMATCH", "SCORE_CONFLICT"))

    def test_missing_event_is_unconfirmed(self):
        self.assertEqual(verify_match(fixture(), []), ("UNCONFIRMED", "NO_MATCHING_OPENLIGADB_EVENT"))

    def test_unavailable_comparator_is_unconfirmed(self):
        self.assertEqual(verify_match(fixture(), None), ("UNCONFIRMED", "OPENLIGADB_UNAVAILABLE"))

    def test_ambiguous_events_are_unconfirmed(self):
        self.assertEqual(verify_match(fixture(), [event(), event()]), ("UNCONFIRMED", "AMBIGUOUS_OPENLIGADB_EVENTS"))

    def test_missing_labeled_final_score_is_unconfirmed(self):
        item = event()
        item["matchResults"] = [{"resultName": "Halbzeit", "pointsTeam1": 1, "pointsTeam2": 0}]
        self.assertEqual(verify_match(fixture(), [item]), ("UNCONFIRMED", "OPENLIGADB_FINAL_SCORE_MISSING"))


class EditorialTests(unittest.TestCase):
    def test_article_with_only_verified_result_passes(self):
        article = {
            "title": "Liverpool Menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor akhir 2-1.",
            "paragraphs": ["Hasil 2-1 memastikan kemenangan Liverpool atas Sunderland."],
        }
        self.assertEqual(validate_article(article, fixture()), article)

    def test_fallback_template_passes_for_home_win(self):
        article = fallback_article(fixture(2, 1))
        self.assertIn("Liverpool", article["title"])
        self.assertIn("2-1", article["title"])
        self.assertEqual(len(article["paragraphs"]), 1)

    def test_fallback_template_passes_for_away_win(self):
        match = fixture(0, 2)
        article = fallback_article(match)
        self.assertIn("Sunderland Menang 0-2", article["title"])
        self.assertIn("Sunderland mengalahkan Liverpool", article["lead"])

    def test_fallback_template_passes_for_draw(self):
        article = fallback_article(fixture(1, 1))
        self.assertIn("Berbagi Poin 1-1", article["title"])
        self.assertIn("imbang", article["lead"])

    def test_half_time_score_adds_verified_context(self):
        match = fixture(2, 1, {"home": 0, "away": 1})
        article = fallback_article(match)
        self.assertEqual(len(article["paragraphs"]), 2)
        self.assertIn("Sunderland unggul 0-1", article["paragraphs"][0])
        self.assertIn("2-1", article["paragraphs"][1])

    def test_verified_goal_events_enrich_fallback_article(self):
        goals = [
            {"minute": 12, "injuryTime": None, "type": "REGULAR",
             "team": {"id": 1, "name": "Liverpool FC"}, "scorer": {"name": "Luis Diaz"}},
            {"minute": 39, "injuryTime": 2, "type": "REGULAR",
             "team": {"id": 1, "name": "Liverpool FC"}, "scorer": {"name": "Mohamed Salah"}},
            {"minute": 70, "injuryTime": None, "type": "PENALTY",
             "team": {"id": 2, "name": "Sunderland AFC"}, "scorer": {"name": "Player Three"}},
        ]
        match = fixture(2, 1, {"home": 1, "away": 0}, goals)
        self.assertEqual(len(verified_goal_events(match)), 3)
        article = fallback_article(match)
        self.assertEqual(len(article["paragraphs"]), 3)
        self.assertIn("Mohamed Salah", article["paragraphs"][1])
        self.assertIn("menit ke-39+2", article["paragraphs"][1])

    def test_unmatched_goal_data_is_not_used(self):
        goals = [
            {"minute": 12, "type": "REGULAR",
             "team": {"id": 1, "name": "Liverpool FC"}, "scorer": {"name": "Luis Diaz"}},
        ]
        match = fixture(2, 1, goals=goals)
        self.assertEqual(verified_goal_events(match), [])
        article = fallback_article(match)
        self.assertFalse(any("Luis Diaz" in p for p in article["paragraphs"]))

    def test_half_time_score_requires_context(self):
        match = fixture(2, 1, {"home": 0, "away": 1})
        article = {
            "title": "Liverpool Menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor akhir 2-1.",
            "paragraphs": ["Hasil akhir 2-1 memastikan kemenangan Liverpool."],
        }
        with self.assertRaises(ValueError):
            validate_article(article, match)

    def test_unverified_goal_detail_is_rejected(self):
        article = {
            "title": "Liverpool Menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor akhir 2-1.",
            "paragraphs": ["Gol penentu tercipta pada menit akhir."],
        }
        with self.assertRaises(ValueError):
            validate_article(article, fixture())

    def test_wrong_winner_is_rejected(self):
        article = {
            "title": "Sunderland Menang 2-1 atas Liverpool",
            "lead": "Sunderland mengalahkan Liverpool dengan skor akhir 2-1.",
            "paragraphs": ["Sunderland meraih kemenangan 2-1."],
        }
        with self.assertRaises(ValueError):
            validate_article(article, fixture())

    def test_extra_number_is_rejected(self):
        article = {
            "title": "Liverpool Menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor akhir 2-1.",
            "paragraphs": ["Liverpool mencatat 10 kemenangan atas Sunderland."],
        }
        with self.assertRaises(ValueError):
            validate_article(article, fixture())

    def test_draw_must_be_described_as_draw(self):
        match = fixture(1, 1)
        article = {
            "title": "Liverpool dan Sunderland Berbagi Poin 1-1",
            "lead": "Liverpool dan Sunderland bermain imbang dengan skor akhir 1-1.",
            "paragraphs": ["Kedua tim menutup pertandingan dengan hasil imbang 1-1."],
        }
        self.assertEqual(validate_article(article, match), article)

    def test_card_attribution_and_no_image(self):
        article = {
            "title": "Liverpool Menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor akhir 2-1.",
            "paragraphs": ["Hasil 2-1 memastikan kemenangan Liverpool atas Sunderland."],
        }
        card = make_card(fixture(), article, "2026-12-05T00:00:00+00:00")
        self.assertEqual(card["fixture_match_id"], "12345")
        self.assertEqual(card["editorial_status"], "published")
        self.assertEqual(card["image_url"], "")
        self.assertIn("OpenLigaDB", card["attribution"]["text"])

    def test_card_preserves_approved_image_license_metadata(self):
        article = {
            "title": "Liverpool Menang 2-1 atas Sunderland",
            "lead": "Liverpool mengalahkan Sunderland dengan skor akhir 2-1.",
            "paragraphs": ["Hasil 2-1 memastikan kemenangan Liverpool atas Sunderland."],
        }
        image = {
            "image_url": "https://upload.wikimedia.org/example.jpg",
            "image_credit": "Foto ilustrasi: Photographer · CC BY 4.0",
            "image_page_url": "https://commons.wikimedia.org/wiki/File:Example.jpg",
            "image_license": "CC BY 4.0",
            "image_license_url": "https://creativecommons.org/licenses/by/4.0/",
            "image_alt": "Foto ilustrasi sepak bola",
            "image_is_illustrative": True,
        }
        card = make_card(fixture(), article, "2026-12-05T00:00:00+00:00", image)
        self.assertEqual(card["image_license"], "CC BY 4.0")
        self.assertTrue(card["image_is_illustrative"])
        self.assertIn("Foto ilustrasi", card["image_credit"])

    def test_existing_article_prevents_duplicate_by_fixture_id(self):
        old = [{"fixture_match_id": "12345"}]
        self.assertTrue(already_covered(old, fixture()))


if __name__ == "__main__":
    unittest.main()
