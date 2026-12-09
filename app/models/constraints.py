"""Database-level safeguards against scheduling conflicts.

The application checks every entry before it is saved (``ClashDetector``).
These safeguards are a second line of defence inside the database itself, so
that a conflicting *published* timetable cannot be stored even by a race
between two admins, a bug, or a script that writes to the database directly.

Scope
-----
* Only entries with ``status = 'published'`` are covered. Drafts may still
  clash in the database (for example rows imported from a spreadsheet), which
  is what the conflict report is for; the application still refuses to *save*
  a clashing draft through the UI.
* Partial unique indexes stop two published entries from sharing a teacher,
  room or section in the very same time slot (SQLite and PostgreSQL).
* Triggers stop two published entries from sharing a teacher, room or section
  in *overlapping* time slots on the same day, and stop a time slot that is
  in use from being moved so that published entries would overlap.
* On PostgreSQL the trigger takes a transaction-level advisory lock so two
  concurrent transactions cannot both pass the check.
* Other databases (e.g. MySQL) get no extra DDL; the application checks still
  apply.

Times are stored as zero-padded ``HH:MM`` strings, so string comparison in SQL
orders them correctly. Ranges are half-open: 09:00-10:00 and 10:00-11:00 do
not overlap.

The same statements are used by ``db.create_all()`` (through SQLAlchemy DDL
events) and by the Alembic migration ``0003``.
"""
from sqlalchemy import event, text

CONFLICT_MESSAGE = 'schedule conflict: a published entry already uses this teacher, room or section at an overlapping time'

PUBLISHED_INDEXES = {
    'ux_cts_published_teacher_slot': 'teacher_id',
    'ux_cts_published_room_slot': 'room_id',
    'ux_cts_published_section_slot': 'section_id',
}

# Names of every object created here (used by migrations/env.py so Alembic
# autogenerate does not try to drop them).
OBJECT_NAMES = set(PUBLISHED_INDEXES) | {
    'trg_cts_no_overlap_insert', 'trg_cts_no_overlap_update',
    'trg_slot_no_overlap_update', 'ctms_cts_no_overlap', 'ctms_slot_no_overlap',
}


def _index_sql():
    return [
        f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON class_time_schedule "
        f"({col}, time_slot_id) WHERE status = 'published'"
        for name, col in PUBLISHED_INDEXES.items()
    ]


# A published row NEW clashes with another published row e when they share a
# teacher, room or section and their slots are on the same day and overlap.
_SQLITE_ENTRY_CLASH = """
    SELECT RAISE(ABORT, '{msg}')
    WHERE NEW.status = 'published' AND EXISTS (
        SELECT 1
        FROM class_time_schedule e
        JOIN time_slots a ON a.id = e.time_slot_id
        JOIN time_slots b ON b.id = NEW.time_slot_id
        WHERE e.status = 'published'
          AND e.id IS NOT NEW.id
          AND (e.teacher_id = NEW.teacher_id OR e.room_id = NEW.room_id
               OR e.section_id = NEW.section_id)
          AND a.day = b.day
          AND a.start_time < b.end_time AND b.start_time < a.end_time
    );
""".format(msg=CONFLICT_MESSAGE)

SQLITE_STATEMENTS = _index_sql() + [
    f"""CREATE TRIGGER IF NOT EXISTS trg_cts_no_overlap_insert
    BEFORE INSERT ON class_time_schedule
    BEGIN {_SQLITE_ENTRY_CLASH} END""",
    f"""CREATE TRIGGER IF NOT EXISTS trg_cts_no_overlap_update
    BEFORE UPDATE OF teacher_id, room_id, section_id, time_slot_id, status
    ON class_time_schedule
    BEGIN {_SQLITE_ENTRY_CLASH} END""",
    f"""CREATE TRIGGER IF NOT EXISTS trg_slot_no_overlap_update
    BEFORE UPDATE OF day, start_time, end_time ON time_slots
    BEGIN
    SELECT RAISE(ABORT, '{CONFLICT_MESSAGE}')
    WHERE EXISTS (
        SELECT 1
        FROM class_time_schedule x
        JOIN class_time_schedule e
          ON e.id <> x.id
         AND (e.teacher_id = x.teacher_id OR e.room_id = x.room_id
              OR e.section_id = x.section_id)
        JOIN time_slots a ON a.id = e.time_slot_id
        WHERE x.time_slot_id = NEW.id
          AND x.status = 'published' AND e.status = 'published'
          AND (CASE WHEN a.id = NEW.id THEN NEW.day ELSE a.day END) = NEW.day
          AND (CASE WHEN a.id = NEW.id THEN NEW.start_time ELSE a.start_time END) < NEW.end_time
          AND NEW.start_time < (CASE WHEN a.id = NEW.id THEN NEW.end_time ELSE a.end_time END)
    );
    END""",
]

