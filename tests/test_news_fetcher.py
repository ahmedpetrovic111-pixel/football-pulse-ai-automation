import unittest
import json
import os
import tempfile
from unittest.mock import patch

import news_fetcher


class FootballPulseClassificationTests(unittest.TestCase):

    def test_source_material_threshold_is_ten_characters(self):
        self.assertFalse(
            news_fetcher.has_substantial_source_material(
                {"content_text": "A" * 9}
            )
        )
        self.assertTrue(
            news_fetcher.has_substantial_source_material(
                {"content_text": "A" * 10}
            )
        )


    def test_fetch_source_material_extracts_article_element(self):
        from unittest.mock import MagicMock

        response = MagicMock()
        response.status = 200
        response.headers.get.return_value = "text/html; charset=utf-8"
        response.headers.get_content_charset.return_value = "utf-8"
        response.read.return_value = (
            b"<html><body><article><h1>Judul Ajel</h1>"
            b"<p>Isi berita sepak bola yang cukup panjang untuk diuji.</p>"
            b"<p>Paragraf kedua menjelaskan hasil pertandingan secara faktual.</p>"
            b"</article></body></html>"
        )
        response.__enter__.return_value = response

        article = {"source_url": "https://indonesian.ajel.sa/olahraga/test"}
        with patch("news_fetcher.urllib.request.urlopen", return_value=response):
            material = news_fetcher.fetch_source_material(article)

        self.assertIn("Judul Ajel", material)
        self.assertIn("Paragraf kedua", material)
        self.assertGreaterEqual(len(material), 10)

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

    def test_valid_gemini_article_is_published_automatically(self):
        article = {"id": "auto-publish-1", "source_url": "https://example.com/story", "editorial_status": "insufficient_source_material"}
        draft = {"title": "Judul berita", "lead": "L" * 90, "paragraphs": ["P" * 100, "Q" * 100]}
        with patch.object(news_fetcher, "GEMINI_API_KEY", "test-key"), patch.object(news_fetcher, "fetch_source_material", return_value="S" * 600), patch.object(news_fetcher, "generate_editorial_draft", return_value=draft):
            news_fetcher.prepare_editorial_drafts([article])
        self.assertEqual(article["editorial_status"], "published")
        self.assertEqual(article["editorial_content"], draft)

    def test_insufficient_source_material_is_not_published(self):
        article = {"id": "auto-publish-2", "source_url": "https://example.com/story", "editorial_status": "source_material_available_needs_review"}
        with patch.object(news_fetcher, "GEMINI_API_KEY", "test-key"), patch.object(news_fetcher, "fetch_source_material", return_value="Too short"):
            news_fetcher.prepare_editorial_drafts([article])
        self.assertEqual(article["editorial_status"], "insufficient_source_material")
        self.assertNotIn("editorial_content", article)

    def test_existing_needs_review_drafts_migrate_to_published(self):
        previous = {"articles": [{"id": "old-draft", "editorial_status": "needs_review", "editorial_content": {"title": "Judul lama", "lead": "L" * 80, "paragraphs": ["P" * 80, "Q" * 80]}}, {"id": "approved-old", "editorial_status": "approved", "editorial_content": {"title": "Judul disetujui", "lead": "L" * 80, "paragraphs": ["P" * 80, "Q" * 80]}}]}
        with tempfile.TemporaryDirectory() as temp_dir:
            previous_path = os.path.join(temp_dir, "news.json")
            with open(previous_path, "w", encoding="utf-8") as handle:
                json.dump(previous, handle)
            current = [{"id": "old-draft"}, {"id": "approved-old"}]
            news_fetcher.preserve_existing_editorials(current, previous_path)
        self.assertEqual(current[0]["editorial_status"], "published")
        self.assertEqual(current[1]["editorial_status"], "approved")

    def test_publication_filter_keeps_only_indonesian_articles(self):
        articles = [{"id": "id-1", "language": "id"}, {"id": "en-1", "language": "en"}, {"id": "missing-language"}]
        visible = news_fetcher.filter_indonesian_articles(articles)
        self.assertEqual([item["id"] for item in visible], ["id-1"])

    def test_published_editorial_replaces_public_title_and_summary(self):
        article = {"id": "story-1", "title": "English source headline", "summary": "English source summary"}
        editorial = {"title": "Judul Indonesia", "lead": "Teras berita dalam Bahasa Indonesia", "paragraphs": ["Paragraf pertama.", "Paragraf kedua."]}
        previous = {"articles": [{"id": "story-1", "editorial_status": "published", "editorial_content": editorial}]}
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "news.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(previous, handle)
            news_fetcher.preserve_existing_editorials([article], path)
        self.assertEqual(article["title"], "Judul Indonesia")
        self.assertEqual(article["summary"], "Teras berita dalam Bahasa Indonesia")
        self.assertEqual(article["source_title"], "English source headline")

    def test_new_published_draft_sets_indonesian_card_title(self):
        article = {"id": "story-2", "title": "English title", "summary": "English summary", "source_url": "https://example.com/story"}
        draft = {"title": "Judul Indonesia", "lead": "Teras Indonesia yang cukup panjang", "paragraphs": ["P" * 100, "Q" * 100]}
        with patch.object(news_fetcher, "GEMINI_API_KEY", "test-key"), patch.object(news_fetcher, "fetch_source_material", return_value="S" * 600), patch.object(news_fetcher, "generate_editorial_draft", return_value=draft):
            news_fetcher.prepare_editorial_drafts([article])
        self.assertEqual(article["title"], "Judul Indonesia")
        self.assertEqual(article["summary"], "Teras Indonesia yang cukup panjang")
if __name__ == "__main__":
    unittest.main()
