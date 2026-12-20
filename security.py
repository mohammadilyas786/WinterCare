"""Security helpers: CSRF protection, duplicate submission tokens, and CSV sanitization."""
import hmac
import secrets
from functools import wraps
from urllib.parse import urlparse
from flask import session, request, abort, flash, redirect, url_for


def get_csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


def validate_csrf():
    session_token = session.get('_csrf_token', '')
    submitted = (
        request.form.get('csrf_token')
        or request.headers.get('X-CSRF-Token')
        or ''
    )
    if not session_token or not submitted:
        return False
    return hmac.compare_digest(session_token, submitted)


def csrf_protect(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            if not validate_csrf():
                if request.is_json or request.headers.get('X-Requested-With') == 'fetch':
                    return {'error': 'Invalid or missing CSRF token. Refresh the page and retry.'}, 403
                abort(403, description='Invalid or expired form security token. Please refresh and try again.')
        return view(*args, **kwargs)
    return wrapped


def issue_submission_nonce(scope):
    nonces = dict(session.get('_submit_nonces', {}))
    token = secrets.token_hex(16)
    nonces[scope] = token
    session['_submit_nonces'] = nonces
    return token


def consume_submission_nonce(scope, submitted_token):
    if not submitted_token:
        return True  # Allow programmatic posts if CSRF passed
    nonces = dict(session.get('_submit_nonces', {}))
    expected = nonces.get(scope)
    if not expected:
        return False
    if hmac.compare_digest(expected, submitted_token):
        nonces.pop(scope, None)
        session['_submit_nonces'] = nonces
        return True
    return False


def csv_safe(value):
    text = str(value if value is not None else '')
    if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + text
    return text


def is_safe_next_url(target):
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith('/')


def mask_contact(contact):
    """Return a privacy-safe masked representation of email/phone for public/ops views."""
    text = str(contact or '').strip()
    if not text:
        return ''
    if '@' in text:
        local, _, domain = text.partition('@')
        if len(local) <= 2:
            return f"{local[0]}*@{domain}" if local else f"***@{domain}"
        return f"{local[:2]}***@{domain}"
    digits = [c for c in text if c.isdigit()]
    if len(digits) >= 4:
        return f"***-***-{''.join(digits[-4:])}"
    return '***'
