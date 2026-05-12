from flask import Blueprint, render_template, jsonify, request, abort, redirect, url_for
from flask_login import login_required, current_user
from app.models import db, Room, TimeSlot, Booking, SlotAvailability, AuditLog, User, now_tw, CheckinDevice, CheckinNotification, QRToken
from app.gcal import create_calendar_event, delete_calendar_event
from werkzeug.security import generate_password_hash
from datetime import date, datetime, timedelta
from functools import wraps
import calendar

admin_bp = Blueprint('admin', __name__)


def teacher_required(f):
    """Allows admin and teacher roles."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if current_user.role not in ('teacher', 'admin'):
            abort(403)
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    """Allows admin role only."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if current_user.role != 'admin':
            abort(403)
        return f(*args, **kwargs)
    return decorated


# --------------- Page routes ---------------

@admin_bp.route('/admin')
@admin_bp.route('/admin/')
@admin_required
def dashboard():
    return redirect('/')


@admin_bp.route('/admin/logs')
@admin_required
def logs_page():
    return redirect('/')


# --------------- API routes ---------------

@admin_bp.route('/api/admin/bookings', methods=['GET'])
@teacher_required
def get_bookings():
    room_id = request.args.get('room_id', type=int)
    year = request.args.get('year', type=int)
    month = request.args.get('month', type=int)

    if not all([room_id, year, month]):
        return jsonify({'error': '缺少必要參數'}), 400

    _, days_in_month = calendar.monthrange(year, month)
    slots = TimeSlot.query.order_by(TimeSlot.slot_number).all()

    dates_data = []
    for day in range(1, days_in_month + 1):
        d = date(year, month, day)
        weekday = d.weekday()  # 0=Mon, 6=Sun
        is_weekend = weekday >= 5

        day_info = {
            'date': d.isoformat(),
            'weekday': weekday,
            'is_weekend': is_weekend,
            'slots': []
        }

        if not is_weekend:
            availabilities = {
                sa.slot_id: sa.is_open
                for sa in SlotAvailability.query.filter_by(room_id=room_id, date=d).all()
            }
            bookings = {
                b.slot_id: b
                for b in Booking.query.filter_by(room_id=room_id, date=d, status='active').all()
            }

            for slot in slots:
                is_open = availabilities.get(slot.id, True)
                booking = bookings.get(slot.id)
                slot_info = {
                    'slot_id': slot.id,
                    'label': slot.label,
                    'start_time': slot.start_time,
                    'end_time': slot.end_time,
                    'is_open': is_open,
                    'booking': None
                }
                if booking:
                    booker = User.query.get(booking.user_id)
                    slot_info['booking'] = {
                        'id': booking.id,
                        'user_name': booker.name if booker else '未知',
                        'user_email': booker.email if booker else '',
                        'is_quiet': booking.is_quiet or False,
                        'created_at': booking.created_at.isoformat() if booking.created_at else None
                    }
                day_info['slots'].append(slot_info)

        dates_data.append(day_info)

    return jsonify({'dates': dates_data})


@admin_bp.route('/api/admin/bookings/<int:booking_id>', methods=['DELETE'])
@teacher_required
def cancel_booking(booking_id):
    booking = Booking.query.get(booking_id)
    if not booking:
        return jsonify({'error': '找不到該借用紀錄'}), 404
    if booking.status == 'cancelled':
        return jsonify({'error': '該借用已被取消'}), 400

    booking.status = 'cancelled'
    booking.cancelled_at = now_tw()
    booking.cancelled_by = current_user.id

    log = AuditLog(
        action='cancel',
        actor_id=current_user.id,
        room_id=booking.room_id,
        date=booking.date,
        slot_id=booking.slot_id,
        target_user_id=booking.user_id,
        note='老師強制取消'
    )
    db.session.add(log)
    db.session.commit()

    return jsonify({'success': True, 'message': '已取消借用'})


@admin_bp.route('/api/admin/slots/toggle', methods=['PUT'])
@teacher_required
def toggle_slot():
    data = request.get_json()
    if not data:
        return jsonify({'error': '缺少請求資料'}), 400

    room_id = data.get('room_id')
    slot_date_str = data.get('date')
    slot_id = data.get('slot_id')
    is_open = data.get('is_open')

    if None in (room_id, slot_date_str, slot_id, is_open):
        return jsonify({'error': '缺少必要參數'}), 400

    slot_date = date.fromisoformat(slot_date_str)

    sa = SlotAvailability.query.filter_by(
        room_id=room_id, date=slot_date, slot_id=slot_id
    ).first()

    if sa:
        sa.is_open = is_open
        sa.updated_by = current_user.id
        sa.updated_at = now_tw()
    else:
        sa = SlotAvailability(
            room_id=room_id,
            date=slot_date,
            slot_id=slot_id,
            is_open=is_open,
            updated_by=current_user.id,
            updated_at=now_tw()
        )
        db.session.add(sa)

    action = 'open_slot' if is_open else 'close_slot'
    log = AuditLog(
        action=action,
        actor_id=current_user.id,
        room_id=room_id,
        date=slot_date,
        slot_id=slot_id,
        note='開啟時段' if is_open else '關閉時段'
    )
    db.session.add(log)
    db.session.commit()

    return jsonify({'success': True, 'is_open': is_open})


