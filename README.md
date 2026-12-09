# University Timetable Management System — Scheduling & Conflict Detection

A role-based Flask web application for building a university's weekly class timetable and
catching double-booked teachers, rooms and student groups before they reach students.

![Weekly timetable](docs/screenshots/weekly-timetable.png)

---

## Overview

Departments plan their timetables in spreadsheets or on paper, which makes it easy to
put one lecturer in two rooms at once, book a lab that is already taken, or give a class
two lectures in the same hour. These mistakes usually surface on the first day of term.

This system keeps teachers, courses, rooms, student sections and time slots in one
database. It can draft a conflict-free timetable automatically, checks every entry against
the existing schedule while you fill in the form and again when it is saved or published,
and the database itself refuses a published timetable that double-books anyone. A conflict
report scans the whole timetable on demand.

## Business use case

- **Timetable coordinators (admins)** enter and adjust schedule entries and get an
  immediate, specific explanation when an entry clashes with something already booked.
- **Academic managers** review the timetable, room and teacher schedules and the
  conflict report, and export the timetable, without being able to change it.
- **Teachers** sign in and see only their own published weekly timetable.
- **Super admins** manage accounts and are the only role allowed to delete records.

## Features

Everything listed here is implemented and covered by the test suite.

- **Weekly timetable grid** (Monday–Saturday) with filters by semester, section, time,
  teacher and room. Only *published* entries appear in the grid.
- **Teacher and room schedules**: pick a teacher or room in the grid filters; teachers are
  locked to their own timetable.
- **Automatic timetable generation**: places every course a section takes (credit hours ×
  60 minutes per week, labs × 180) into free slots, with a preview, alternative variations,
  and nothing saved until you confirm. Generated entries are drafts; *Publish All Drafts*
  publishes every draft that has no conflict. Also available as `flask generate-timetable`.
  See [How generation works](#automatic-timetable-generation).
- **Schedule entry management**: create, edit, delete and publish entries. New entries are
  saved as drafts.
- **Live conflict check** on the entry form: as you pick a teacher, course, section, room
  and slot, the form asks the server (`POST /api/check-clash`) and shows the conflicts, plus
  free time slots and free rooms of the right type and size that you can click to apply.
- **Conflict detection on save and on publish** for teachers, rooms, sections (student
  groups), overlapping time ranges, invalid time ranges, exact duplicate entries and rooms
  marked unavailable. A room smaller than the section produces a warning.
- **Conflict report** listing every conflicting pair in the stored schedule, with the
  reason and links to fix each entry; downloadable as CSV or PDF.
- **Database safeguards**: on SQLite and PostgreSQL, triggers and partial unique indexes
  refuse two published entries that share a teacher, room or section at overlapping times,
  even if two admins publish at the same instant.
- **Teacher workload report**: hours per week (from slot lengths) against each teacher's
  weekly cap, with over-cap and near-cap flags, CSV and PDF. Teachers see their own load
  on their dashboard.
- **PDF timetables**: printable weekly grid for a section, teacher or room (the grid's
  current filters), with the institution name. Teachers can download their own.
- **Master data**: departments, teachers (with the courses they can teach and a weekly hour
  cap), courses, rooms, sections (with the courses they take) and time slots, with search
  and pagination.
- **CSV import** of teachers and rooms with per-row validation results, and **CSV / Excel
  export** of the timetable.
- **User management** with four roles and a creation hierarchy.
- **Password reset by email**: one-hour, single-use links; SMTP or a console backend for
  development.
- **Security**: bcrypt password hashing, CSRF protection on every form, login lockout
  (5 failures → 15 minutes per username, plus a per-address limit), environment-based
  secret key, hardened session cookies, Content-Security-Policy, role checks on every route.
  Bootstrap and its icons are bundled, so the app makes no requests to other sites.

## Screenshots

All screenshots were taken from the application running locally with the fictional demo
data (`python seed.py --with-conflicts`), signed in as `demo_admin` unless noted.

| Dashboard | Live conflict check with suggestions |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Live conflict check](docs/screenshots/live-conflict-check.png) |

| Automatic generation preview | Teacher workload report |
|---|---|
| ![Generate timetable](docs/screenshots/generate-timetable.png) | ![Workload report](docs/screenshots/workload-report.png) |

| Entry rejected on save | Conflict detection report |
|---|---|
| ![Conflict rejected](docs/screenshots/schedule-conflict-rejected.png) | ![Conflict report](docs/screenshots/conflict-report.png) |

