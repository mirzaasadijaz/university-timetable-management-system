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
database. Every timetable entry is checked against the existing schedule when it is
created, edited or published, and a conflict report scans the whole timetable on demand.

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
- **Schedule entry management**: create, edit, delete and publish entries. New entries are
  saved as drafts.
- **Conflict detection on save and on publish** for teachers, rooms, sections (student
  groups), overlapping time ranges, invalid time ranges, exact duplicate entries and rooms
  marked unavailable. A room smaller than the section produces a warning.
- **Conflict report** listing every conflicting pair in the stored schedule, with the
  reason and links to fix each entry.
- **Master data**: departments, teachers, courses, rooms, sections and time slots, with
  search and pagination.
- **CSV import** of teachers and rooms with per-row validation results, and **CSV / Excel
  export** of the timetable.
- **User management** with four roles and a creation hierarchy.
- **Security**: bcrypt password hashing, CSRF protection on every form, environment-based
  secret key, hardened session cookies, role checks on every route.

## Screenshots

All screenshots were taken from the application running locally with the fictional demo
data (`python seed.py --with-conflicts`), signed in as `demo_admin` unless noted.

| Dashboard | Schedule creation |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Schedule creation form](docs/screenshots/schedule-create.png) |

| Entry rejected with conflict reasons | Conflict detection report |
|---|---|
| ![Conflict rejected](docs/screenshots/schedule-conflict-rejected.png) | ![Conflict report](docs/screenshots/conflict-report.png) |

| Room schedule (Room A-101) | Teacher's own timetable (`demo_teacher`) |
|---|---|
| ![Room schedule](docs/screenshots/room-schedule.png) | ![Teacher schedule](docs/screenshots/teacher-schedule.png) |

Schedule list with filters: [docs/screenshots/schedule-list.png](docs/screenshots/schedule-list.png)

## System architecture

```
Browser ──HTTP──▶ Flask app (app factory: app/__init__.py)
                   ├── blueprints/   one module per area (auth, schedules, clashes, users …)
                   ├── services/     clash_detector.py · import_service.py · export_service.py
                   ├── models/       SQLAlchemy models
                   ├── templates/    Jinja2 + Bootstrap 5 (loaded from the jsDelivr CDN)
                   └── cli.py        flask init-db · create-admin · seed-demo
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
| Export | csv, openpyxl |
| Production server | Gunicorn (`wsgi:app`) |
| Tests | pytest, GitHub Actions |

## Database structure

| Table | Purpose | Key constraints |
|---|---|---|
| `users` | Login accounts and roles | unique `username`, unique `email` |
| `departments` | Academic departments | unique `name`, unique `code` |
| `teachers` | Teaching staff, optionally linked to a user | unique `employee_code`, unique `user_id` (nullable) |
| `courses` | Courses with credit hours and type | unique `code` |
| `rooms` | Rooms with building, floor, capacity, availability | — |
| `sections` | Student groups (program, semester, name, strength) | — |
| `time_slots` | Day + start/end time (`HH:MM`) | unique (`day`, `start_time`, `end_time`) |
| `class_time_schedule` | Timetable entries | FKs to teacher, course, room, time slot, section (all required); indexes on (teacher, slot), (room, slot), (section, slot) |
| `teacher_courses`, `section_courses` | Many-to-many link tables | composite primary keys |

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

The check runs when an entry is created, edited or published, and when an in-use time
slot's times are changed. The conflict report applies the same rules to the whole stored
schedule (sorted sweep per day), so conflicts in data that predates validation or was
inserted directly are still found.

## User roles

| Capability | Super admin | Admin | Manager | Teacher |
|---|:-:|:-:|:-:|:-:|
| Own timetable | ✓ | ✓ | ✓ | ✓ (own only) |
| Full timetable grid, schedule list, conflict report, exports | ✓ | ✓ | ✓ | — |
| View teachers, courses, rooms, sections, departments | ✓ | ✓ | ✓ | — |
| Create / edit / publish schedule entries and master data, CSV import | ✓ | ✓ | — | — |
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
flask init-db         # creates missing tables, never drops or alters existing ones
flask create-admin    # prompts for username, email and password (min 12 characters)
flask run             # http://127.0.0.1:5000
```

