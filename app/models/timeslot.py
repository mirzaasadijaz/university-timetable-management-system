import re

from app import db

DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

_TIME_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')


def parse_hhmm(value):
    """Return minutes since midnight for a 24-hour 'HH:MM' string, else None."""
    if not isinstance(value, str):
        return None
    m = _TIME_RE.match(value.strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def intervals_overlap(start_a, end_a, start_b, end_b):
    """Half-open interval overlap: 09:00-10:00 and 10:00-11:00 do NOT overlap."""
    return start_a < end_b and start_b < end_a


class TimeSlot(db.Model):
    __tablename__ = 'time_slots'
    id         = db.Column(db.Integer, primary_key=True)
    day        = db.Column(db.String(15), nullable=False)
    start_time = db.Column(db.String(8),  nullable=False)  # 'HH:MM'
    end_time   = db.Column(db.String(8),  nullable=False)  # 'HH:MM'
    label      = db.Column(db.String(50), nullable=True)

    __table_args__ = (db.UniqueConstraint('day', 'start_time', 'end_time'),)

    @property
    def display(self): return f'{self.day}  {self.start_time}–{self.end_time}'

    @property
    def start_minutes(self): return parse_hhmm(self.start_time)

    @property
    def end_minutes(self): return parse_hhmm(self.end_time)

    @property
    def duration_minutes(self):
        """Length in minutes (0 for an invalid range)."""
        return self.end_minutes - self.start_minutes if self.is_valid_range else 0

    @property
    def is_valid_range(self):
        s, e = self.start_minutes, self.end_minutes
        return s is not None and e is not None and s < e

    def overlaps(self, other):
        """True when both slots are on the same day and their times overlap."""
        if self.day != other.day or not (self.is_valid_range and other.is_valid_range):
            return False
        return intervals_overlap(self.start_minutes, self.end_minutes,
                                 other.start_minutes, other.end_minutes)

    def __repr__(self): return f'<TimeSlot {self.display}>'