@admin_bp.route('/api/admin/slots/batch', methods=['PUT'])
@teacher_required
def batch_toggle_slots():
    data = request.get_json()
    if not data:
        return jsonify({'error': '缺少請求資料'}), 400

    room_ids = data.get('room_ids', [])
    start_date_str = data.get('start_date')
    end_date_str = data.get('end_date')
    slot_ids = data.get('slot_ids', [])
    is_open = data.get('is_open')

    if not room_ids or not start_date_str or not end_date_str or not slot_ids or is_open is None:
        return jsonify({'error': '缺少必要參數'}), 400

    start_d = date.fromisoformat(start_date_str)
    end_d = date.fromisoformat(end_date_str)

    if end_d < start_d:
        return jsonify({'error': '結束日期不可早於開始日期'}), 400

    count = 0
    current_d = start_d
    while current_d <= end_d:
        if current_d.weekday() < 5:  # weekdays only
            for rid in room_ids:
                for sid in slot_ids:
                    sa = SlotAvailability.query.filter_by(
                        room_id=rid, date=current_d, slot_id=sid
                    ).first()
                    if sa:
                        sa.is_open = is_open
                        sa.updated_by = current_user.id
                        sa.updated_at = now_tw()
                    else:
                        sa = SlotAvailability(
                            room_id=rid, date=current_d, slot_id=sid,
                            is_open=is_open,
                            updated_by=current_user.id,
                            updated_at=now_tw()
                        )
                        db.session.add(sa)

                    action = 'open_slot' if is_open else 'close_slot'
                    log = AuditLog(
                        action=action,
                        actor_id=current_user.id,
                        room_id=rid,
                        date=current_d,
                        slot_id=sid,
                        note=f'批次{"開啟" if is_open else "關閉"}時段'
                    )
                    db.session.add(log)
                    count += 1
        current_d += timedelta(days=1)

    db.session.commit()
    return jsonify({'success': True, 'count': count})


@admin_bp.route('/api/admin/bookings', methods=['POST'])
@teacher_required
def create_booking():
    data = request.get_json()
    if not data:
        return jsonify({'error': '缺少請求資料'}), 400

    room_id = data.get('room_id')
    slot_date_str = data.get('date')
    slot_id = data.get('slot_id')
    is_quiet = data.get('is_quiet', False)
    sync_calendar = data.get('sync_calendar', False)

    if not all([room_id, slot_date_str, slot_id]):
        return jsonify({'error': '缺少必要參數'}), 400

    slot_date = date.fromisoformat(slot_date_str)

    if slot_date.weekday() >= 5:
        return jsonify({'error': '週末無法借用'}), 400

    # Check slot availability
    sa = SlotAvailability.query.filter_by(
        room_id=room_id, date=slot_date, slot_id=slot_id
    ).first()
    if sa and not sa.is_open:
        return jsonify({'error': '此時段未開放'}), 400

    # Check existing booking
    existing = Booking.query.filter_by(
        room_id=room_id, date=slot_date, slot_id=slot_id, status='active'
    ).first()
    if existing:
        return jsonify({'error': '此時段已被借用'}), 400

    booking = Booking(
        room_id=room_id,
        date=slot_date,
        slot_id=slot_id,
        user_id=current_user.id,
        status='active',
        is_quiet=bool(is_quiet),
        created_at=now_tw()
    )
    db.session.add(booking)

    log = AuditLog(
        action='book',
        actor_id=current_user.id,
        room_id=room_id,
        date=slot_date,
        slot_id=slot_id,
        note='老師借用'
    )
    db.session.add(log)
    db.session.commit()

    if sync_calendar:
        try:
            create_calendar_event(booking)
        except Exception:
            pass

    return jsonify({'success': True, 'booking_id': booking.id})


