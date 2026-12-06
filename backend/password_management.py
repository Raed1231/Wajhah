"""Password management (FR-39, FR-40), beside the accounts in accounts.py, which it reuses unchanged.

FR-39: a registered user sets a new password after a six-digit, single-use code sent to the registered e-mail. The
code follows NFR-6 (10 minutes, at most 5 attempts) and has its own fields, so it never touches a pending
verification code. A reset ends every session of the account.
FR-40: a signed-in user changes the password with the current one; the other sessions are ended, this one is kept.

Whether an e-mail is registered is never revealed: a reset request always answers the same way."""
import asyncio
import hashlib
import hmac
import os
import secrets
import smtplib
import time
from email.message import EmailMessage
from typing import Literal

from fastapi import APIRouter, Header

import accounts
from accounts import FieldsError, current_user, database, invalid_details, normalize_email, password_error
from contracts import StrictModel
from observability import logger
from service_errors import ServiceError

router = APIRouter()

CODE_SECONDS = accounts.CODE_SECONDS          # NFR-6: 10 minutes
MAX_CODE_ATTEMPTS = accounts.MAX_CODE_ATTEMPTS  # NFR-6: 5 attempts
RESEND_SECONDS = accounts.RESEND_SECONDS
RESET_FIELDS = {'reset_code_hash': '', 'reset_expires_at': '', 'reset_sent_at': '', 'reset_attempts': ''}


class ResetRequest(StrictModel):
    email: str
    language: Literal['ar', 'en'] = 'ar'


class ResetConfirm(StrictModel):
    email: str
    code: str
    new_password: str


class ChangePassword(StrictModel):
    current_password: str
    new_password: str


def reset_code_hash(email, code):
    # A different input from the verification code's hash, so one can never stand for the other.
    return hashlib.sha256(f'password-reset:{email}:{code}'.encode()).hexdigest()


def send_reset_code(email, code, language):
    host = os.getenv('SMTP_HOST')
    if not host:
        logger.warning('dev_password_reset_code code=%s', code)
        return
    message = EmailMessage()
    message['From'] = os.getenv('SMTP_FROM') or os.getenv('SMTP_USER')
    message['To'] = email
    if language == 'en':
        message['Subject'] = 'Wajhah password reset code'
        message.set_content(f'Your Wajhah password reset code is {code}. It expires in 10 minutes and works once.\n'
                            'If you did not ask to reset your password, ignore this message.')
    else:
        message['Subject'] = 'رمز إعادة تعيين كلمة المرور في وجهة'
        message.set_content(f'رمز إعادة تعيين كلمة المرور في وجهة هو {code}. صالح لمدة 10 دقائق ولمرة واحدة.\n'
                            'إذا لم تطلب إعادة تعيين كلمة المرور فتجاهل هذه الرسالة.')
    with smtplib.SMTP(host, int(os.getenv('SMTP_PORT', '587')), timeout=15) as smtp:
        smtp.starttls()
        if os.getenv('SMTP_USER'):
            smtp.login(os.getenv('SMTP_USER'), os.getenv('SMTP_PASSWORD', ''))
        smtp.send_message(message)


@router.post('/auth/password-reset/request')
async def request_reset(request: ResetRequest):
    db = await database()
    user = await db.users.find_one({'email': normalize_email(request.email)})
    now = int(time.time())
    # Same answer whether or not the e-mail is registered, and during the one-minute wait (no new code is sent).
    if user and now - user.get('reset_sent_at', 0) >= RESEND_SECONDS:
        code = f'{secrets.randbelow(10 ** 6):06d}'
        await db.users.update_one({'_id': user['_id']}, {'$set': {
            'reset_code_hash': reset_code_hash(user['email'], code), 'reset_expires_at': now + CODE_SECONDS,
            'reset_sent_at': now, 'reset_attempts': 0,
        }})
        try:
            await asyncio.to_thread(send_reset_code, user['email'], code, request.language)
        except (OSError, smtplib.SMTPException):
            logger.warning('password_reset_email_failed')
    return {'code_sent': True}


@router.post('/auth/password-reset/confirm')
async def confirm_reset(request: ResetConfirm):
    if password_error(request.new_password):
        raise invalid_details({'new_password': 'WEAK_PASSWORD'})
    db = await database()
    email = normalize_email(request.email)
    user = await db.users.find_one({'email': email})
    if not user or not user.get('reset_code_hash'):
        raise ServiceError('INVALID_CODE', 400, 'رمز التحقق غير صحيح.')
    if user.get('reset_attempts', 0) >= MAX_CODE_ATTEMPTS:
        raise ServiceError('TOO_MANY_ATTEMPTS', 429, 'تجاوزت عدد المحاولات. اطلب رمزًا جديدًا.')
    if user['reset_expires_at'] <= int(time.time()):
        raise ServiceError('CODE_EXPIRED', 400, 'انتهت صلاحية الرمز. اطلب رمزًا جديدًا.')
    if not hmac.compare_digest(user['reset_code_hash'], reset_code_hash(email, request.code.strip())):
        await db.users.update_one({'_id': user['_id']}, {'$inc': {'reset_attempts': 1}})
        raise ServiceError('INVALID_CODE', 400, 'رمز التحقق غير صحيح.')
    changes = {'password_hash': await asyncio.to_thread(accounts.hash_password, request.new_password)}
    removed = dict(RESET_FIELDS)
    if not user.get('verified'):
        # The code reached the registered e-mail, which is what verification proves (FR-4).
        changes['verified'] = True
        removed.update({'code_hash': '', 'code_expires_at': '', 'code_sent_at': '', 'code_attempts': ''})
    # Single use: the code is removed in the same update that sets the new password.
    result = await db.users.update_one({'_id': user['_id'], 'reset_code_hash': user['reset_code_hash']},
                                       {'$set': changes, '$unset': removed})
    if not result.modified_count:
        raise ServiceError('INVALID_CODE', 400, 'رمز التحقق غير صحيح.')
    await db.sessions.delete_many({'user_id': user['_id']})
    return {'reset': True}


@router.post('/auth/change-password')
async def change_password(request: ChangePassword, authorization: str | None = Header(default=None)):
    db, user, session = await current_user(authorization)
    if not await asyncio.to_thread(accounts.password_matches, request.current_password, user['password_hash']):
        raise FieldsError('INVALID_CREDENTIALS', 401, 'كلمة المرور الحالية غير صحيحة.', {'current_password': 'WRONG_PASSWORD'})
    if password_error(request.new_password):
        raise invalid_details({'new_password': 'WEAK_PASSWORD'})
    if request.new_password == request.current_password:
        raise invalid_details({'new_password': 'SAME_PASSWORD'})
    await db.users.update_one({'_id': user['_id']}, {
        '$set': {'password_hash': await asyncio.to_thread(accounts.hash_password, request.new_password)},
        '$unset': RESET_FIELDS})
    # Anyone signed in elsewhere with the old password is signed out; this session stays.
    await db.sessions.delete_many({'user_id': user['_id'], '_id': {'$ne': session['_id']}})
    return {'changed': True}