POSTGRES_STATEMENTS = _index_sql() + [
    f"""CREATE OR REPLACE FUNCTION ctms_cts_no_overlap() RETURNS trigger AS $$
    BEGIN
        IF NEW.status <> 'published' THEN
            RETURN NEW;
        END IF;
        -- Serialise publishing so concurrent transactions see each other.
        PERFORM pg_advisory_xact_lock(hashtext('ctms_schedule_conflicts'));
        IF EXISTS (
            SELECT 1
            FROM class_time_schedule e
            JOIN time_slots a ON a.id = e.time_slot_id
            JOIN time_slots b ON b.id = NEW.time_slot_id
            WHERE e.status = 'published'
              AND e.id IS DISTINCT FROM NEW.id
              AND (e.teacher_id = NEW.teacher_id OR e.room_id = NEW.room_id
                   OR e.section_id = NEW.section_id)
              AND a.day = b.day
              AND a.start_time < b.end_time AND b.start_time < a.end_time
        ) THEN
            RAISE EXCEPTION '{CONFLICT_MESSAGE}' USING ERRCODE = 'exclusion_violation';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql""",
    "DROP TRIGGER IF EXISTS trg_cts_no_overlap_insert ON class_time_schedule",
    """CREATE TRIGGER trg_cts_no_overlap_insert
    BEFORE INSERT OR UPDATE OF teacher_id, room_id, section_id, time_slot_id, status
    ON class_time_schedule
    FOR EACH ROW EXECUTE FUNCTION ctms_cts_no_overlap()""",
    f"""CREATE OR REPLACE FUNCTION ctms_slot_no_overlap() RETURNS trigger AS $$
    BEGIN
        PERFORM pg_advisory_xact_lock(hashtext('ctms_schedule_conflicts'));
        IF EXISTS (
            SELECT 1
            FROM class_time_schedule x
            JOIN class_time_schedule e
              ON e.id <> x.id
             AND (e.teacher_id = x.teacher_id OR e.room_id = x.room_id
                  OR e.section_id = x.section_id)
            JOIN time_slots a ON a.id = e.time_slot_id
            WHERE x.time_slot_id = NEW.id
              AND x.status = 'published' AND e.status = 'published'
              AND (CASE WHEN a.id = NEW.id THEN NEW.day ELSE a.day END) = NEW.day
              AND (CASE WHEN a.id = NEW.id THEN NEW.start_time ELSE a.start_time END) < NEW.end_time
              AND NEW.start_time < (CASE WHEN a.id = NEW.id THEN NEW.end_time ELSE a.end_time END)
        ) THEN
            RAISE EXCEPTION '{CONFLICT_MESSAGE}' USING ERRCODE = 'exclusion_violation';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql""",
    "DROP TRIGGER IF EXISTS trg_slot_no_overlap_update ON time_slots",
    """CREATE TRIGGER trg_slot_no_overlap_update
    BEFORE UPDATE OF day, start_time, end_time ON time_slots
    FOR EACH ROW EXECUTE FUNCTION ctms_slot_no_overlap()""",
]

SQLITE_DROP = [
    'DROP TRIGGER IF EXISTS trg_cts_no_overlap_insert',
    'DROP TRIGGER IF EXISTS trg_cts_no_overlap_update',
    'DROP TRIGGER IF EXISTS trg_slot_no_overlap_update',
] + [f'DROP INDEX IF EXISTS {n}' for n in PUBLISHED_INDEXES]

POSTGRES_DROP = [
    'DROP TRIGGER IF EXISTS trg_cts_no_overlap_insert ON class_time_schedule',
    'DROP TRIGGER IF EXISTS trg_slot_no_overlap_update ON time_slots',
    'DROP FUNCTION IF EXISTS ctms_cts_no_overlap()',
    'DROP FUNCTION IF EXISTS ctms_slot_no_overlap()',
] + [f'DROP INDEX IF EXISTS {n}' for n in PUBLISHED_INDEXES]


def statements_for(dialect_name, drop=False):
    if dialect_name == 'sqlite':
        return SQLITE_DROP if drop else SQLITE_STATEMENTS
    if dialect_name == 'postgresql':
        return POSTGRES_DROP if drop else POSTGRES_STATEMENTS
    return []


def install(connection):
    """Create the safeguards on an existing database (idempotent)."""
    for stmt in statements_for(connection.dialect.name):
        connection.execute(text(stmt))


def uninstall(connection):
    for stmt in statements_for(connection.dialect.name, drop=True):
        connection.execute(text(stmt))


def installed(connection):
    """Return the names of safeguard objects present in the database."""
    name = connection.dialect.name
    if name == 'sqlite':
        rows = connection.execute(text(
            "SELECT name FROM sqlite_master WHERE type IN ('index', 'trigger')"))
    elif name == 'postgresql':
        rows = connection.execute(text(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'class_time_schedule' "
            "UNION SELECT tgname FROM pg_trigger WHERE NOT tgisinternal"))
    else:
        return set()
    return {r[0] for r in rows} & OBJECT_NAMES


def published_conflicts(connection):
    """Pairs of published entries that would stop the safeguards installing."""
    return connection.execute(text("""
        SELECT x.id, e.id
        FROM class_time_schedule x
        JOIN class_time_schedule e
          ON e.id > x.id
         AND (e.teacher_id = x.teacher_id OR e.room_id = x.room_id
              OR e.section_id = x.section_id)
        JOIN time_slots a ON a.id = x.time_slot_id
        JOIN time_slots b ON b.id = e.time_slot_id
        WHERE x.status = 'published' AND e.status = 'published'
          AND a.day = b.day
          AND a.start_time < b.end_time AND b.start_time < a.end_time
        ORDER BY x.id, e.id
    """)).all()


def register(schedule_table):
    """Attach the DDL to ``create_all``.

    The schedule table is created after ``time_slots`` (it has a foreign key
    to it), so both tables exist when this runs.
    """
    def _after_create(target, connection, **kw):
        install(connection)
    event.listen(schedule_table, 'after_create', _after_create)


def is_conflict_error(exc):
    """True when a database error came from these safeguards."""
    text_ = str(getattr(exc, 'orig', exc)).lower()
    return 'schedule conflict' in text_ or any(n in text_ for n in PUBLISHED_INDEXES) \
        or ('unique' in text_ and 'class_time_schedule' in text_ and 'time_slot_id' in text_)
