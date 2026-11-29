import unittest
import json

import news_fetcher


class FootballPulseClassificationTests(unittest.TestCase):

    def test_source_material_threshold_is_conservative(self):
        self.assertFalse(
            news_fetcher.has_substantial_source_material(
                {"content_text": "Ringkasan singkat tentang pertandingan."}
            )
        )
        self.assertTrue(
            news_fetcher.has_substantial_source_material(
                {"content_text": "A" * 500}
            )
        )


    def test_gemini_response_parser_accepts_structured_draft(self):
        payload = {
            "candidates": [{
                "content": {"parts": [{
                    "text": json.dumps({
                        "title": "Judul berita yang cukup jelas",
                        "lead": "L" * 80,
                        "paragraphs": ["P" * 100, "Q" * 100]
                    })
                }]}
            }]
        }
        draft = news_fetcher._parse_gemini_json(payload)
        self.assertIsNotNone(draft)
        self.assertEqual(len(draft["paragraphs"]), 2)

    def test_gemini_response_parser_rejects_incomplete_draft(self):
        payload = {
            "candidates": [{
                "content": {"parts": [{
                    "text": json.dumps({
                        "title": "Judul",
                        "lead": "lead pendek",
                        "paragraphs": ["paragraf pendek"]
                    })
                }]}
            }]
        }
        self.assertIsNone(news_fetcher._parse_gemini_json(payload))

    def test_african_champions_league_is_not_uefa(self):
        title = "Pyramids Mesir kalahkan Maghreb Fès 2-0 di Liga Champions Afrika"
        summary = "Pyramids menang dalam laga pembuka Grup D Liga Champions Afrika."
        self.assertEqual(
            news_fetcher.classify_article(title, summary),
            "CAF Champions League"
        )

    def test_uefa_champions_league_stays_uefa(self):
        title = "Barcelona menang di Liga Champions Eropa"
        summary = "Barcelona meraih kemenangan dalam kompetisi UEFA."
        self.assertEqual(
            news_fetcher.classify_article(title, summary),
            "UEFA Champions League"
        )

    def test_beach_soccer_is_excluded(self):
        title = "Saudi beach soccer team exits 2026 AFC Asian Cup"
        summary = "The beach soccer team lost in the quarterfinal."
        self.assertEqual(
            news_fetcher.relevance_rejection_reason(title, summary),
            "cabang_sepak_bola_di_luar_cakupan"
        )

    def test_futsal_is_excluded(self):
        title = "Indonesia futsal team wins regional tournament"
        summary = "The futsal team won the final."
        self.assertEqual(
            news_fetcher.relevance_rejection_reason(title, summary),
            "cabang_sepak_bola_di_luar_cakupan"
        )

    def test_womens_football_remains_excluded(self):
        title = "Women's Champions League final preview"
        self.assertEqual(
            news_fetcher.relevance_rejection_reason(title, ""),
            "sepak_bola_wanita"
        )

    def test_saudi_pro_league_remains_excluded(self):
        title = "Al Hilal menang di Saudi Pro League"
        self.assertEqual(
            news_fetcher.relevance_rejection_reason(title, "Hasil pertandingan liga."),
            "saudi_pro_league"
        )

    def test_international_friendly_category_is_national_team(self):
        title = "International friendly: England face France"
        self.assertEqual(
            news_fetcher.classify_article(title, "The national teams meet."),
            "Tim Nasional"
        )

    def test_coach_news_does_not_inherit_former_club_league(self):
        self.assertEqual(
            news_fetcher.classify_article(
                "Guardiola Tegaskan Tidak Akan Kembali Latih Barcelona",
                "Pep Guardiola menyatakan masa baktinya di klub tersebut telah berakhir."
            ),
            "Berita Klub"
        )

    def test_player_career_news_does_not_inherit_former_club_league(self):
        self.assertEqual(
            news_fetcher.classify_article(
                "Ronaldo: Financial offer led to Barcelona exit for Inter Milan move",
                "Ronaldo says an offer from Inter Milan was why he left Barcelona."
            ),
            "Berita Pemain"
        )

    def test_cross_language_versions_of_same_story_are_deduplicated(self):
        articles = [
            {
                "title": "Timnas U-17 Arab Saudi lanjutkan latihan jelang lawan Belgia",
                "summary": "Timnas U-17 Arab Saudi terus menggelar latihan untuk persiapan menghadapi Belgia pada Piala Dunia.",
                "language": "id",
                "published_at": "2026-11-29T10:00:00+00:00"
            },
            {
                "title": "Saudi U-17 team continues training ahead of Belgium World Cup clash",
                "summary": "Saudi Arabia’s U-17 football team stepped up preparations for its match against Belgium at the World Cup.",
                "language": "en",
                "published_at": "2026-11-29T10:10:00+00:00"
            }
        ]
        self.assertEqual(len(news_fetcher.remove_similar_duplicates(articles)), 1)

    def test_different_youth_matches_are_not_merged(self):
        articles = [
            {
                "title": "Saudi U-17 team prepares for Belgium World Cup clash",
                "summary": "Saudi Arabia will face Belgium in the round of 32.",
                "language": "en",
                "published_at": "2026-11-29T10:00:00+00:00"
            },
            {
                "title": "Saudi U-17 team prepares for Haiti World Cup clash",
                "summary": "Saudi Arabia will face Haiti in the round of 16.",
                "language": "en",
                "published_at": "2026-11-29T10:05:00+00:00"
            }
        ]
        self.assertEqual(len(news_fetcher.remove_similar_duplicates(articles)), 2)

    def test_guardiola_story_links_only_barcelona(self):
        clubs = news_fetcher.extract_related_clubs(
            "Guardiola Tegaskan Tidak Akan Kembali Latih Barcelona",
            "Pep Guardiola menyatakan masa baktinya di klub tersebut telah berakhir."
        )
        self.assertEqual(clubs, [{"name": "Barcelona", "slug": "barcelona"}])

    def test_ronaldo_story_links_barcelona_and_inter_once(self):
        clubs = news_fetcher.extract_related_clubs(
            "Ronaldo: Financial offer led to Barcelona exit for Inter Milan move",
            "Ronaldo says an offer from Inter Milan was why he left Barcelona in 1997."
        )
        self.assertEqual(
            clubs,
            [
                {"name": "Barcelona", "slug": "barcelona"},
                {"name": "Inter Milan", "slug": "inter-milan"}
            ]
        )

    def test_match_story_links_both_clubs(self):
        clubs = news_fetcher.extract_related_clubs(
            "Atletico Madrid defeat Elche to move second in La Liga",
            "Atletico Madrid beat Elche 3-2."
        )
        self.assertEqual(
            clubs,
            [
                {"name": "Atletico Madrid", "slug": "atletico-madrid"},
                {"name": "Elche", "slug": "elche"}
            ]
        )

    def test_club_detection_does_not_guess_from_competition(self):
        clubs = news_fetcher.extract_related_clubs(
            "Drama besar di Liga Champions Eropa",
            "Persaingan kompetisi semakin ketat."
        )
        self.assertEqual(clubs, [])

    def test_premier_league_classification(self):
        title = "Liverpool menang dalam laga Premier League"
        self.assertEqual(
            news_fetcher.classify_article(title, "Liverpool meraih tiga poin."),
            "Premier League"
        )


if __name__ == "__main__":
    unittest.main()
