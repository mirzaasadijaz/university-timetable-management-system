from app import db

# Many-to-Many junction: Teacher <-> Course
teacher_courses = db.Table('teacher_courses',
    db.Column('teacher_id', db.Integer, db.ForeignKey('teachers.id'), primary_key=True),
    db.Column('course_id',  db.Integer, db.ForeignKey('courses.id'),  primary_key=True)
)

class Teacher(db.Model):
    __tablename__  = 'teachers'
    id             = db.Column(db.Integer, primary_key=True)
    # Optional link to a login account (role "teacher"). Teachers imported
    # from CSV, or without a login, have no linked account.
    user_id        = db.Column(db.Integer, db.ForeignKey('users.id'), unique=True, nullable=True)
    full_name      = db.Column(db.String(120), nullable=False)
    employee_code  = db.Column(db.String(20), unique=True, nullable=False)
    department_id  = db.Column(db.Integer, db.ForeignKey('departments.id'), nullable=True)
    designation    = db.Column(db.String(80), nullable=False, default='Lecturer')
    contact        = db.Column(db.String(20), nullable=True)
    # Weekly teaching cap in hours (SRS max_hours_per_week). None = no cap.
    max_hours_per_week = db.Column(db.Integer, nullable=True)

    user      = db.relationship('User', backref=db.backref('teacher_profile', uselist=False))
    courses   = db.relationship('Course', secondary=teacher_courses,
                   backref=db.backref('teachers', lazy='dynamic'))
    schedules = db.relationship('ClassTimeSchedule', backref='teacher', lazy='dynamic')

    def active_entries(self, published_only=False):
        from app.models.schedule import ClassTimeSchedule
        q = self.schedules.filter(ClassTimeSchedule.status != 'archived')
        if published_only:
            q = q.filter(ClassTimeSchedule.status == 'published')
        return q.all()

    def weekly_minutes(self, published_only=False):
        """Scheduled teaching time per week, from the length of each slot."""
        return sum(e.time_slot.duration_minutes for e in self.active_entries(published_only))

    def get_weekly_hours(self, published_only=False):
        """Scheduled hours per week (drafts and published; archived ignored)."""
        return round(self.weekly_minutes(published_only) / 60, 2)
    def __repr__(self): return f'<Teacher {self.full_name}>'
