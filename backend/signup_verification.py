"""Bounded email verification: no account exists until a code is consumed."""
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from urllib.request import Request

from . import settings
from .authentication import (
    Accounts, GoogleSignup, GOOGLE_PASSWORD_SENTINEL, TooManyAttempts, password_hash, public_user, token_hash,
)
from .google_auth import durable

LIFETIME = 300
MAX_ATTEMPTS = 3
GOOGLE_SIGNUP_COOKIE = 'data_genie_google_signup'
GOOGLE_SIGNUP_PATH = '/api/auth/google/signup-verification'
_DELIVERY_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix='genie-account-email')
_DELIVERY_SLOTS = threading.BoundedSemaphore(16)


def required():
    return bool(settings.public_url() or settings.value('GENIE_VERIFY_EMAIL') == 'true')


def send_code(email, code):
    send_email(email, 'Your Data Genie verification code',
               f'Your Data Genie code is {code}. It expires in 5 minutes. You have 3 attempts. If you did not request this, ignore this email.')


def send_email(email, subject, message):
    key = settings.value('BREVO_API_KEY').strip()
    sender = settings.value('BREVO_SENDER_EMAIL', 'no-reply@data-genie.space').strip()
    if not key or key.startswith('@Microsoft.KeyVault('):
        raise ValueError('Account email is temporarily unavailable. Please try again later.')
    payload = {'sender': {'name': 'Blueray Inc.', 'email': sender},
               'to': [{'email': email}], 'subject': subject, 'textContent': message}
    request = Request('https://api.brevo.com/v3/smtp/email', data=json.dumps(payload).encode(),
                      headers={'api-key': key, 'Content-Type': 'application/json'}, method='POST')
    try:
        # Do not follow redirects with the service credential.
        from urllib.request import build_opener, HTTPRedirectHandler
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        with build_opener(NoRedirect).open(request, timeout=15) as response:
            if response.status != 201:
                raise ValueError('Unexpected email provider response.')
    except Exception:
        raise ValueError('Account email is temporarily unavailable. Please try again later.') from None


def _deliver_email(email, subject, message):
    try:
        send_email(email, subject, message)
    except Exception:
        logging.getLogger(__name__).warning('Account email delivery failed.')
    finally:
        _DELIVERY_SLOTS.release()


def queue_account_email(email, subject, message):
    """Bound email work and keep provider latency out of the request."""
    if not _DELIVERY_SLOTS.acquire(blocking=False):
        return False
    try:
        _DELIVERY_POOL.submit(_deliver_email, email, subject, message)
    except RuntimeError:
        _DELIVERY_SLOTS.release()
        return False
    return True


def digest(challenge, code):
    return hmac.new(challenge.encode(), str(code).encode(), hashlib.sha256).hexdigest()


def challenge_hash(challenge, google):
    # Google challenges use a separate namespace from password challenges.
    return token_hash('google-signup:' + challenge if google else challenge)


