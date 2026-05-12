import sys
import traceback
from flask import Flask

app = Flask(__name__)
_error_msg = None

try:
    from app import create_app
    app = create_app()
except Exception:
    _error_msg = traceback.format_exc()
    print(_error_msg, file=sys.stderr)

    @app.route('/', defaults={'path': ''})
    @app.route('/<path:path>')
    def error_page(path):
        return f'<pre>App failed to start:\n\n{_error_msg}</pre>', 500
