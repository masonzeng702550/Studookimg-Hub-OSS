from app.models import db, Room, TimeSlot


def seed_data():
    """Insert default rooms and time slots on first run.

    Override these defaults to match your venue. Existing rows are not modified.
    """

    if Room.query.first() is None:
        rooms = [Room(name=f'Room {chr(ord("A") + i)}', display_order=i + 1) for i in range(8)]
        db.session.add_all(rooms)
        db.session.commit()

    if TimeSlot.query.first() is None:
        slots = [
            TimeSlot(slot_number=1, label='Period 1', start_time='08:00', end_time='09:00'),
            TimeSlot(slot_number=2, label='Period 2', start_time='09:00', end_time='10:00'),
            TimeSlot(slot_number=3, label='Period 3', start_time='10:15', end_time='11:15'),
            TimeSlot(slot_number=4, label='Period 4', start_time='11:15', end_time='12:15'),
            TimeSlot(slot_number=5, label='Lunch',    start_time='12:15', end_time='13:15'),
            TimeSlot(slot_number=6, label='Period 5', start_time='13:15', end_time='14:15'),
            TimeSlot(slot_number=7, label='Period 6', start_time='14:15', end_time='15:15'),
            TimeSlot(slot_number=8, label='Period 7', start_time='15:30', end_time='16:30'),
            TimeSlot(slot_number=9, label='Period 8', start_time='16:30', end_time='17:30'),
        ]
        db.session.add_all(slots)
        db.session.commit()
