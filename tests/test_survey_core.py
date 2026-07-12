import os
import asyncio
import tempfile
import unittest

from emosync import db, risk


class SurveyCoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(handle)
        await db.init_db(self.path)

    async def asyncTearDown(self):
        await db.close_db()
        os.unlink(self.path)

    async def _complete(self, day, values):
        await db.ensure_response_row(10, 20, day)
        for field, value in zip(db.ANSWER_FIELDS, values):
            accepted, row = await db.submit_expected_answer(10, 20, day, field, value)
            self.assertTrue(accepted)
        return row

    async def test_only_next_answer_is_accepted_and_completion_is_idempotent(self):
        await db.ensure_response_row(10, 20, "2026-07-10")
        accepted, _ = await db.submit_expected_answer(10, 20, "2026-07-10", "load", 2)
        self.assertFalse(accepted)
        accepted, _ = await db.submit_expected_answer(10, 20, "2026-07-10", "mood", 2)
        self.assertTrue(accepted)
        accepted, _ = await db.submit_expected_answer(10, 20, "2026-07-10", "mood", 0)
        self.assertFalse(accepted)

        for field in ("load", "blockers", "need_help"):
            accepted, row = await db.submit_expected_answer(
                10, 20, "2026-07-10", field, 0
            )
            self.assertTrue(accepted)
        accepted, unchanged = await db.submit_expected_answer(
            10, 20, "2026-07-10", "need_help", 1
        )
        self.assertFalse(accepted)
        self.assertEqual(unchanged["need_help"], 0)
        self.assertTrue(await db.claim_red_alert(10, 20, "2026-07-10"))
        self.assertFalse(await db.claim_red_alert(10, 20, "2026-07-10"))

    async def test_concurrent_final_submissions_have_one_winner(self):
        await db.ensure_response_row(10, 20, "2026-07-10")
        for field in ("mood", "load", "blockers"):
            accepted, _ = await db.submit_expected_answer(10, 20, "2026-07-10", field, 0)
            self.assertTrue(accepted)
        results = await asyncio.gather(
            db.submit_expected_answer(10, 20, "2026-07-10", "need_help", 0),
            db.submit_expected_answer(10, 20, "2026-07-10", "need_help", 1),
        )
        self.assertEqual(sum(accepted for accepted, _row in results), 1)

    async def test_delivery_lease_resumes_changed_field_and_is_reclaimable(self):
        self.assertTrue(await db.claim_survey_delivery(10, 20, "2026-07-10", "mood"))
        self.assertFalse(await db.claim_survey_delivery(10, 20, "2026-07-10", "mood"))
        await db.mark_survey_delivery_sent(10, 20, "2026-07-10", "mood")
        self.assertFalse(
            await db.claim_survey_delivery(10, 20, "2026-07-10", "mood", lease_seconds=0)
        )
        self.assertTrue(await db.claim_survey_delivery(10, 20, "2026-07-10", "load"))
        self.assertTrue(
            await db.claim_survey_delivery(10, 20, "2026-07-10", "load", lease_seconds=0)
        )

    async def test_failed_alert_claim_can_be_released_and_rediscovered(self):
        team_id = await db.create_team("Team", "code1234", 99, "17:00")
        await db.create_membership(10, team_id, "Member", "member")
        await db.ensure_response_row(10, team_id, "2026-07-10")
        for field, value in zip(db.ANSWER_FIELDS, (0, 0, 0, 1)):
            accepted, _ = await db.submit_expected_answer(
                10, team_id, "2026-07-10", field, value
            )
            self.assertTrue(accepted)
        self.assertTrue(await db.claim_red_alert(10, team_id, "2026-07-10"))
        await db.release_red_alert(10, team_id, "2026-07-10")
        candidates = await db.get_completed_alert_candidates()
        self.assertEqual([(row["user_id"], row["team_id"]) for row in candidates], [(10, team_id)])
        self.assertTrue(await db.claim_red_alert(10, team_id, "2026-07-10"))
        await db.mark_red_alert_sent(10, team_id, "2026-07-10")
        self.assertEqual(await db.get_completed_alert_candidates(), [])

    async def test_no_single_bad_day_red_except_explicit_help(self):
        row = await self._complete("2026-07-10", (2, 2, 1, 0))
        self.assertEqual(await risk.evaluate(10, 20, "2026-07-10", row), ("green", None))
        help_row = await self._complete("2026-07-11", (0, 0, 0, 1))
        self.assertEqual(
            await risk.evaluate(10, 20, "2026-07-11", help_row),
            ("red", "explicit_help"),
        )

    async def test_same_bad_dimension_across_last_three_completed_surveys(self):
        await self._complete("2026-07-03", (2, 0, 0, 0))
        await self._complete("2026-07-06", (2, 0, 0, 0))  # weekend gap is irrelevant
        row = await self._complete("2026-07-10", (2, 0, 0, 0))
        self.assertEqual(
            await risk.evaluate(10, 20, "2026-07-10", row),
            ("red", "repeated_bad_mark"),
        )

    async def test_three_response_overall_mean_strictly_above_three(self):
        await self._complete("2026-07-01", (2, 2, 0, 0))
        await self._complete("2026-07-04", (0, 2, 1, 0))
        row = await self._complete("2026-07-12", (2, 0, 1, 0))
        self.assertGreater(sum(risk.average(r) for r in await db.get_last_completed_responses(10, 20, "2026-07-12")) / 3, 3)
        self.assertEqual(
            await risk.evaluate(10, 20, "2026-07-12", row),
            ("red", "three_survey_average"),
        )


if __name__ == "__main__":
    unittest.main()