| PDF section timetable ([sample](docs/sample-section-timetable.pdf)) | Room schedule (Room A-101) |
|---|---|
| ![PDF timetable](docs/screenshots/timetable-pdf.png) | ![Room schedule](docs/screenshots/room-schedule.png) |

| Teacher's own timetable (`demo_teacher`) | Password reset request |
|---|---|
| ![Teacher schedule](docs/screenshots/teacher-schedule.png) | ![Forgot password](docs/screenshots/forgot-password.png) |

Also: [schedule creation with no conflicts](docs/screenshots/schedule-create.png),
[schedule list](docs/screenshots/schedule-list.png).

## System architecture

```
Browser ──HTTP──▶ Flask app (app factory: app/__init__.py)
                   ├── blueprints/   one module per area (auth, schedules, clashes, users …)
                   ├── services/     clash_detector · timetable_generator · occupancy · workload
                   │                 pdf_service · mailer · throttle · import/export
                   ├── models/       SQLAlchemy models + constraints.py (DB safeguards)
                   ├── templates/    Jinja2 + Bootstrap 5 (bundled in static/vendor)
                   ├── static/js/    schedule-form.js (live conflict check)
                   └── cli.py        init-db · upgrade-db · create-admin · seed-demo
                                     generate-timetable · db-safeguards
                   migrations/       Alembic revisions 0001–0003
                         │
                         ▼
                 SQLAlchemy ──▶ SQLite (development) / PostgreSQL or any SQLAlchemy DB
```

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, Flask 3 |
| ORM / migrations | Flask-SQLAlchemy, SQLAlchemy 2, Flask-Migrate (Alembic) |
| Auth | Flask-Login, Flask-Bcrypt |
| Forms / CSRF | Flask-WTF, WTForms |
| Frontend | Bootstrap 5.3, Bootstrap Icons |
| Export | csv, openpyxl, ReportLab (PDF) |
| Production server | Gunicorn (`wsgi:app`) |
| Tests | pytest, GitHub Actions (SQLite and PostgreSQL) |

## Database structure

| Table | Purpose | Key constraints |
|---|---|---|
| `users` | Login accounts and roles | unique `username`, unique `email` |
| `departments` | Academic departments | unique `name`, unique `code` |
| `teachers` | Teaching staff, optionally linked to a user, optional `max_hours_per_week` | unique `employee_code`, unique `user_id` (nullable) |
| `courses` | Courses with credit hours and type | unique `code` |
| `rooms` | Rooms with building, floor, capacity, availability | — |
| `sections` | Student groups (program, semester, name, strength) | — |
| `time_slots` | Day + start/end time (`HH:MM`) | unique (`day`, `start_time`, `end_time`) |
| `class_time_schedule` | Timetable entries | FKs to teacher, course, room, time slot, section (all required); indexes on (teacher, slot), (room, slot), (section, slot); published-entry safeguards (below) |
| `teacher_courses` | Courses a teacher may teach (used by generation) | composite primary key |
| `section_courses` | Courses a section takes (used by generation) | composite primary key |
| `login_throttle` | Failed-login and reset-request counters | unique `key` |

Deleting a teacher, course, room, section, time slot or department that is still used by
the timetable is refused. Deleting a user keeps their teacher record and timetable and only
removes the login link.

## Conflict detection logic

Implemented in [`app/services/clash_detector.py`](app/services/clash_detector.py).

1. The proposed time slot must exist and have a valid range (`HH:MM`, start before end).
2. The room must not be marked unavailable.
3. The system loads every active (draft or published, not archived) entry on the **same
   day** that uses the same teacher, room **or** section.
4. Two entries overlap when `start_a < end_b and start_b < end_a`. Ranges are half-open,
   so 09:00–10:00 and 10:00–11:00 can be booked back to back, while 09:30–10:30 or a
   08:00–12:00 lab block overlaps 09:00–10:00.
5. Each overlapping entry produces a message naming the resource, the other course,
   section, teacher or room, and the times, for example:
   *"Room A-101 is already booked for CS101 (section BS Computer Science · Sem 1 · A,
   Dr. Amina Rahimi) in the same time slot (Tuesday 10:00–11:30)."*
6. The same course for the same section in the same slot is reported as a **duplicate entry**.
7. When editing, the entry being edited is excluded from the check.

The check runs while the form is filled in (live check), when an entry is created, edited
or published, and when an in-use time slot's times are changed. The conflict report applies
the same rules to the whole stored schedule (sorted sweep per day), so conflicts in data
that predates validation or was inserted directly are still found.

