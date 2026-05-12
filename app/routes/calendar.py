from flask import Blueprint, Response, jsonify, request
from flask_login import login_required, current_user
from app.models import db, User, Booking, Room, TimeSlot
from datetime import datetime, date, timedelta

calendar_bp = Blueprint('calendar', __name__)

# Time slot hours mapping (for ICS DTSTART/DTEND)
SLOT_TIMES = {
    '08:25': (8, 25), '09:15': (9, 15), '10:15': (10, 15),
    '11:05': (11, 5), '11:55': (11, 55), '13:25': (13, 25),
    '14:15': (14, 15), '15:15': (15, 15), '16:05': (16, 5),
    '09:15': (9, 15), '10:05': (10, 5), '11:05': (11, 5),
    '11:55': (11, 55), '13:25': (13, 25), '14:15': (14, 15),
    '15:05': (15, 5), '16:05': (16, 5), '16:55': (16, 55),
}


def parse_time(t_str):
    """Parse 'HH:MM' to (hour, minute) tuple."""
    parts = t_str.split(':')
    return int(parts[0]), int(parts[1])


def format_ics_dt(d, t_str):
    """Format date + time string to ICS datetime (Asia/Taipei)."""
    h, m = parse_time(t_str)
    return d.strftime('%Y%m%d') + 'T' + f'{h:02d}{m:02d}00'


@calendar_bp.route('/api/calendar/token')
@login_required
def get_calendar_token():
    """Return the current user's calendar subscription token."""
    if not current_user.calendar_token:
        import uuid
        current_user.calendar_token = str(uuid.uuid4())
        db.session.commit()
    return jsonify({'token': current_user.calendar_token})


@calendar_bp.route('/cal/<token>.ics')
def calendar_feed(token):
    """Generate ICS calendar feed for a user's bookings."""
    user = User.query.filter_by(calendar_token=token).first()
    if not user:
        return Response('Not Found', status=404)

    # Get all active bookings for this user (from today onwards + past 7 days)
    min_date = date.today() - timedelta(days=7)
    bookings = Booking.query.filter(
        Booking.user_id == user.id,
        Booking.status == 'active',
        Booking.date >= min_date,
    ).order_by(Booking.date).all()

    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//自習室//自習室借用系統//ZH',
        'CALSCALE:GREGORIAN',
        'METHOD:PUBLISH',
        'X-WR-CALNAME:自習室 自習室預約',
        'X-WR-TIMEZONE:Asia/Taipei',
        # Timezone definition
        'BEGIN:VTIMEZONE',
        'TZID:Asia/Taipei',
        'BEGIN:STANDARD',
        'DTSTART:19700101T000000',
        'TZOFFSETFROM:+0800',
        'TZOFFSETTO:+0800',
        'TZNAME:CST',
        'END:STANDARD',
        'END:VTIMEZONE',
    ]

    for booking in bookings:
        room = Room.query.get(booking.room_id)
        slot = TimeSlot.query.get(booking.slot_id)
        if not room or not slot:
            continue

        room_name = room.name
        quiet_mark = ' 🤫' if booking.is_quiet else ''
        summary = f'自習室 {room_name}{quiet_mark} - {slot.label}'
        description = f'教室：{room_name}\\n時段：{slot.label} ({slot.start_time}-{slot.end_time})'
        if booking.is_quiet:
            description += '\\n模式：勿擾'

        uid = f'studookimg-booking-{booking.id}@example.com'
        dtstart = format_ics_dt(booking.date, slot.start_time)
        dtend = format_ics_dt(booking.date, slot.end_time)
        created = booking.created_at.strftime('%Y%m%dT%H%M%SZ') if booking.created_at else ''

        lines.extend([
            'BEGIN:VEVENT',
            f'UID:{uid}',
            f'DTSTART;TZID=Asia/Taipei:{dtstart}',
            f'DTEND;TZID=Asia/Taipei:{dtend}',
            f'SUMMARY:{summary}',
            f'DESCRIPTION:{description}',
            f'LOCATION:自習室 {room_name}',
            f'DTSTAMP:{created}',
            'STATUS:CONFIRMED',
            # Reminder 5 minutes before
            'BEGIN:VALARM',
            'TRIGGER:-PT5M',
            'ACTION:DISPLAY',
            f'DESCRIPTION:提醒：{slot.label} 即將開始',
            'END:VALARM',
            # Reminder 5 minutes before end
            'BEGIN:VALARM',
            f'TRIGGER;RELATED=END:-PT5M',
            'ACTION:DISPLAY',
            f'DESCRIPTION:提醒：{slot.label} 即將結束',
            'END:VALARM',
            'END:VEVENT',
        ])

    lines.append('END:VCALENDAR')

    ics_content = '\r\n'.join(lines)
    return Response(
        ics_content,
        mimetype='text/calendar',
        headers={'Content-Disposition': 'inline; filename="bookings.ics"'}
    )
