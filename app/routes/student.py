from flask import Blueprint, render_template, jsonify, request
from flask_login import login_required, current_user
from app.models import db, Room, TimeSlot, Booking, SlotAvailability, AuditLog, now_tw
from app.routes.checkin import check_and_release_expired
from app.gcal import create_calendar_event, delete_calendar_event
from datetime import date, timedelta, datetime
from functools import wraps

student_bp = Blueprint('student', __name__)


def api_login_required(f):
    """Decorator that returns 401 JSON instead of redirecting for API routes."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify({'error': '請先登入'}), 401
        return f(*args, **kwargs)
    return decorated


def role_check():
    """Return an error response if the user is not a student or teacher."""
    if current_user.role not in ('student', 'teacher'):
        return jsonify({'error': '權限不足'}), 403
    return None


@student_bp.route('/student')
@student_bp.route('/student/dashboard')
@login_required
def index():
    """Redirect to main index."""
    return redirect(url_for('index'))


@student_bp.route('/api/rooms')
@api_login_required
def api_rooms():
    """Return JSON list of all rooms."""
    err = role_check()
    if err:
        return err
    rooms = Room.query.order_by(Room.display_order).all()
    return jsonify([
        {'id': r.id, 'name': r.name, 'display_order': r.display_order}
        for r in rooms
    ])


@student_bp.route('/api/bookings')
@api_login_required
def api_bookings():
    """Return bookings and slot availability for a room and date range."""
    err = role_check()
    if err:
        return err

    # Lazy evaluation: auto-cancel expired bookings before returning data
    check_and_release_expired()

    room_id = request.args.get('room_id', type=int)
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')

    if not room_id or not start_date_str or not end_date_str:
        return jsonify({'error': '缺少必要參數 (room_id, start_date, end_date)'}), 400

    try:
        start_dt = date.fromisoformat(start_date_str)
        end_dt = date.fromisoformat(end_date_str)
    except ValueError:
        return jsonify({'error': '日期格式錯誤，請使用 YYYY-MM-DD'}), 400

    time_slots = TimeSlot.query.order_by(TimeSlot.slot_number).all()

    # Fetch all slot availability records for this room and date range
    availabilities = SlotAvailability.query.filter(
        SlotAvailability.room_id == room_id,
        SlotAvailability.date >= start_dt,
        SlotAvailability.date <= end_dt,
    ).all()
    avail_map = {(a.date, a.slot_id): a.is_open for a in availabilities}

    # Fetch all active bookings for this room and date range
    bookings = Booking.query.filter(
        Booking.room_id == room_id,
        Booking.date >= start_dt,
        Booking.date <= end_dt,
        Booking.status == 'active',
    ).all()
    booking_map = {}
    for b in bookings:
        booking_map[(b.date, b.slot_id)] = b

    dates_result = {}
    current = start_dt
    while current <= end_dt:
        # Skip weekends
        if current.weekday() < 5:
            slots_list = []
            for ts in time_slots:
                is_open = avail_map.get((current, ts.id), True)
                booking = booking_map.get((current, ts.id))
                booking_data = None
                if booking:
                    is_mine = booking.user_id == current_user.id
                    booking_data = {
                        'id': booking.id,
                        'user_name': booking.user.name,
                        'user_id': booking.user_id,
                        'is_mine': is_mine,
                        'is_quiet': booking.is_quiet or False,
                    }
                    if is_mine:
                        booking_data['check_in_at'] = booking.check_in_at.isoformat() if booking.check_in_at else None
                        booking_data['check_out_at'] = booking.check_out_at.isoformat() if booking.check_out_at else None
                slots_list.append({
                    'slot_id': ts.id,
                    'slot_number': ts.slot_number,
                    'label': ts.label,
                    'start_time': ts.start_time,
                    'end_time': ts.end_time,
                    'is_open': is_open,
                    'booking': booking_data,
                })
            dates_result[current.isoformat()] = {'slots': slots_list}
        current += timedelta(days=1)

    return jsonify({'dates': dates_result})


@student_bp.route('/api/bookings', methods=['POST'])
@api_login_required
def api_create_booking():
    """Create a new booking."""
    err = role_check()
    if err:
        return err

    data = request.get_json()
    if not data:
        return jsonify({'error': '請提供 JSON 資料'}), 400

    room_id = data.get('room_id')
    date_str = data.get('date')
    slot_id = data.get('slot_id')
    is_quiet = data.get('is_quiet', False)
    sync_calendar = data.get('sync_calendar', False)

    if not room_id or not date_str or not slot_id:
        return jsonify({'error': '缺少必要欄位 (room_id, date, slot_id)'}), 400

    try:
        booking_date = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({'error': '日期格式錯誤'}), 400

    # Validate weekday
    if booking_date.weekday() >= 5:
        return jsonify({'error': '僅能借用平日時段'}), 400

    # Check room exists
    room = Room.query.get(room_id)
    if not room:
        return jsonify({'error': '找不到該教室'}), 404

    # Check slot exists
    slot = TimeSlot.query.get(slot_id)
    if not slot:
        return jsonify({'error': '找不到該時段'}), 404

    # Check slot availability
    avail = SlotAvailability.query.filter_by(
        room_id=room_id, date=booking_date, slot_id=slot_id
    ).first()
    if avail and not avail.is_open:
        return jsonify({'error': '該時段已關閉，無法借用'}), 400

    # Check for existing active booking on this slot
    existing = Booking.query.filter_by(
        room_id=room_id, date=booking_date, slot_id=slot_id, status='active'
    ).first()
    if existing:
        return jsonify({'error': '該時段已被借用'}), 409

    # Create booking
    booking = Booking(
        room_id=room_id,
        date=booking_date,
        slot_id=slot_id,
        user_id=current_user.id,
        status='active',
        is_quiet=bool(is_quiet),
        created_at=now_tw(),
    )
    db.session.add(booking)

    # Create audit log
    audit = AuditLog(
        action='book',
        actor_id=current_user.id,
        room_id=room_id,
        date=booking_date,
        slot_id=slot_id,
        target_user_id=current_user.id,
        note=f'{current_user.name} 借用 {room.name} {slot.label}',
        created_at=now_tw(),
    )
    db.session.add(audit)
    db.session.commit()

    # Sync to Google Calendar if enabled
    if sync_calendar:
        try:
            create_calendar_event(booking)
        except Exception:
            pass

    return jsonify({'success': True, 'booking_id': booking.id}), 201


@student_bp.route('/api/bookings/<int:booking_id>', methods=['DELETE'])
@api_login_required
def api_cancel_booking(booking_id):
    """Cancel an existing booking owned by the current user."""
    err = role_check()
    if err:
        return err

    booking = Booking.query.get(booking_id)
    if not booking:
        return jsonify({'error': '找不到該借用紀錄'}), 404

    if booking.user_id != current_user.id:
        return jsonify({'error': '您只能取消自己的借用'}), 403

    if booking.status != 'active':
        return jsonify({'error': '該借用已被取消'}), 400

    if booking.check_in_at is not None and booking.check_out_at is None:
        return jsonify({'error': '已報到的借用無法取消，請先報離'}), 400

    booking.status = 'cancelled'
    booking.cancelled_at = now_tw()
    booking.cancelled_by = current_user.id

    audit = AuditLog(
        action='cancel',
        actor_id=current_user.id,
        room_id=booking.room_id,
        date=booking.date,
        slot_id=booking.slot_id,
        target_user_id=booking.user_id,
        note=f'{current_user.name} 取消借用 {booking.room.name} {booking.slot.label}',
        created_at=now_tw(),
    )
    db.session.add(audit)

    # Delete from Google Calendar if enabled
    sync_calendar = request.args.get('sync_calendar', '0') == '1'
    if sync_calendar:
        try:
            delete_calendar_event(booking)
        except Exception:
            pass

    db.session.commit()

    return jsonify({'success': True})