When the live check finds a conflict it suggests (SRS F-CDE-06) time slots where the
teacher, the section and the chosen room are all free, and rooms free at the chosen time
that are available, seat the section, and match the room type (a lab for a lab course).
A room smaller than the section and a teacher going over their weekly cap are warnings.

### Database safeguards

[`app/models/constraints.py`](app/models/constraints.py) adds a second line of defence in
the database for **published** entries:

- partial unique indexes on (teacher, slot), (room, slot) and (section, slot) where
  `status = 'published'`;
- triggers that refuse an insert or update making a published entry overlap another
  published entry for the same teacher, room or section, and refuse moving an in-use time
  slot so that published entries would overlap;
- on PostgreSQL the trigger takes a transaction advisory lock, so two admins publishing
  clashing entries at the same moment cannot both succeed (covered by a test).

Drafts are deliberately not covered: the conflict report exists to find clashes in drafted
or imported data, and the app still refuses to save a clashing draft through the forms.
Other databases (for example MySQL) get no extra DDL and rely on the application checks.
If you change `class_time_schedule` or `time_slots` with an Alembic batch migration on
SQLite (which recreates the table), run `flask db-safeguards` afterwards to restore the
triggers.

## Automatic timetable generation

Implemented in [`app/services/timetable_generator.py`](app/services/timetable_generator.py),
under *Schedule → Generate Timetable* (admins) or `flask generate-timetable [--apply]`.

**Input.** The courses each section takes (*Manage → Sections*), the teachers allowed to
teach each course (*Manage → Teachers*), rooms, time slots, and everything already
scheduled. Existing draft and published entries are kept and counted.

**Weekly time per course.** Credit hours × 60 minutes for theory and seminar courses, × 180
for labs (one lab credit = a three-hour session), minus time already scheduled for that
section and course. A course counts as complete when no more than 30 minutes are missing.

**Hard rules.** No teacher, room or section double-booked (same overlap rule as above);
rooms available and seating the whole section; lab courses in lab rooms only and other
courses never in labs; a course at most once per day for a section; teacher weekly caps;
a section keeps the teacher it already has for a course, otherwise the least-loaded
qualified teacher is chosen; Monday–Saturday slots only.

**Preferences.** Theory sessions of at most two hours, slots that fit the remaining time,
days where the section and teacher teach least (spreads the week), the smallest room that
fits.

**Method.** Greedy placement of the most constrained course first, repeated up to 25 times
with seeded random tie-breaking (stopping early when everything is placed, or after 15
seconds), keeping the best result. A benchmark with 150 sections and 750 course
requirements runs one pass in about 3 seconds. It does not guarantee finding a complete
timetable when one exists; anything it cannot place is listed with the reason (no
qualified teacher, no room big enough, teachers at their cap, no common free slot). It
never creates a conflict. The plan is re-checked against the database when you save it,
and nothing is saved if the schedule changed in the meantime.

## User roles

| Capability | Super admin | Admin | Manager | Teacher |
|---|:-:|:-:|:-:|:-:|
| Own timetable | ✓ | ✓ | ✓ | ✓ (own only) |
| Own timetable as PDF | ✓ | ✓ | ✓ | ✓ (own only) |
| Full timetable grid, schedule list, conflict report, workload report, exports | ✓ | ✓ | ✓ | — |
| View teachers, courses, rooms, sections, departments | ✓ | ✓ | ✓ | — |
| Create / edit / publish schedule entries and master data, generate timetable, CSV import | ✓ | ✓ | — | — |
| Manage users | all roles | managers and teachers only | — | — |
| Delete records and users | ✓ | — | — | — |

Admins cannot view, edit, deactivate or create super admins or other admins, and nobody
can deactivate or delete their own account.

## Local installation

Requires Python 3.11 or newer.

```bash
git clone https://github.com/mirzaasadijaz/university-timetable-management-system.git
cd university-timetable-management-system
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env              # Windows: copy .env.example .env
```

## Environment configuration

Settings are read from environment variables (and from `.env`, which is git-ignored).
See [`.env.example`](.env.example).

