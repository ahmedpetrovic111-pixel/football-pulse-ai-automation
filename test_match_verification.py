import unittest
from match_verification import inspect_match


class MatchVerificationTests(unittest.TestCase):
    def valid_match(self):
        return {
            "id": 42,
            "utcDate": "2026-12-01T20:00:00Z",
            "status": "FINISHED",
            "competition": {"name": "Premier League", "code": "PL"},
            "homeTeam": {"id": 1, "name": "Liverpool FC", "shortName": "Liverpool"},
            "awayTeam": {"id": 2, "name": "Sunderland AFC", "shortName": "Sunderland"},
            "score": {"fullTime": {"home": 2, "away": 1}},
        }

    def test_valid_finished_match_needs_external_confirmation(self):
        result = inspect_match(self.valid_match())
        self.assertEqual(result["integrity_status"], "DATA_INTEGRITY_OK")
        self.assertEqual(result["external_confirmation"], "PENDING_MANUAL_CHECK")

    def test_missing_finished_score_is_flagged(self):
        match = self.valid_match()
        match["score"]["fullTime"] = {"home": None, "away": 1}
        result = inspect_match(match)
        self.assertEqual(result["integrity_status"], "DATA_INTEGRITY_ISSUE")
        self.assertTrue(any("Skor akhir" in issue for issue in result["issues"]))

    def test_same_home_and_away_team_is_flagged(self):
        match = self.valid_match()
        match["awayTeam"]["id"] = match["homeTeam"]["id"]
        result = inspect_match(match)
        self.assertEqual(result["integrity_status"], "DATA_INTEGRITY_ISSUE")

    def test_scheduled_match_does_not_require_final_score(self):
        match = self.valid_match()
        match["status"] = "SCHEDULED"
        match.pop("score")
        result = inspect_match(match)
        self.assertEqual(result["integrity_status"], "DATA_INTEGRITY_OK")
        self.assertEqual(result["external_confirmation"], "NOT_APPLICABLE")


if __name__ == "__main__":
    unittest.main()
