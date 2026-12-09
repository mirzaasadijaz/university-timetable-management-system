"""Student sections / class groups (e.g. BSCS Semester 3, Section A)."""
from app import db
from app.models.course import section_courses

class Section(db.Model):
    __tablename__ = 'sections'
    id       = db.Column(db.Integer, primary_key=True)
    name     = db.Column(db.String(50), nullable=False)
    program  = db.Column(db.String(80), nullable=False)
    semester = db.Column(db.Integer, nullable=False, default=1)
    strength = db.Column(db.Integer, nullable=False, default=0)

    courses  = db.relationship('Course', secondary=section_courses,
                  backref=db.backref('sections', lazy='dynamic'))
    schedules= db.relationship('ClassTimeSchedule', backref='section', lazy='dynamic')

    @property
    def label(self):
        """Unambiguous display name, e.g. 'BS Computer Science · Sem 3 · A'."""
        return f'{self.program} · Sem {self.semester} · {self.name}'

    def __repr__(self): return f'<Section {self.name}>'
