from flask import Blueprint, jsonify, request, current_app
from flask_login import login_required, current_user
from app.models import (
    db, PushSubscription, Booking, Room, TimeSlot, User, CheckinNotification,
)
from datetime import datetime, date, timedelta
import json

push_bp = Blueprint('push', __name__)


@push_bp.route('/api/push/vapid-key', methods=['GET'])
@login_required
def vapid_key():
    """Return the VAPID public key for push subscription."""
    key = current_app.config.get('VAPID_PUBLIC_KEY', '')
    return jsonify({'vapid_key': key})


@push_bp.route('/api/push/subscribe', methods=['POST'])
@login_required
def subscribe():
    """Save a push subscription for the current user."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Missing subscription data'}), 400

    subscription_json = json.dumps(data)

    # Check if this exact subscription already exists for this user
    existing = PushSubscription.query.filter_by(
        user_id=current_user.id,
        subscription_json=subscription_json
    ).first()

    if existing:
        return jsonify({'message': 'Already subscribed'}), 200

    sub = PushSubscription(
        user_id=current_user.id,
        subscription_json=subscription_json
    )
    db.session.add(sub)
    db.session.commit()

    return jsonify({'message': 'Subscribed successfully'}), 201


@push_bp.route('/api/push/unsubscribe', methods=['DELETE'])
@login_required
def unsubscribe():
    """Remove all push subscriptions for the current user."""
    PushSubscription.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()
    return jsonify({'message': 'Unsubscribed successfully'}), 200


@push_bp.route('/api/cron/notify', methods=['GET'])
def cron_notify():
    """
    Cron endpoint called every minute (e.g. by Vercel Cron).
    Sends push notifications for bookings starting or ending in 5 minutes.
    """
    try:
        from pywebpush import webpush, WebPushException
        import pytz
    except ImportError:
        return jsonify({'error': 'pywebpush or pytz not installed'}), 500

    # Verify cron secret if configured
    cron_secret = current_app.config.get('CRON_SECRET')
    if cron_secret:
        auth_header = request.headers.get('Authorization', '')
        if auth_header != f'Bearer {cron_secret}':
            return jsonify({'error': 'Unauthorized'}), 401

    taipei_tz = pytz.timezone('Asia/Taipei')
    now = datetime.now(taipei_tz)
    current_date = now.date()
    current_time_str = now.strftime('%H:%M')

    # Calculate time 5 minutes from now
    future_time = now + timedelta(minutes=5)
    future_time_str = future_time.strftime('%H:%M')

    # Find slots that start or end at the 5-minute-from-now mark
    matching_slots_start = TimeSlot.query.filter_by(start_time=future_time_str).all()
    matching_slots_end = TimeSlot.query.filter_by(end_time=future_time_str).all()

    notifications_sent = 0
    admin_notifications_sent = 0
    errors = 0

    vapid_private_key = current_app.config.get('VAPID_PRIVATE_KEY', '')
    vapid_claims = {
        'sub': current_app.config.get('VAPID_CONTACT', 'mailto:admin@example.com')
    }

    # Generate any new no_checkin / no_checkout notifications first,
    # so we can push them to admins in the same cron tick.
    try:
        from app.routes.checkin import check_and_release_expired
        check_and_release_expired()
    except Exception:
        pass

    # Notify for bookings starting in 5 minutes
    for slot in matching_slots_start:
        bookings = Booking.query.filter_by(
            date=current_date,
            slot_id=slot.id,
            status='active'
        ).all()

        for booking in bookings:
            room = Room.query.get(booking.room_id)
            room_name = room.name if room else '未知'
            message = {
                'title': '自習室提醒',
                'body': f'您在 {room_name} 的借用將於 5 分鐘後開始（{slot.label} {slot.start_time}）',
                'url': '/'
            }
            sent, err = _send_push_to_user(
                booking.user_id, message, vapid_private_key, vapid_claims
            )
            notifications_sent += sent
            errors += err

    # Notify for bookings ending in 5 minutes
    for slot in matching_slots_end:
        bookings = Booking.query.filter_by(
            date=current_date,
            slot_id=slot.id,
            status='active'
        ).all()

        for booking in bookings:
            room = Room.query.get(booking.room_id)
            room_name = room.name if room else '未知'
            message = {
                'title': '自習室提醒',
                'body': f'您在 {room_name} 的借用將於 5 分鐘後結束（{slot.label} {slot.end_time}）',
                'url': '/'
            }
            sent, err = _send_push_to_user(
                booking.user_id, message, vapid_private_key, vapid_claims
            )
            notifications_sent += sent
            errors += err

    # --- Push unsent CheckinNotification records to all admins ---
    unsent_notifs = CheckinNotification.query.filter(
        CheckinNotification.admin_pushed_at.is_(None)
    ).all()

    if unsent_notifs:
        admins = User.query.filter_by(role='admin').all()
        for notif in unsent_notifs:
            booking = Booking.query.get(notif.booking_id)
            if not booking:
                notif.admin_pushed_at = datetime.now(taipei_tz).replace(tzinfo=None)
                continue
            room = Room.query.get(booking.room_id)
            slot = TimeSlot.query.get(booking.slot_id)
            user = User.query.get(booking.user_id)
            room_name = room.name if room else '未知'
            slot_label = slot.label if slot else '未知時段'
            user_name = user.name if user else '未知使用者'

            if notif.type == 'no_checkin':
                title = '自習室通知：未報到'
                body = (
                    f'{user_name} 未於 {booking.date.isoformat()} '
                    f'{slot_label} 報到（{room_name}），借用已自動釋出。'
                )
            elif notif.type == 'no_checkout':
                title = '自習室通知：未報離'
                body = (
                    f'{user_name} 未於 {booking.date.isoformat()} '
                    f'{slot_label} 報離（{room_name}），請留意。'
                )
            else:
                title = '自習室通知'
                body = f'{user_name}：{notif.type}'

            message = {'title': title, 'body': body, 'url': '/'}
            for admin in admins:
                sent, err = _send_push_to_user(
                    admin.id, message, vapid_private_key, vapid_claims
                )
                admin_notifications_sent += sent
                errors += err

            notif.admin_pushed_at = datetime.now(taipei_tz).replace(tzinfo=None)

        db.session.commit()

    return jsonify({
        'status': 'ok',
        'checked_at': now.isoformat(),
        'notifications_sent': notifications_sent,
        'admin_notifications_sent': admin_notifications_sent,
        'errors': errors
    })


def _send_push_to_user(user_id, message, vapid_private_key, vapid_claims):
    """Send push notification to all subscriptions for a given user."""
    from pywebpush import webpush, WebPushException

    subscriptions = PushSubscription.query.filter_by(user_id=user_id).all()
    sent = 0
    errors = 0

    for sub in subscriptions:
        try:
            subscription_info = json.loads(sub.subscription_json)
            webpush(
                subscription_info=subscription_info,
                data=json.dumps(message),
                vapid_private_key=vapid_private_key,
                vapid_claims=vapid_claims
            )
            sent += 1
        except WebPushException as e:
            errors += 1
            # If subscription is expired/invalid (410 Gone), remove it
            if hasattr(e, 'response') and e.response is not None:
                if e.response.status_code == 410:
                    db.session.delete(sub)
                    db.session.commit()
        except Exception:
            errors += 1

    return sent, errors
