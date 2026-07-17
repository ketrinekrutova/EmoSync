import os
import asyncio
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from emosync import db, reports, risk, scheduler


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

    async def test_immediate_red_requires_multiple_bad_dimensions(self):
        row = await self._complete("2026-07-10", (2, 0, 0, 0))
        self.assertEqual(await risk.evaluate(10, 20, "2026-07-10", row), ("green", None))
        help_row = await self._complete("2026-07-11", (0, 0, 0, 1))
        self.assertEqual(
            await risk.evaluate(10, 20, "2026-07-11", help_row),
            ("green", None),
        )
        multiple_bad = await self._complete("2026-07-12", (2, 2, 0, 0))
        self.assertEqual(
            await risk.evaluate(10, 20, "2026-07-12", multiple_bad),
            ("red", "multiple_bad_marks"),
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
        await self._complete("2026-07-01", (2, 2, 1, 1))
        await self._complete("2026-07-04", (2, 2, 1, 0))
        row = await self._complete("2026-07-12", (0, 0, 0, 1))
        self.assertGreater(sum(risk.average(r) for r in await db.get_last_completed_responses(10, 20, "2026-07-12")) / 3, 3)
        self.assertEqual(
            await risk.evaluate(10, 20, "2026-07-12", row),
            ("red", "three_survey_average"),
        )

    async def test_reports_accept_seventy_percent_and_hide_names(self):
        day = "2026-07-10"
        team_id = await db.create_team("Team", "report01", 99, "17:00")
        await db.create_membership(99, team_id, "Lead", "admin")
        for user_id in range(1, 11):
            await db.create_membership(user_id, team_id, f"Person {user_id}", "member")
            await db.ensure_response_row(user_id, team_id, day)

        async def complete(user_id: int) -> None:
            for field, value in zip(db.ANSWER_FIELDS, (0, 0, 0, 0)):
                accepted, _row = await db.submit_expected_answer(
                    user_id, team_id, day, field, value
                )
                self.assertTrue(accepted)

        for user_id in range(1, 7):
            await complete(user_id)

        team = await db.get_team(team_id)
        with patch("emosync.reports.utils.today_str", return_value=day):
            report = await reports.build_today_report(team)
        self.assertIn("ответили 60%", report)
        self.assertIn("Статистика не сформирована", report)
        self.assertNotIn("Настроение:", report)

        await complete(7)
        with patch("emosync.reports.utils.today_str", return_value=day):
            report = await reports.build_today_report(team)
        self.assertIn("Ответили: 7 из 10 (70%)", report)
        self.assertIn("Настроение:", report)
        self.assertNotIn("Person", report)
        self.assertNotIn("Lead", report)

    async def test_weekly_participation_requires_seventy_percent_to_complete_two_of_three(self):
        days = ("2026-07-06", "2026-07-08", "2026-07-10")
        team_id = await db.create_team("Team", "weekly01", 99, "17:00")
        await db.create_membership(99, team_id, "Lead", "admin")
        for user_id in range(1, 11):
            await db.create_membership(user_id, team_id, f"Person {user_id}", "member")
            for day in days:
                await db.ensure_response_row(user_id, team_id, day)

        async def complete(user_id: int, day: str) -> None:
            for field, value in zip(db.ANSWER_FIELDS, (0, 0, 0, 0)):
                accepted, _row = await db.submit_expected_answer(
                    user_id, team_id, day, field, value
                )
                self.assertTrue(accepted)

        for user_id in range(1, 7):
            for day in days:
                await complete(user_id, day)
        for user_id in range(7, 11):
            await complete(user_id, days[0])

        team = await db.get_team(team_id)
        with patch("emosync.reports.week_period", return_value=(days[0], days[-1])):
            week_report = await reports.build_week_report_admin(team)
        self.assertIn("60% сотрудников ответили минимум на 2 из 3", week_report)
        self.assertIn("Статистика не сформирована", week_report)

        await complete(7, days[1])
        with patch("emosync.reports.week_period", return_value=(days[0], days[-1])):
            week_report = await reports.build_week_report_admin(team)
        self.assertIn("7 из 10 сотрудников (70%)", week_report)
        self.assertIn("анонимны", week_report)
        self.assertNotIn("Person", week_report)


class SurveyScheduleTests(unittest.TestCase):
    def test_new_survey_is_due_no_sooner_than_two_days_after_last_one(self):
        self.assertTrue(scheduler.is_survey_due(None, date(2026, 7, 13)))
        self.assertTrue(scheduler.is_survey_due("2026-07-13", date(2026, 7, 13)))
        self.assertFalse(scheduler.is_survey_due("2026-07-13", date(2026, 7, 14)))
        self.assertTrue(scheduler.is_survey_due("2026-07-13", date(2026, 7, 15)))
        self.assertFalse(scheduler.is_survey_due("2026-07-15", date(2026, 7, 16)))
        self.assertTrue(scheduler.is_survey_due("2026-07-15", date(2026, 7, 17)))


if __name__ == "__main__":
    unittest.main()
