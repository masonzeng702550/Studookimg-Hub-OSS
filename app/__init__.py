import os
from flask import Flask, redirect, url_for, render_template
from flask_login import LoginManager, current_user
from dotenv import load_dotenv

load_dotenv()

login_manager = LoginManager()


def create_app():
    app = Flask(
        __name__,
        template_folder=os.path.join(os.path.dirname(__file__), 'templates'),
        static_folder=os.path.join(os.path.dirname(__file__), 'static'),
    )

    # --------------- Configuration ---------------
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key')
    app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
        'DATABASE_URL', 'sqlite:///bookings.db'
    )
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['GOOGLE_CLIENT_ID'] = os.environ.get('GOOGLE_CLIENT_ID', '')
    app.config['GOOGLE_CLIENT_SECRET'] = os.environ.get('GOOGLE_CLIENT_SECRET', '')

    # Authlib reads these keys for OAuth registration
    app.config['GOOGLE_AUTHORIZE_URL'] = 'https://accounts.google.com/o/oauth2/v2/auth'
    app.config['GOOGLE_ACCESS_TOKEN_URL'] = 'https://oauth2.googleapis.com/token'
    app.config['VAPID_PRIVATE_KEY'] = os.environ.get('VAPID_PRIVATE_KEY', '')
    app.config['VAPID_PUBLIC_KEY'] = os.environ.get('VAPID_PUBLIC_KEY', '')
    app.config['VAPID_CONTACT'] = os.environ.get(
        'VAPID_CONTACT', 'mailto:admin@example.com'
    )
    app.config['CRON_SECRET'] = os.environ.get('CRON_SECRET', '')

    # --------------- Extensions ---------------
    from app.models import db, User

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'

    @login_manager.user_loader
    def load_user(user_id):
        return User.query.get(int(user_id))

    # --------------- OAuth ---------------
    from app.auth import auth_bp, init_oauth
    init_oauth(app)

    # --------------- Blueprints ---------------
    app.register_blueprint(auth_bp)

    from app.routes.student import student_bp
    app.register_blueprint(student_bp)

    from app.routes.admin import admin_bp
    app.register_blueprint(admin_bp)

    from app.routes.push import push_bp
    app.register_blueprint(push_bp)

    from app.routes.calendar import calendar_bp
    app.register_blueprint(calendar_bp)

    from app.routes.checkin import checkin_bp
    app.register_blueprint(checkin_bp)

    # --------------- Root route ---------------
    @app.route('/')
    @app.route('/index')
    def index():
        if not current_user.is_authenticated:
            return redirect(url_for('auth.login'))
        from app.models import Room, TimeSlot
        rooms = Room.query.order_by(Room.display_order).all()
        time_slots = TimeSlot.query.order_by(TimeSlot.slot_number).all()
        if current_user.role == 'admin':
            return render_template('admin_unified.html', rooms=rooms, time_slots=time_slots)
        if current_user.role == 'teacher':
            return render_template('admin.html', rooms=rooms, time_slots=time_slots)
        return render_template('student.html', rooms=rooms, time_slots=time_slots)

    # --------------- Database init & seed ---------------
    with app.app_context():
        db.create_all()
        _ensure_schema(db)
        from app.seed import seed_data
        seed_data()

    return app


def _ensure_schema(db):
    """Lightweight additive migrations for columns db.create_all() can't add.

    Covers every column added after the initial v1.0 schema. Safe to re-run:
    postgres uses IF NOT EXISTS; sqlite wraps each in try/except.
    """
    from sqlalchemy import text
    dialect = db.engine.dialect.name

    # (table, column, pg_type, sqlite_type)
    columns = [
        # v2.0 check-in system
        ('booking', 'check_in_at', 'TIMESTAMP', 'DATETIME'),
        ('booking', 'check_out_at', 'TIMESTAMP', 'DATETIME'),
        ('booking', 'checkout_photo', 'TEXT', 'TEXT'),
        ('booking', 'is_quiet', 'BOOLEAN DEFAULT FALSE', 'BOOLEAN DEFAULT 0'),
        ('booking', 'gcal_event_id', 'VARCHAR(200)', 'VARCHAR(200)'),
        ('booking', 'cancelled_at', 'TIMESTAMP', 'DATETIME'),
        ('booking', 'cancelled_by', 'INTEGER', 'INTEGER'),
        # v1.x extras that may be missing on very old DBs
        ('"user"', 'google_token', 'TEXT', 'TEXT'),
        ('"user"', 'calendar_token', 'VARCHAR(36)', 'VARCHAR(36)'),
        ('"user"', 'last_login', 'TIMESTAMP', 'DATETIME'),
        # v2.3 admin push tracking
        ('checkin_notification', 'admin_pushed_at', 'TIMESTAMP', 'DATETIME'),
    ]

    for table, column, pg_type, sqlite_type in columns:
        # sqlite doesn't quote "user" the same way
        sqlite_table = table.replace('"', '')
        if dialect == 'postgresql':
            sql = f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {pg_type}'
        else:
            sql = f'ALTER TABLE {sqlite_table} ADD COLUMN {column} {sqlite_type}'
        try:
            db.session.execute(text(sql))
            db.session.commit()
        except Exception:
            db.session.rollback()