### Upgrading an existing database

This release changes one column: `teachers.user_id` is now **nullable**, so teachers
without a login account (for example from CSV import) can be stored. No data is changed.
Databases created by the previous version still work, but adding a teacher without a
linked account will fail until the column is relaxed. With Flask-Migrate (batch mode is
enabled for SQLite):

```bash
flask db init                                  # only if there is no migrations/ folder yet
flask db migrate -m "teachers.user_id nullable"   # detects only this column change
flask db upgrade
```

This sequence was tested on a SQLite database created by the previous version. Back up the database file first. Note that `migrations/` is currently listed in
`.gitignore`; remove that line if you want to version the migration scripts.

## Demo data instructions

The seed script loads **fictional** departments, courses, teachers, rooms, sections,
time slots and 22 timetable entries, plus four demo accounts. No real people or student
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

Each test runs against a fresh temporary SQLite database. The suite (237 tests) covers
application startup and configuration, package layout, authentication, the role
permission matrix for every sensitive route (including anonymous access), models and
constraints, creating and editing entries, teacher / room / section conflicts, partial and
containing overlaps, back-to-back slots, duplicates, invalid inputs, CSV import validation,
CSV formula neutralisation and the demo seed.

GitHub Actions runs the suite on Python 3.11, 3.12 and 3.13 for every push and pull request
([`.github/workflows/tests.yml`](.github/workflows/tests.yml)), and checks that the
production configuration refuses to start without a secret key.

## Deployment

The production entry point is [`wsgi.py`](wsgi.py), which always uses the production
configuration.

```bash
export APP_CONFIG=production
export SECRET_KEY=<random 64 hex characters>
export DATABASE_URL=postgresql+psycopg://user:password@host/ctms   # install the driver, e.g. pip install "psycopg[binary]"
flask init-db
flask create-admin
gunicorn --bind 0.0.0.0:8000 --workers 3 wsgi:app
```

On Windows, Gunicorn is not available; use `waitress-serve --port=8000 wsgi:app`
(`pip install waitress`).

A [`Dockerfile`](Dockerfile) is included:

```bash
docker build -t ctms .
docker run -p 8000:8000 -e SECRET_KEY=... -e DATABASE_URL=... ctms
# first run: create tables and an admin
docker run -it -e SECRET_KEY=... -e DATABASE_URL=... ctms flask init-db
docker run -it -e SECRET_KEY=... -e DATABASE_URL=... ctms flask create-admin
```

Serve the app behind HTTPS (for example a reverse proxy such as nginx or a platform's
TLS termination); session cookies are `Secure` in production. If you run a public demo,
use a separate database seeded with the fictional data, give visitors only the manager or
teacher demo accounts, and reset the database regularly.

## Limitations

These are known gaps. Some appear in the SRS document (`CTMS (SRS).pdf`) but are **not**
implemented:

- No automatic timetable generation; entries are created by hand and validated.
- No password reset by email, no AJAX conflict check while filling the form, no PDF export,
  no resolution suggestions, no teacher workload cap report, no activity log.
- The weekly grid shows Monday to Saturday and published entries only.
- Conflicts are enforced in application code, not by database constraints, so two admins
  saving clashing entries at the same instant could both succeed; the conflict report will
  still show the result.
- There is no archive action in the interface, although archived entries are ignored by
  the checks if set directly in the database.
- No login rate limiting; put the app behind a proxy that limits requests if exposed to
  the internet.
- Bootstrap is loaded from a CDN, so pages are unstyled without internet access.
- Course–teacher and course–section link tables exist in the schema but have no
  management screens.

## Author

**Asad** — [github.com/mirzaasadijaz](https://github.com/mirzaasadijaz)

Released for educational use.
