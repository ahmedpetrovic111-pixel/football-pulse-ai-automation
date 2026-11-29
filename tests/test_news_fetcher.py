import unittest

import news_fetcher


class FootballPulseClassificationTests(unittest.TestCase):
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

    def test_premier_league_classification(self):
        title = "Liverpool menang dalam laga Premier League"
        self.assertEqual(
            news_fetcher.classify_article(title, "Liverpool meraih tiga poin."),
            "Premier League"
        )


if __name__ == "__main__":
    unittest.main()