@admin_bp.route('/api/admin/logs', methods=['GET'])
@admin_required
def get_logs():
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    room_id = request.args.get('room_id', type=int)
    action = request.args.get('action')
    actor_search = request.args.get('actor_search', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)

    query = AuditLog.query

    if start_date_str:
        start_d = date.fromisoformat(start_date_str)
        query = query.filter(AuditLog.created_at >= datetime.combine(start_d, datetime.min.time()))
    if end_date_str:
        end_d = date.fromisoformat(end_date_str)
        query = query.filter(AuditLog.created_at <= datetime.combine(end_d, datetime.max.time()))
    if room_id:
        query = query.filter(AuditLog.room_id == room_id)
    if action:
        query = query.filter(AuditLog.action == action)
    if actor_search:
        actor_ids = [
            u.id for u in User.query.filter(
                db.or_(
                    User.name.contains(actor_search),
                    User.email.contains(actor_search)
                )
            ).all()
        ]
        if actor_ids:
            query = query.filter(AuditLog.actor_id.in_(actor_ids))
        else:
            query = query.filter(db.false())

    query = query.order_by(AuditLog.created_at.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    logs = []
    for log in pagination.items:
        actor = User.query.get(log.actor_id)
        room = Room.query.get(log.room_id) if log.room_id else None
        slot = TimeSlot.query.get(log.slot_id) if log.slot_id else None
        target = User.query.get(log.target_user_id) if log.target_user_id else None

        logs.append({
            'id': log.id,
            'action': log.action,
            'actor_name': actor.name if actor else '未知',
            'actor_email': actor.email if actor else '',
            'room_name': room.name if room else '',
            'date': log.date.isoformat() if log.date else '',
            'slot_label': slot.label if slot else '',
            'slot_time': f'{slot.start_time}-{slot.end_time}' if slot else '',
            'target_user_name': target.name if target else '',
            'note': log.note or '',
            'created_at': log.created_at.isoformat() if log.created_at else ''
        })

    return jsonify({
        'logs': logs,
        'total': pagination.total,
        'page': pagination.page,
        'pages': pagination.pages,
        'per_page': per_page
    })


# --------------- Accounts Management (admin only) ---------------

@admin_bp.route('/admin/accounts')
@admin_required
def accounts_page():
    return redirect('/')


@admin_bp.route('/api/admin/accounts', methods=['GET'])
@admin_required
def get_accounts():
    search = request.args.get('search', '').strip()
    role_filter = request.args.get('role', '')
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)

    query = User.query
    if search:
        query = query.filter(db.or_(
            User.name.contains(search),
            User.email.contains(search)
        ))
    if role_filter:
        query = query.filter(User.role == role_filter)

    query = query.order_by(User.role, User.name)
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    users = [{
        'id': u.id,
        'email': u.email,
        'name': u.name,
        'role': u.role,
        'last_login': u.last_login.isoformat() if u.last_login else '',
    } for u in pagination.items]

    return jsonify({
        'users': users,
        'total': pagination.total,
        'page': pagination.page,
        'pages': pagination.pages,
    })


@admin_bp.route('/api/admin/accounts/<int:user_id>/role', methods=['PUT'])
@admin_required
def update_role(user_id):
    data = request.get_json()
    if not data or 'role' not in data:
        return jsonify({'error': '缺少 role 參數'}), 400

    new_role = data['role']
    if new_role not in ('admin', 'teacher', 'student'):
        return jsonify({'error': '無效的角色'}), 400

    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': '找不到該使用者'}), 404

    if user.id == current_user.id:
        return jsonify({'error': '無法更改自己的角色'}), 400

    old_role = user.role
    user.role = new_role
    db.session.commit()

    return jsonify({'success': True, 'old_role': old_role, 'new_role': new_role})


# --------------- Admin Dashboard API routes ---------------

@admin_bp.route('/api/admin/bookings-detail', methods=['GET'])
@admin_required
def get_bookings_detail():
    room_id = request.args.get('room_id', type=int)
    year = request.args.get('year', type=int)
    month = request.args.get('month', type=int)

    if not all([room_id, year, month]):
        return jsonify({'error': '缺少必要參數'}), 400

    _, days_in_month = calendar.monthrange(year, month)
    slots = TimeSlot.query.order_by(TimeSlot.slot_number).all()

    dates_data = []
    for day in range(1, days_in_month + 1):
        d = date(year, month, day)
        weekday = d.weekday()
        is_weekend = weekday >= 5

        day_info = {
            'date': d.isoformat(),
            'weekday': weekday,
            'is_weekend': is_weekend,
            'slots': []
        }

        if not is_weekend:
            availabilities = {
                sa.slot_id: sa.is_open
                for sa in SlotAvailability.query.filter_by(room_id=room_id, date=d).all()
            }
            bookings = {
                b.slot_id: b
                for b in Booking.query.filter_by(room_id=room_id, date=d, status='active').all()
            }

            for slot in slots:
                is_open = availabilities.get(slot.id, True)
                booking = bookings.get(slot.id)
                slot_info = {
                    'slot_id': slot.id,
                    'label': slot.label,
                    'start_time': slot.start_time,
                    'end_time': slot.end_time,
                    'is_open': is_open,
                    'booking': None
                }
                if booking:
                    booker = User.query.get(booking.user_id)
                    slot_info['booking'] = {
                        'id': booking.id,
                        'user_name': booker.name if booker else '未知',
                        'user_email': booker.email if booker else '',
                        'user_role': booker.role if booker else '',
                        'is_quiet': booking.is_quiet or False,
                        'check_in_at': booking.check_in_at.isoformat() if booking.check_in_at else None,
                        'check_out_at': booking.check_out_at.isoformat() if booking.check_out_at else None,
                        'has_photo': bool(booking.checkout_photo),
                        'created_at': booking.created_at.isoformat() if booking.created_at else None
                    }
                day_info['slots'].append(slot_info)

        dates_data.append(day_info)

    return jsonify({'dates': dates_data})


