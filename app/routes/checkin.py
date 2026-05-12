import io
import base64
import secrets
from datetime import timedelta
from functools import wraps

import qrcode
from flask import Blueprint, render_template, jsonify, request
from flask_login import current_user, login_required
from werkzeug.security import check_password_hash

from app.models import (
    db, Booking, TimeSlot, CheckinDevice, CheckinNotification,
    QRToken, AuditLog, now_tw,
)

checkin_bp = Blueprint('checkin', __name__)


# --------------- Time helpers ---------------

def parse_time_to_minutes(t_str):
    """Convert 'HH:MM' to minutes since midnight."""
    h, m = t_str.split(':')
    return int(h) * 60 + int(m)


def current_minutes():
    """Current time in minutes since midnight (UTC+8)."""
    now = now_tw()
    return now.hour * 60 + now.minute


# --------------- Auth helpers ---------------

def device_auth_required(f):
    """Decorator: require valid device session token in Authorization header."""
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.headers.get('Authorization', '').strip()
        if not token:
            return jsonify({'error': '缺少授權標頭'}), 401
        device = CheckinDevice.query.filter_by(session_token=token, is_active=True).first()
        if not device:
            return jsonify({'error': '無效的裝置授權'}), 401
        return f(*args, device=device, **kwargs)
    return decorated


