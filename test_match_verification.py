import unittest

from match_verification import normalize_team, team_matches, verify_one


class MatchVerificationTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize_team("Manchester United FC"), "manchester united")

    def test_alias_match(self):
        self.assertTrue(team_matches("Manchester United FC", "Man United"))
        self.assertTrue(team_matches("Tottenham Hotspur FC", "Tottenham"))
        self.assertTrue(team_matches("Nottingham", "Nottingham Forest"))
        self.assertTrue(team_matches("Brighton Hove", "Brighton and Hove Albion"))
        self.assertTrue(team_matches("Barça", "Barcelona"))
        self.assertTrue(team_matches("Atleti", "Atlético Madrid"))

    def test_score_mismatch_is_flagged(self):
        match = {
            "id": 1, "utcDate": "2026-12-01T20:00:00Z", "status": "FINISHED",
            "competition": {"name": "Premier League", "code": "PL"},
            "homeTeam": {"shortName": "Arsenal"}, "awayTeam": {"shortName": "Chelsea"},
            "score": {"fullTime": {"home": 2, "away": 0}},
        }
        event = {
            "id": "e1", "date": "2026-12-01T20:00Z",
            "status": {"type": {"state": "post", "name": "STATUS_FINAL"}},
            "competitions": [{"competitors": [
                {"homeAway": "home", "score": "1", "team": {"displayName": "Arsenal"}},
                {"homeAway": "away", "score": "0", "team": {"displayName": "Chelsea"}},
            ]}],
        }
        self.assertEqual(verify_one(match, [event])["status"], "DATA_MISMATCH")

    def test_exact_match_is_verified(self):
        match = {
            "id": 2, "utcDate": "2026-12-01T20:00:00Z", "status": "FINISHED",
            "competition": {"name": "Premier League", "code": "PL"},
            "homeTeam": {"shortName": "Manchester United"}, "awayTeam": {"shortName": "Chelsea"},
            "score": {"fullTime": {"home": 2, "away": 1}},
        }
        event = {
            "id": "e2", "date": "2026-12-01T20:00Z",
            "status": {"type": {"state": "post", "name": "STATUS_FINAL"}},
            "competitions": [{"competitors": [
                {"homeAway": "home", "score": "2", "team": {"displayName": "Man United"}},
                {"homeAway": "away", "score": "1", "team": {"displayName": "Chelsea"}},
            ]}],
        }
        self.assertEqual(verify_one(match, [event])["status"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
