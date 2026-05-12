"""Google Calendar API helper for creating/deleting events."""
import json
import requests
from datetime import datetime
from flask import current_app
from app.models import db, User, Booking, Room, TimeSlot


GCAL_EVENTS_URL = 'https://www.googleapis.com/calendar/v3/calendars/primary/events'
TOKEN_URL = 'https://oauth2.googleapis.com/token'


def _refresh_access_token(user):
    """Refresh the Google access token using the stored refresh token."""
    if not user.google_token:
        return None

    token_data = json.loads(user.google_token)
    refresh_token = token_data.get('refresh_token')
    if not refresh_token:
        return None

    resp = requests.post(TOKEN_URL, data={
        'client_id': current_app.config['GOOGLE_CLIENT_ID'],
        'client_secret': current_app.config['GOOGLE_CLIENT_SECRET'],
        'refresh_token': refresh_token,
        'grant_type': 'refresh_token',
    })

    if resp.status_code != 200:
        return None

    new_token = resp.json()
    token_data['access_token'] = new_token['access_token']
    token_data['expires_at'] = datetime.utcnow().timestamp() + new_token.get('expires_in', 3600)
    user.google_token = json.dumps(token_data)
    db.session.commit()
    return new_token['access_token']


def _get_access_token(user):
    """Get a valid access token, refreshing if needed."""
    if not user.google_token:
        return None

    token_data = json.loads(user.google_token)
    expires_at = token_data.get('expires_at', 0)

    # Refresh if expired or about to expire (within 60 seconds)
    if datetime.utcnow().timestamp() >= expires_at - 60:
        return _refresh_access_token(user)

    return token_data.get('access_token')


def create_calendar_event(booking):
    """Create a Google Calendar event for a booking. Returns event_id or None."""
    user = User.query.get(booking.user_id)
    if not user:
        return None

    access_token = _get_access_token(user)
    if not access_token:
        return None

    room = Room.query.get(booking.room_id)
    slot = TimeSlot.query.get(booking.slot_id)
    if not room or not slot:
        return None

    quiet_mark = ' 🤫' if booking.is_quiet else ''
    summary = f'自習室 {room.name}{quiet_mark} - {slot.label}'
    description = f'教室：{room.name}\n時段：{slot.label} ({slot.start_time}-{slot.end_time})'
    if booking.is_quiet:
        description += '\n模式：勿擾'

    # Build datetime strings
    date_str = booking.date.isoformat()
    start_dt = f'{date_str}T{slot.start_time}:00'
    end_dt = f'{date_str}T{slot.end_time}:00'

    event_body = {
        'summary': summary,
        'description': description,
        'location': f'自習室 {room.name}',
        'start': {
            'dateTime': start_dt,
            'timeZone': 'Asia/Taipei',
        },
        'end': {
            'dateTime': end_dt,
            'timeZone': 'Asia/Taipei',
        },
        'reminders': {
            'useDefault': False,
            'overrides': [
                {'method': 'popup', 'minutes': 5},
            ],
        },
    }

    try:
        resp = requests.post(
            GCAL_EVENTS_URL,
            headers={
                'Authorization': f'Bearer {access_token}',
                'Content-Type': 'application/json',
            },
            json=event_body,
        )
        if resp.status_code in (200, 201):
            event_id = resp.json().get('id')
            booking.gcal_event_id = event_id
            db.session.commit()
            return event_id
    except Exception:
        pass

    return None


def delete_calendar_event(booking):
    """Delete the Google Calendar event for a booking."""
    if not booking.gcal_event_id:
        return

    user = User.query.get(booking.user_id)
    if not user:
        return

    access_token = _get_access_token(user)
    if not access_token:
        return

    try:
        requests.delete(
            f'{GCAL_EVENTS_URL}/{booking.gcal_event_id}',
            headers={'Authorization': f'Bearer {access_token}'},
        )
    except Exception:
        pass