@admin_bp.route('/api/admin/checkin-notifications', methods=['GET'])
@admin_required
def get_checkin_notifications():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)

    query = CheckinNotification.query.order_by(CheckinNotification.created_at.desc())
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    notifications = []
    for n in pagination.items:
        booking = Booking.query.get(n.booking_id)
        user = User.query.get(booking.user_id) if booking else None
        room = Room.query.get(booking.room_id) if booking else None
        slot = TimeSlot.query.get(booking.slot_id) if booking else None

        notifications.append({
            'id': n.id,
            'type': n.type,
            'created_at': n.created_at.isoformat() if n.created_at else '',
            'user_name': user.name if user else '未知',
            'user_email': user.email if user else '',
            'room_name': room.name if room else '',
            'slot_label': slot.label if slot else '',
            'date': booking.date.isoformat() if booking else ''
        })

    return jsonify({
        'notifications': notifications,
        'total': pagination.total,
        'page': pagination.page,
        'pages': pagination.pages,
        'per_page': per_page
    })


@admin_bp.route('/api/admin/checkin-device', methods=['POST'])
@admin_required
def create_checkin_device():
    data = request.get_json()
    if not data or 'username' not in data or 'password' not in data:
        return jsonify({'error': '缺少 username 或 password'}), 400

    username = data['username'].strip()
    password = data['password'].strip()
    if not username or not password:
        return jsonify({'error': 'username 和 password 不可為空'}), 400

    device = CheckinDevice.query.first()
    if device:
        if username != device.username:
            conflict = CheckinDevice.query.filter_by(username=username).first()
            if conflict and conflict.id != device.id:
                return jsonify({'error': '該帳號已被其他裝置使用'}), 409
            device.username = username
        device.password_hash = generate_password_hash(password)
        device.is_active = True
    else:
        device = CheckinDevice(
            username=username,
            password_hash=generate_password_hash(password),
            is_active=True,
            created_at=now_tw()
        )
        db.session.add(device)

    db.session.commit()
    return jsonify({'success': True, 'message': '裝置帳號已儲存'})


@admin_bp.route('/api/admin/checkin-device', methods=['GET'])
@admin_required
def get_checkin_device():
    device = CheckinDevice.query.first()
    if not device:
        return jsonify({'device': None})

    return jsonify({
        'device': {
            'username': device.username,
            'is_active': device.is_active,
            'has_session': bool(device.session_token),
            'created_at': device.created_at.isoformat() if device.created_at else ''
        }
    })


@admin_bp.route('/api/admin/checkin-device/session', methods=['DELETE'])
@admin_required
def force_logout_device():
    devices = CheckinDevice.query.all()
    if not devices:
        return jsonify({'error': '找不到裝置'}), 404

    count = 0
    for device in devices:
        if device.session_token:
            device.session_token = None
            count += 1
    db.session.commit()
    return jsonify({'success': True, 'message': f'已強制登出 {count} 個裝置'})


@admin_bp.route('/api/admin/checkin-device/password', methods=['PUT'])
@admin_required
def reset_device_password():
    data = request.get_json()
    if not data or 'password' not in data:
        return jsonify({'error': '缺少 password'}), 400

    password = data['password'].strip()
    if not password:
        return jsonify({'error': 'password 不可為空'}), 400

    device = CheckinDevice.query.first()
    if not device:
        return jsonify({'error': '找不到裝置'}), 404

    device.password_hash = generate_password_hash(password)
    db.session.commit()
    return jsonify({'success': True, 'message': '密碼已重設'})


@admin_bp.route('/api/admin/checkout-photo/<int:booking_id>', methods=['GET'])
@admin_required
def get_checkout_photo(booking_id):
    booking = Booking.query.get(booking_id)
    if not booking:
        return jsonify({'error': '找不到該借用紀錄'}), 404
    if not booking.checkout_photo:
        return jsonify({'error': '無報離照片'}), 404

    return jsonify({'photo': booking.checkout_photo})