def api_login_required(f):
    """Decorator that returns 401 JSON instead of redirecting for API routes."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated:
            return jsonify({'error': '請先登入'}), 401
        return f(*args, **kwargs)
    return decorated


# --------------- Business-logic helpers ---------------

def get_consecutive_bookings(booking):
    """Return sorted list of consecutive active bookings by the same user/room/date.

    Consecutive means slot N's end_time == slot N+1's start_time.
    The input booking is always included in the result.
    """
    all_bookings = Booking.query.filter_by(
        user_id=booking.user_id,
        room_id=booking.room_id,
        date=booking.date,
        status='active',
    ).all()

    # Build a lookup: start_time -> booking (with slot info eager-loaded)
    by_start = {}
    by_end = {}
    for b in all_bookings:
        slot = b.slot if b.slot else TimeSlot.query.get(b.slot_id)
        by_start[slot.start_time] = b
        by_end[slot.end_time] = b

    # Collect the chain that includes `booking`
    chain = [booking]
    seen_ids = {booking.id}

    # Walk forward from this booking's slot end_time
    current = booking.slot if booking.slot else TimeSlot.query.get(booking.slot_id)
    end = current.end_time
    while end in by_start:
        b = by_start[end]
        if b.id in seen_ids:
            break
        chain.append(b)
        seen_ids.add(b.id)
        s = b.slot if b.slot else TimeSlot.query.get(b.slot_id)
        end = s.end_time

    # Walk backward from this booking's slot start_time
    current = booking.slot if booking.slot else TimeSlot.query.get(booking.slot_id)
    start = current.start_time
    while start in by_end:
        b = by_end[start]
        if b.id in seen_ids:
            break
        chain.append(b)
        seen_ids.add(b.id)
        s = b.slot if b.slot else TimeSlot.query.get(b.slot_id)
        start = s.start_time

    # Sort by slot start_time
    chain.sort(key=lambda b: parse_time_to_minutes(
        (b.slot if b.slot else TimeSlot.query.get(b.slot_id)).start_time
    ))
    return chain


def check_and_release_expired(date_obj=None):
    """Lazy evaluation: auto-cancel no-show bookings and flag missing checkouts.

    Called before returning booking data so the UI always sees fresh state.
    """
    from datetime import date as date_type
    today = date_obj or now_tw().date()

    now = now_tw()
    now_mins = now.hour * 60 + now.minute

    # --- No check-in: cancel bookings past the 10-min window ---
    bookings = Booking.query.filter_by(date=today, status='active').filter(
        Booking.check_in_at.is_(None)
    ).all()

    for b in bookings:
        slot = b.slot if b.slot else TimeSlot.query.get(b.slot_id)
        start_mins = parse_time_to_minutes(slot.start_time)

        # Check if this booking is part of a consecutive chain that IS checked in
        chain = get_consecutive_bookings(b)
        chain_checked_in = any(cb.check_in_at is not None for cb in chain)
        if chain_checked_in:
            continue

        if now_mins > start_mins + 10:
            b.status = 'cancelled'
            b.cancelled_at = now
            # Check if notification already exists
            existing_notif = CheckinNotification.query.filter_by(
                booking_id=b.id, type='no_checkin'
            ).first()
            if not existing_notif:
                notif = CheckinNotification(
                    booking_id=b.id,
                    type='no_checkin',
                    created_at=now,
                )
                db.session.add(notif)

    # --- No check-out: flag bookings past end_time + 5 min ---
    checked_in_bookings = Booking.query.filter_by(date=today, status='active').filter(
        Booking.check_in_at.isnot(None),
        Booking.check_out_at.is_(None),
    ).all()

    for b in checked_in_bookings:
        # For consecutive chains, use the LAST slot's end_time
        chain = get_consecutive_bookings(b)
        last_slot = chain[-1].slot if chain[-1].slot else TimeSlot.query.get(chain[-1].slot_id)
        end_mins = parse_time_to_minutes(last_slot.end_time)

        if now_mins > end_mins + 5:
            existing_notif = CheckinNotification.query.filter_by(
                booking_id=b.id, type='no_checkout'
            ).first()
            if not existing_notif:
                notif = CheckinNotification(
                    booking_id=b.id,
                    type='no_checkout',
                    created_at=now,
                )
                db.session.add(notif)

    db.session.commit()


def cleanup_old_photos():
    """Delete checkout_photo from bookings older than 7 days."""
    cutoff = now_tw() - timedelta(days=7)
    old_bookings = Booking.query.filter(
        Booking.checkout_photo.isnot(None),
        Booking.check_out_at < cutoff,
    ).all()
    for b in old_bookings:
        b.checkout_photo = None
    if old_bookings:
        db.session.commit()


# --------------- Routes ---------------

@checkin_bp.route('/checkin')
def checkin_page():
    """Render the check-in kiosk page (public, no auth)."""
    return render_template('checkin.html')


@checkin_bp.route('/api/checkin/device/login', methods=['POST'])
def device_login():
    """Authenticate a kiosk device and return a session token."""
    data = request.get_json()
    if not data:
        return jsonify({'error': '請提供 JSON 資料'}), 400

    username = data.get('username', '').strip()
    password = data.get('password', '')

    if not username or not password:
        return jsonify({'error': '請提供帳號和密碼'}), 400

    device = CheckinDevice.query.filter_by(username=username, is_active=True).first()
    if not device or not check_password_hash(device.password_hash, password):
        return jsonify({'error': '帳號或密碼錯誤'}), 401

    # Generate a new session token
    token = secrets.token_hex(64)
    device.session_token = token
    db.session.commit()

    return jsonify({'session_token': token, 'username': device.username})


@checkin_bp.route('/api/checkin/device/verify', methods=['POST'])
def device_verify():
    """Verify a device session token from the Authorization header."""
    token = request.headers.get('Authorization', '').strip()
    if not token:
        return jsonify({'valid': False}), 200

    device = CheckinDevice.query.filter_by(session_token=token, is_active=True).first()
    if not device:
        return jsonify({'valid': False}), 200

    return jsonify({'valid': True, 'username': device.username})


@checkin_bp.route('/api/checkin/qr-generate', methods=['POST'])
@api_login_required
def qr_generate():
    """Generate a QR code for check-in. Requires Flask-Login auth."""
    data = request.get_json()
    if not data:
        return jsonify({'error': '請提供 JSON 資料'}), 400

    booking_id = data.get('booking_id')
    if not booking_id:
        return jsonify({'error': '缺少 booking_id'}), 400

    booking = Booking.query.get(booking_id)
    if not booking:
        return jsonify({'error': '找不到該借用紀錄'}), 404

    if booking.user_id != current_user.id:
        return jsonify({'error': '您只能為自己的借用產生 QR Code'}), 403

    if booking.status != 'active':
        return jsonify({'error': '該借用已取消'}), 400

    if booking.check_in_at is not None:
        return jsonify({'error': '已報到'}), 400

    # Check consecutive chain: if any is already checked in, error
    chain = get_consecutive_bookings(booking)
    if any(b.check_in_at is not None for b in chain):
        return jsonify({'error': '已報到'}), 400

    # Time window check: first slot's start_time - 10 min to start_time + 10 min
    first_slot = chain[0].slot if chain[0].slot else TimeSlot.query.get(chain[0].slot_id)
    slot_start_mins = parse_time_to_minutes(first_slot.start_time)
    now_mins = current_minutes()

    if now_mins < slot_start_mins - 10 or now_mins > slot_start_mins + 10:
        return jsonify({'error': '不在報到時間範圍內（開始前10分鐘至開始後10分鐘）'}), 400

    # Generate a cryptographically random, URL-safe one-time token
    token_hash = secrets.token_urlsafe(32)

    # Delete old QR tokens for this booking
    QRToken.query.filter_by(booking_id=booking.id).delete()

    now = now_tw()
    qr_token = QRToken(
        booking_id=booking.id,
        token_hash=token_hash,
        created_at=now,
        expires_at=now + timedelta(seconds=60),
        is_used=False,
    )
    db.session.add(qr_token)
    db.session.commit()

    # Generate QR code image
    qr = qrcode.QRCode(version=1, box_size=10, border=4)
    qr.add_data(token_hash)
    qr.make(fit=True)
    img = qr.make_image(fill_color='black', back_color='white')

    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    qr_b64 = base64.b64encode(buf.getvalue()).decode()

    return jsonify({
        'qr_image': f'data:image/png;base64,{qr_b64}',
        'expires_in': 60,
        'hash': token_hash,
    })


@checkin_bp.route('/api/checkin/qr-verify', methods=['POST'])
@device_auth_required
def qr_verify(device=None):
    """Verify a scanned QR code and perform check-in. Requires device auth."""
    data = request.get_json()
    if not data:
        return jsonify({'error': '請提供 JSON 資料'}), 400

    qr_data = data.get('qr_data', '').strip()
    if not qr_data:
        return jsonify({'error': '缺少 QR 資料'}), 400

    now = now_tw()

    qr_token = QRToken.query.filter(
        QRToken.token_hash == qr_data,
        QRToken.is_used == False,
        QRToken.expires_at > now,
    ).first()

    if not qr_token:
        return jsonify({'error': 'QR Code 無效或已過期'}), 400

    booking = Booking.query.get(qr_token.booking_id)
    if not booking or booking.status != 'active':
        return jsonify({'error': '找不到有效的借用紀錄'}), 400

    # Mark token as used
    qr_token.is_used = True

    # Check in this booking AND all consecutive bookings
    chain = get_consecutive_bookings(booking)
    for b in chain:
        b.check_in_at = now

    db.session.commit()

    slot = booking.slot if booking.slot else TimeSlot.query.get(booking.slot_id)

    return jsonify({
        'success': True,
        'user_name': booking.user.name,
        'room_name': booking.room.name,
        'slot_label': slot.label,
        'slot_time': f'{slot.start_time} - {slot.end_time}',
        'consecutive_count': len(chain),
    })


@checkin_bp.route('/api/checkin/checkout', methods=['POST'])
@api_login_required
def checkout():
    """Perform check-out. Requires Flask-Login auth."""
    data = request.get_json()
    if not data:
        return jsonify({'error': '請提供 JSON 資料'}), 400

    booking_id = data.get('booking_id')
    photo = data.get('photo', '')

    if not booking_id:
        return jsonify({'error': '缺少 booking_id'}), 400

    booking = Booking.query.get(booking_id)
    if not booking:
        return jsonify({'error': '找不到該借用紀錄'}), 404

    if booking.user_id != current_user.id:
        return jsonify({'error': '您只能為自己的借用報離'}), 403

    if booking.check_in_at is None:
        return jsonify({'error': '尚未報到'}), 400

    if booking.check_out_at is not None:
        return jsonify({'error': '已報離'}), 400

    # Get consecutive chain
    chain = get_consecutive_bookings(booking)
    last_slot = chain[-1].slot if chain[-1].slot else TimeSlot.query.get(chain[-1].slot_id)
    last_end_mins = parse_time_to_minutes(last_slot.end_time)
    now_mins = current_minutes()

    if now_mins > last_end_mins + 5:
        return jsonify({'error': '報離時間已超過（結束後5分鐘內）'}), 400

    now = now_tw()
    released_count = 0

    # Determine current slot to figure out early checkout
    # Find which slot we're currently in (or before)
    current_slot_idx = None
    for i, b in enumerate(chain):
        s = b.slot if b.slot else TimeSlot.query.get(b.slot_id)
        end_mins = parse_time_to_minutes(s.end_time)
        if now_mins <= end_mins:
            current_slot_idx = i
            break

    # Set check-out on the primary booking
    booking.check_out_at = now
    if photo:
        booking.checkout_photo = photo

    # Also set check_out_at on all chain bookings that were checked in
    for b in chain:
        if b.id != booking.id and b.check_in_at is not None and b.check_out_at is None:
            b.check_out_at = now

    # Early checkout: cancel subsequent consecutive bookings that haven't started yet
    if current_slot_idx is not None:
        for b in chain[current_slot_idx + 1:]:
            s = b.slot if b.slot else TimeSlot.query.get(b.slot_id)
            start_mins = parse_time_to_minutes(s.start_time)
            if now_mins < start_mins:
                # This slot hasn't started yet, cancel it
                b.status = 'cancelled'
                b.cancelled_at = now
                b.cancelled_by = current_user.id
                released_count += 1
                audit = AuditLog(
                    action='cancel',
                    actor_id=current_user.id,
                    room_id=b.room_id,
                    date=b.date,
                    slot_id=b.slot_id,
                    target_user_id=b.user_id,
                    note=f'提前報離自動取消 {b.room.name} {s.label}',
                    created_at=now,
                )
                db.session.add(audit)

    db.session.commit()

    return jsonify({'success': True, 'released_count': released_count})


@checkin_bp.route('/api/checkin/status')
@api_login_required
def checkin_status():
    """Return check-in/out status for a booking. Requires Flask-Login auth."""
    booking_id = request.args.get('booking_id', type=int)
    if not booking_id:
        return jsonify({'error': '缺少 booking_id'}), 400

    booking = Booking.query.get(booking_id)
    if not booking:
        return jsonify({'error': '找不到該借用紀錄'}), 404

    if booking.user_id != current_user.id:
        return jsonify({'error': '權限不足'}), 403

    slot = booking.slot if booking.slot else TimeSlot.query.get(booking.slot_id)
    chain = get_consecutive_bookings(booking)
    first_slot = chain[0].slot if chain[0].slot else TimeSlot.query.get(chain[0].slot_id)
    last_slot = chain[-1].slot if chain[-1].slot else TimeSlot.query.get(chain[-1].slot_id)

    slot_start_mins = parse_time_to_minutes(first_slot.start_time)
    slot_end_mins = parse_time_to_minutes(last_slot.end_time)
    now_mins = current_minutes()

    checkin_window_start = slot_start_mins - 10
    checkin_window_end = slot_start_mins + 10
    checkout_deadline = slot_end_mins + 5

    can_checkin = (
        booking.status == 'active'
        and booking.check_in_at is None
        and not any(b.check_in_at is not None for b in chain)
        and checkin_window_start <= now_mins <= checkin_window_end
    )

    can_checkout = (
        booking.status == 'active'
        and booking.check_in_at is not None
        and booking.check_out_at is None
        and now_mins <= checkout_deadline
    )

    return jsonify({
        'booking_id': booking.id,
        'status': booking.status,
        'check_in_at': booking.check_in_at.isoformat() if booking.check_in_at else None,
        'check_out_at': booking.check_out_at.isoformat() if booking.check_out_at else None,
        'can_checkin': can_checkin,
        'can_checkout': can_checkout,
        'checkin_window': {
            'start': f'{checkin_window_start // 60:02d}:{checkin_window_start % 60:02d}',
            'end': f'{checkin_window_end // 60:02d}:{checkin_window_end % 60:02d}',
        },
        'checkout_deadline': f'{checkout_deadline // 60:02d}:{checkout_deadline % 60:02d}',
        'consecutive_count': len(chain),
        'slot_label': slot.label,
        'slot_time': f'{first_slot.start_time} - {last_slot.end_time}',
    })
