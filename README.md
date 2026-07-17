# EmoSync

EmoSync is a Russian-language Telegram bot for fast, recurring collection of a team's emotional state. Its primary user is a **team lead**.

The product helps a lead quickly understand how the team is doing and notice when somebody may need attention or support. The current MVP detects this through negative survey answers, an explicit request for help, or a sustained sequence of mediocre scores. It is an early-warning and conversation-support tool, not a clinical diagnostic system.

## Current goal

The immediate goal is to test the MVP with real Telegram flows, find bugs, and validate the important product decisions before expanding the product.

The current testing priorities are:

1. Make the bot reproducible with Docker Compose.
2. Exercise team creation, invitation, survey delivery, answers, and anonymous reports.
3. Review the implementation for functional bugs, privacy risks, misleading behavior, and critical product decisions.
4. Produce a prioritized fix list before adding larger features.

## User roles

### Team lead

The lead creates a team, invites members, chooses the survey time, and watches anonymous team reports. Individual answers and identities are never shown in reports.

### Team member

A member joins through an invitation link and answers a short recurring survey about mood, workload, blockers, and whether help is needed.

## Main flow

1. A lead starts the bot and creates a team.
2. The bot generates a Telegram invitation link.
3. Members join the team through that link.
4. Every two days on weekdays, the bot sends each non-lead member four short questions at the team's configured time.
5. The bot scores completed answers and detects potentially concerning states.
6. The lead can see only anonymous team-level statistics. Weekly statistics are shown when at least 70% of team members completed at least 2 of 3 surveys; otherwise the bot reports the participation percentage.
7. Weekly and monthly digests summarize the previous completed week and month.

There is no manual **Start survey** button in the current code. Surveys are initiated automatically by the scheduler. The product should keep this automatic flow and should not add a manual start button at this stage.

## Risk signals

The survey collects:

- mood: good, neutral, or difficult;
- workload: low, medium, or high;
- presence of blockers;
- an explicit request for help.

A response contributes to the red tier immediately when at least two metrics are high-risk. Otherwise it becomes red after a concerning mark repeats in three consecutive completed surveys, or when the overall score across three consecutive completed surveys is worse than 3/5.

Risk tiers are calculated internally and included only in anonymous team aggregates. Individual answers and names are never attached to survey results. Team leads do not complete surveys themselves. The MVP uses one shared configured timezone for every team.

Invitation links expire after 48 hours or after 15 successful joins, whichever comes first. A lead can generate a fresh link from the menu. Members can leave a team from their profile, and a lead can remove members from the participant list.

These rules are product heuristics for MVP testing. They have not been clinically validated and must not be presented as a medical or psychological diagnosis.

## Weekend testing flag

Production-like behavior skips survey delivery on Saturday and Sunday. For faster testing, weekend delivery can be enabled with:

```env
SURVEYS_ON_WEEKENDS=true
```

The default is `false`. The flag changes survey delivery only; scheduled weekly and monthly digests continue to use their configured schedules.

## Run with Docker Compose

1. Copy `.env.example` to `.env`.
2. Put the Telegram bot token in `BOT_TOKEN`.
3. Set `SURVEYS_ON_WEEKENDS=true` when weekend delivery is useful for testing.
4. Start the bot:

```bash
docker compose up --build
```

The SQLite database is stored in the `emosync-data` Docker volume.

## Run locally

Python 3.11 or newer is recommended.

```bash
python -m venv .venv
python -m pip install -r requirements.txt
python -m emosync.bot
```

Configuration is loaded from `.env`:

```env
BOT_TOKEN=123456:your-telegram-bot-token
TIMEZONE=Europe/Warsaw
DB_PATH=emosync.db
SURVEYS_ON_WEEKENDS=false
```

## Architecture

- `emosync/bot.py` starts aiogram polling and the scheduler.
- `emosync/handlers/` contains onboarding, menus, profile editing, and survey-answer flows.
- `emosync/scheduler.py` dispatches surveys and periodic digests.
- `emosync/risk.py` evaluates response signals.
- `emosync/reports.py` builds lead and member reports.
- `emosync/db.py` stores teams, memberships, active-team selection, and responses in SQLite.

The current implementation is a single-process MVP using Telegram long polling, SQLite, aiogram, and APScheduler.

## Review plan

After Docker Compose and the weekend flag are in place, three independent reviewers should audit:

1. Runtime correctness, data integrity, scheduling, and failure handling.
2. Telegram user flows, product behavior, and edge cases.
3. Privacy, security, risk scoring, and critical product decisions.

The findings should then be reproduced or confirmed against the code, deduplicated, and ranked by user impact and urgency before implementation work begins.
