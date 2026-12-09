from app import db

class Room(db.Model):
    __tablename__  = 'rooms'
    id             = db.Column(db.Integer, primary_key=True)
    room_number    = db.Column(db.String(20),  nullable=False)
    floor          = db.Column(db.String(20))
    building       = db.Column(db.String(80))
    capacity       = db.Column(db.Integer,     nullable=False, default=40)
    room_type      = db.Column(db.String(20),  nullable=False, default='classroom')
    # room_type: 'classroom', 'lab', 'seminar', 'auditorium'
    is_available   = db.Column(db.Boolean, default=True)

    def is_free_at(self, time_slot_id, exclude_id=None):
        """True if no active entry in this room overlaps the given slot."""
        from app.models.schedule import ClassTimeSchedule
        from app.models.timeslot import TimeSlot
        from app import db
        slot = db.session.get(TimeSlot, time_slot_id)
        if slot is None:
            return False
        q = ClassTimeSchedule.query.filter(ClassTimeSchedule.room_id == self.id,
                                           ClassTimeSchedule.status != 'archived')
        if exclude_id: q = q.filter(ClassTimeSchedule.id != exclude_id)
        return not any(slot.overlaps(e.time_slot) for e in q.all())

    def __repr__(self): return f'<Room {self.room_number} ({self.building})>'