| Variable | Development | Production |
|---|---|---|
| `APP_CONFIG` | `development` (default) | `production` |
| `SECRET_KEY` | optional; a random key is generated per run if unset (sessions reset on restart) | **required**, at least 32 characters; the app refuses to start otherwise |
| `DATABASE_URL` | optional; defaults to `instance/ctms_dev.db` (SQLite) | **required** |
| `SESSION_COOKIE_SECURE` | — | defaults to on; set `0` only if not served over HTTPS |
| `TRUST_PROXY_HEADERS` | `0` | number of reverse proxies in front of the app (usually `1`), so per-address login limits see the real client |
| `LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCKOUT_MINUTES`, `LOGIN_IP_MAX_ATTEMPTS`, `RESET_MAX_REQUESTS` | `5`, `15`, `20`, `5` | same |
| `MAIL_BACKEND` | `console` (emails printed to the terminal) | `smtp` when `MAIL_SERVER` is set, otherwise `disabled` (the reset page then says to ask an admin) |
| `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USE_TLS`, `MAIL_USE_SSL`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_DEFAULT_SENDER` | not needed | your SMTP provider's settings (port 587 + STARTTLS by default) |
| `APP_BASE_URL` | optional | **required with SMTP**, e.g. `https://timetable.example.edu`; reset links are built from it, never from the request's `Host` header |
| `INSTITUTION_NAME` | optional | name printed on PDF timetables |
| `DEMO_PASSWORD` | optional password for the demo accounts | not used |

Generate a secret key with:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Production mode also forces debug off, marks session and remember-me cookies `Secure`,
`HttpOnly` and `SameSite=Lax`, and sends `X-Content-Type-Options`, `X-Frame-Options` and
`Referrer-Policy` headers.

## Database initialization

For a fresh database with a real administrator:

```bash
flask init-db         # creates missing tables and the conflict safeguards, records the migration version
flask create-admin    # prompts for username, email and password (min 12 characters)
flask run             # http://127.0.0.1:5000
```

`flask upgrade-db` does the same job through the migrations and is safe to run on every
start (the Docker image does).

### Upgrading an existing database

Migrations are versioned in [`migrations/`](migrations/) (Flask-Migrate / Alembic):

| Revision | Change | Data changed? |
|---|---|---|
| `0001_baseline` | schema of the original release | — |
| `0002_teacher_user_nullable` | `teachers.user_id` becomes nullable (security upgrade) | no |
| `0003_safeguards` | `teachers.max_hours_per_week` (nullable), `login_throttle` table, database conflict safeguards | no |

Back up the database first, then:

```bash
flask upgrade-db
```

It works out which release created a database that has no migration history (databases
made with `init-db`/`create_all`), records that version, and applies the newer migrations.
The equivalent manual steps are `flask db stamp 0001_baseline` (original release) or
`flask db stamp 0002_teacher_user_nullable` (security upgrade), then `flask db upgrade`.

`0003` stops without changing anything if two **published** entries already clash; the
error lists them, and `flask db-safeguards --check` shows them too. Set one entry of each
pair back to draft (or fix it), then run the upgrade again. Downgrading with
`flask db downgrade 0002_teacher_user_nullable` removes the safeguards, the new table and
the new column.

These paths are covered by tests (fresh install, upgrade with data from the previous
schema, refusal on clashing published entries, downgrade) and were also run by hand on
SQLite and PostgreSQL 16.

## Demo data instructions

The seed script loads **fictional** departments, courses, teachers, rooms, sections,
time slots and 22 timetable entries, plus four demo accounts. Sections have their courses
and teachers their teachable courses and weekly caps, and three courses are left
unscheduled so *Generate Timetable* has something to place. No real people or student
records are included.

```bash
python seed.py                    # clean, conflict-free demo schedule
python seed.py --with-conflicts   # adds 2 conflicting draft entries (3 conflicts in the report)
python seed.py --reset            # wipe a development database first
# equivalent: flask seed-demo [--with-conflicts] [--reset]
```

Safety rules built into the script:

- it refuses to run when `APP_CONFIG=production`;
- it refuses to write into a database that already contains users, teachers or entries,
  unless you pass `--reset` (which drops and recreates all tables, so only use it on a
  development database).

To keep demo data separate from your own data, point it at its own file:

```bash
DATABASE_URL=sqlite:///demo.db python seed.py --with-conflicts
DATABASE_URL=sqlite:///demo.db flask run
```

Demo accounts (password `demo-pass-2026`, or `DEMO_PASSWORD` if set):

| Username | Role |
|---|---|
| `demo_superadmin` | Super admin |
| `demo_admin` | Admin |
| `demo_manager` | Manager |
| `demo_teacher` | Teacher (linked to Dr. Amina Rahimi) |

These credentials are public. Never load demo data into a deployment that is reachable
by others.

## Testing

```bash
python -m pytest -q
```

