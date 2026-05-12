from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime, timezone, timedelta
import uuid

db = SQLAlchemy()

TW_TZ = timezone(timedelta(hours=8))

def now_tw():
    """Return current time in UTC+8 (Taiwan)."""
    return datetime.now(TW_TZ).replace(tzinfo=None)

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # 'student' or 'teacher'
    calendar_token = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    google_token = db.Column(db.Text)  # JSON: {access_token, refresh_token, ...}
    created_at = db.Column(db.DateTime, default=now_tw)
    last_login = db.Column(db.DateTime, default=now_tw)


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(10), nullable=False)
    display_order = db.Column(db.Integer, nullable=False)


class TimeSlot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    slot_number = db.Column(db.Integer, nullable=False)
    label = db.Column(db.String(20), nullable=False)
    start_time = db.Column(db.String(5), nullable=False)   # "08:25"
    end_time = db.Column(db.String(5), nullable=False)      # "09:15"


class SlotAvailability(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey('room.id'), nullable=False)
    date = db.Column(db.Date, nullable=False)
    slot_id = db.Column(db.Integer, db.ForeignKey('time_slot.id'), nullable=False)
    is_open = db.Column(db.Boolean, default=True)
    updated_by = db.Column(db.Integer, db.ForeignKey('user.id'))
    updated_at = db.Column(db.DateTime, default=now_tw)
    __table_args__ = (db.UniqueConstraint('room_id', 'date', 'slot_id'),)


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey('room.id'), nullable=False)
    date = db.Column(db.Date, nullable=False)
    slot_id = db.Column(db.Integer, db.ForeignKey('time_slot.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(20), default='active')
    is_quiet = db.Column(db.Boolean, default=False)
    gcal_event_id = db.Column(db.String(200))  # Google Calendar event ID
    check_in_at = db.Column(db.DateTime, nullable=True)
    check_out_at = db.Column(db.DateTime, nullable=True)
    checkout_photo = db.Column(db.Text, nullable=True)  # base64 JPEG, auto-deleted after 7 days
    created_at = db.Column(db.DateTime, default=now_tw)
    cancelled_at = db.Column(db.DateTime)
    cancelled_by = db.Column(db.Integer, db.ForeignKey('user.id'))

    room = db.relationship('Room')
    user = db.relationship('User', foreign_keys=[user_id])
    slot = db.relationship('TimeSlot')
    canceller = db.relationship('User', foreign_keys=[cancelled_by])


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(20), nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey('room.id'))
    date = db.Column(db.Date)
    slot_id = db.Column(db.Integer, db.ForeignKey('time_slot.id'))
    target_user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    note = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=now_tw)

    actor = db.relationship('User', foreign_keys=[actor_id])
    room = db.relationship('Room')
    slot = db.relationship('TimeSlot')
    target_user = db.relationship('User', foreign_keys=[target_user_id])


class CheckinDevice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    session_token = db.Column(db.String(128), unique=True, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=now_tw)


class CheckinNotification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey('booking.id'), nullable=False)
    type = db.Column(db.String(20), nullable=False)  # 'no_checkin' or 'no_checkout'
    created_at = db.Column(db.DateTime, default=now_tw)
    admin_pushed_at = db.Column(db.DateTime, nullable=True)  # set after push sent to admins
    booking = db.relationship('Booking')


class QRToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey('booking.id'), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, default=now_tw)
    expires_at = db.Column(db.DateTime, nullable=False)
    is_used = db.Column(db.Boolean, default=False)
    booking = db.relationship('Booking')


class PushSubscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    subscription_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=now_tw)
    user = db.relationship('User')