class SignupVerification:
    def __init__(self, repository):
        self.repository = repository
        self.accounts = Accounts(repository)

    def start(self, payload, client, origin=None):
        self.accounts._reserve_attempt(client, 'register')
        names = [str(payload.get(key) or '').strip() for key in ('first_name', 'last_name')]
        from .email_policy import registration_email
        email = registration_email(payload.get('email'))
        if any(not name or len(name) > 100 for name in names):
            raise ValueError('Provide your first and last name, up to 100 characters each.')
        self.accounts._reserve_attempt('signup-email:' + token_hash(email), 'register')
        encoded = password_hash(payload.get('password'))
        return self._issue(names, email, encoded, existing_account_origin=origin)

    def start_google(self, signup):
        return self._issue((signup.first_name, signup.last_name), signup.email, GOOGLE_PASSWORD_SENTINEL,
                           google_identity=(signup.issuer, signup.subject), detached=True)

    @staticmethod
    def _find(connection, key, google):
        return connection.execute('''SELECT v.*, g.issuer, g.subject
            FROM signup_verifications v LEFT JOIN google_signup_verifications g USING(challenge_hash)
            WHERE v.challenge_hash=? AND (g.challenge_hash IS NOT NULL)=?''', (key, google)).fetchone()

    def _discard(self, key):
        with self.repository._connection(write=True) as connection:
            connection.execute('DELETE FROM signup_verifications WHERE challenge_hash=?', (key,))

    def google_details(self, challenge):
        if not challenge:
            return None
        with self.repository._connection() as connection:
            row = self._find(connection, challenge_hash(challenge, True), True)
        if row and row['expires_at'] > time.time():
            return {'verification_required': True, 'expires_at': row['expires_at'], 'email': row['email']}
        return None

    def _queue_sign_in_help(self, email, origin):
        from .agent_tokens import AgentTokens
        budget = AgentTokens(self.repository)
        try:
            budget.reserve('signup-sign-in-help:' + email, 1, 15 * 60)
            budget.reserve('signup-sign-in-help-delivery', 200, 86400)
        except TooManyAttempts:
            return
        queue_account_email(
            email,
            'Sign in to your existing Data Genie account',
            'A Data Genie account already exists for this email address.\n\n'
            f'Log in: {origin}/signin\n'
            f'Reset your password: {origin}/forgot-password\n\n'
            'If you did not try to sign up, you can ignore this email.',
        )

    def _issue(self, names, email, encoded, *, google_identity=None, detached=False, existing_account_origin=None):
        now = int(time.time())
        # The Google callback owns short cloud transactions. Mail delivery
        # stays outside its lock, including delivery failures.
        transaction = durable if detached else nullcontext
        with transaction():
            if detached:
                self.accounts._reserve_attempt('signup-email:' + token_hash(email), 'register')
            with self.repository._connection(write=True) as connection:
                connection.execute('DELETE FROM signup_verifications WHERE expires_at<=?', (now,))
                previous = connection.execute('SELECT expires_at FROM signup_verifications WHERE email=?', (email,)).fetchone()
                if previous and previous['expires_at'] - LIFETIME + 60 > now:
                    raise TooManyAttempts(previous['expires_at'] - LIFETIME + 60 - now)
                challenge = secrets.token_urlsafe(32)
                key = challenge_hash(challenge, google_identity is not None)
                registered = self.accounts._account(connection, 'email', email)
                code = None if registered else f'{secrets.randbelow(1000000):06d}'
                # Keep the same response and cooldown for registered addresses.
                # An empty hash can never match a submitted code.
                code_hash = digest(challenge, code) if code is not None else ''
                connection.execute('DELETE FROM signup_verifications WHERE email=?', (email,))
                connection.execute('INSERT INTO signup_verifications VALUES(?,?,?,?,?,?,?,0)',
                    (key, code_hash, *names, email, encoded, now + LIFETIME))
                if google_identity is not None:
                    connection.execute('INSERT INTO google_signup_verifications VALUES(?,?,?)', (key, *google_identity))
            response = {'verification_required': True, 'challenge': challenge, 'expires_at': now + LIFETIME, 'email': email}
            if code is None:
                if existing_account_origin:
                    self._queue_sign_in_help(email, existing_account_origin)
                return response
            try:
                from .agent_tokens import AgentTokens
                AgentTokens(self.repository).reserve('signup-email-delivery', 200, 86400)
            except Exception:
                self._discard(key)
                raise
        try:
            send_code(email, code)
        except Exception:
            with transaction():
                self._discard(key)
            raise
        return response

    def resend(self, payload, client, *, google_challenge=None):
        self.accounts._reserve_attempt(client, 'register')
        google = google_challenge is not None
        challenge = google_challenge if google else str(payload.get('challenge') or '')[:128]
        with self.repository._connection() as connection:
            row = self._find(connection, challenge_hash(challenge, google), google)
        if not row or row['expires_at'] <= time.time():
            raise ValueError('This signup expired. Start again to request a new code.')
        self.accounts._reserve_attempt('signup-email:' + token_hash(row['email']), 'register')
        return self._issue((row['first_name'], row['last_name']), row['email'], row['password_hash'],
                           google_identity=(row['issuer'], row['subject']) if google else None)

    def verify(self, payload, client, *, google_challenge=None):
        self.accounts._reserve_attempt(client, 'login')
        google = google_challenge is not None
        challenge = google_challenge if google else str(payload.get('challenge') or '')[:128]
        key = challenge_hash(challenge, google)
        code = str(payload.get('code') or '')[:20]
        user, existing, error = None, None, 'This code is invalid or expired. Request a new code.'
        with self.repository._connection(write=True) as connection:
            connection.execute('DELETE FROM signup_verifications WHERE expires_at<=?', (int(time.time()),))
            row = self._find(connection, key, google)
            if row and row['attempts'] < MAX_ATTEMPTS:
                if re.fullmatch(r'\d{6}', code) and hmac.compare_digest(row['code_hash'], digest(challenge, code)):
                    if google and self.accounts._google_identity(connection, row['issuer'], row['subject']):
                        existing = 'This Google account is already registered. Use Continue with Google on the log-in page.'
                    elif self.accounts._account(connection, 'email', row['email']):
                        existing = 'This email is already verified. Log in to your account, or reset your password to continue.'
                    elif google:
                        user = self.accounts._create_google_account(connection, GoogleSignup(
                            row['issuer'], row['subject'], row['first_name'], row['last_name'], row['email']))
                    else:
                        account_id = self.accounts._create_account(
                            connection, row['first_name'], row['last_name'], row['email'], row['password_hash'])
                        user = public_user(self.accounts._account(connection, 'account_id', account_id))
                    connection.execute('DELETE FROM signup_verifications WHERE challenge_hash=?', (key,))
                else:
                    connection.execute('UPDATE signup_verifications SET attempts=attempts+1 WHERE challenge_hash=?', (key,))
                    remaining = MAX_ATTEMPTS - row['attempts'] - 1
                    error = f'Incorrect code. {remaining} attempts remaining.' if remaining else 'Three incorrect attempts. Request a new code.'
        if existing:
            return {'sign_in_required': True, 'message': existing}
        if not user:
            raise ValueError(error)
        return user