Each test runs against a fresh temporary SQLite database. The suite (380 tests) covers
application startup and configuration, package layout, authentication, login lockout and
rate limiting, password reset (tokens, expiry, single use, no account enumeration, SMTP),
the role permission matrix for every sensitive route (including anonymous access), models
and constraints, the database safeguards, migrations, creating and editing entries,
teacher / room / section conflicts, partial and containing overlaps, back-to-back slots,
duplicates, the live check API and its suggestions, timetable generation (rules, caps,
re-runs, determinism, re-validation on save), the workload report, PDF and CSV exports,
bundled assets, CSV import validation, CSV formula neutralisation and the demo seed.

To run the same suite against PostgreSQL, point it at an empty throwaway database:

```bash
CTMS_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/ctms_test python -m pytest -q
```

GitHub Actions runs the suite on Python 3.11, 3.12 and 3.13 with SQLite and on Python 3.12
with PostgreSQL 16 for every push and pull request
([`.github/workflows/tests.yml`](.github/workflows/tests.yml)), checks that the migrations
apply cleanly to an empty PostgreSQL database, and checks that the production
configuration refuses to start without a secret key.

## Deployment

**Not deployed yet.** Everything needed is in the repository; choosing a host and creating
accounts and secrets there is up to the owner.

The production entry point is [`wsgi.py`](wsgi.py), which always uses the production
configuration. `GET /healthz` returns `{"status": "ok"}` when the app can reach its
database (for load balancer and platform health checks).

### Option 1: Docker Compose on a server (app + PostgreSQL)

```bash
cp .env.example .env   # set APP_CONFIG=production, SECRET_KEY, POSTGRES_PASSWORD, APP_BASE_URL, MAIL_*
docker compose up -d --build
docker compose exec web flask create-admin
```

[`docker-compose.yml`](docker-compose.yml) runs PostgreSQL 16 with a named volume and the
app on `127.0.0.1:8000`. Put an HTTPS reverse proxy (Caddy, nginx, Traefik) in front and
set `TRUST_PROXY_HEADERS=1`.

### Option 2: a container platform (Render, Railway, Fly.io, Azure App Service, …)

Build from the [`Dockerfile`](Dockerfile). On start the container runs `flask upgrade-db`
and then Gunicorn on `$PORT` (default 8000) with `$WEB_CONCURRENCY` workers (default 3).
Provide a managed PostgreSQL database and set at least `SECRET_KEY`, `DATABASE_URL`
(`postgresql+psycopg://…`; a `postgres://` URL from the platform must be rewritten with
the `postgresql+psycopg://` prefix), `TRUST_PROXY_HEADERS=1`, and for password reset
`APP_BASE_URL` and `MAIL_*`. Then run `flask create-admin` once from the platform's shell.

### Option 3: without containers

```bash
export APP_CONFIG=production SECRET_KEY=<random 64 hex characters>
export DATABASE_URL=postgresql+psycopg://user:password@host/ctms
flask --app wsgi upgrade-db
flask --app wsgi create-admin
gunicorn --bind 0.0.0.0:8000 --workers 3 wsgi:app
```

On Windows, Gunicorn is not available; use `waitress-serve --port=8000 wsgi:app`
(`pip install waitress`).

Serve the app over HTTPS; session cookies are `Secure` in production. Login counters live
in the database, so lockouts work across several workers. If you run a public demo, use a
separate database seeded with the fictional data, give visitors only the manager or
teacher demo accounts, and reset the database regularly.

## Limitations

These are known gaps. Some appear in the SRS document (`CTMS (SRS).pdf`) but are **not**
implemented:

- Timetable generation is a heuristic: it can miss a complete timetable that exists (it
  reports what it could not place), it does not optimise for teacher preferences or room
  changes, and it treats all Monday–Saturday slots as equally usable.
- No activity log, no session timeout after inactivity, no Excel/CSV schedule import (only
  teachers and rooms), no room utilisation heatmap.
- The weekly grid shows Monday to Saturday and published entries only.
- Database safeguards cover published entries only, and only on SQLite and PostgreSQL.
- The login lockout is per username, as the SRS asks, so someone who knows a username can
  keep that account locked by repeatedly failing to log in; the per-address limit and the
  15-minute expiry limit the impact, and an admin cannot unlock it early except by the
  user resetting their password.
- Some templates still use inline scripts, so the Content-Security-Policy allows
  `'unsafe-inline'` for scripts.
- There is no archive action in the interface, although archived entries are ignored by
  the checks if set directly in the database.
- Not deployed anywhere yet (see [Deployment](#deployment)).

## Author

**Asad** — [github.com/mirzaasadijaz](https://github.com/mirzaasadijaz)

Released for educational use.
