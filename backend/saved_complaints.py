"""Saved complaints and their tracking (FR-41 to FR-45), for signed-in users of accounts.py.

FR-41 A user saves a matched request on purpose, after seeing what will be stored: the complaint description, the
      formal draft if one was made, the matched authority and service (named from the knowledge base, never from the
      request), the save date and the status «not submitted». Attachments are never part of it.
FR-42 A user sees only their own records, newest first.
FR-43 A user marks a record submitted (date and the authority's reference number when they have it) and updates its
      status by hand from what the authority tells them.
FR-44 A tracking link is shown only when tracking_links.json holds a verified official one for the service or its
      authority, on that authority's own host.
FR-45 A user deletes their own record, with everything stored in it.

The description and the draft are encrypted at rest (AES-256-GCM, WAJHAH_RECORDS_KEY), so no stored record holds
readable complaint text (NFR-7); they are decrypted only for their owner."""
import base64
import binascii
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import secrets
import time
from typing import Literal
from urllib.parse import urlsplit

from bson import ObjectId
from bson.errors import InvalidId
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Header
from pydantic import Field

import kb_routing
from accounts import current_user, invalid_details
from complaint_drafts import MAX_DRAFT_TEXT
from contracts import MAX_HISTORY_TOTAL, StrictModel
from observability import logger
from service_errors import ServiceError

router = APIRouter()

STATUSES = ('not_submitted', 'submitted', 'under_review', 'resolved', 'closed')
# As long as anything the site can hand over: the user's turns of one conversation, and a draft (complaint_drafts.py).
MAX_DESCRIPTION = MAX_HISTORY_TOTAL + 8000
MAX_DRAFT = MAX_DRAFT_TEXT
MAX_REFERENCE = 100
MAX_RECORDS = 200
REFERENCE = re.compile(r'[\w\-/#.: ]+')
KEY_FILE = Path(__file__).with_name('data') / 'records.key'
TRACKING_FILE = Path(__file__).with_name('tracking_links.json')
_indexed = False


class SaveRequest(StrictModel):
    service_id: str = Field(max_length=100)
    description: str = Field(max_length=MAX_DESCRIPTION)
    draft: str | None = Field(default=None, max_length=MAX_DRAFT)


class UpdateRequest(StrictModel):
    status: Literal['not_submitted', 'submitted', 'under_review', 'resolved', 'closed']
    submitted_on: str | None = Field(default=None, max_length=10)
    reference: str | None = Field(default=None, max_length=MAX_REFERENCE)


# Encryption of what the user wrote ------------------------------------------------------------------------------------

def _unavailable(reason):
    logger.warning('saved_complaints_unavailable reason=%s', reason)
    return ServiceError('RECORDS_UNAVAILABLE', 503, 'حفظ الشكاوى غير متاح حاليًا.', True)


def _decode_key(value):
    try:
        key = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        key = b''
    if len(key) != 32:
        raise _unavailable('bad_key')
    return key


def _key():
    value = os.getenv('WAJHAH_RECORDS_KEY', '').strip()
    if value:
        return _decode_key(value)
    if os.getenv('VERCEL') or os.getenv('WAJHAH_ENV') == 'production':
        # Each server instance would make its own key and nothing saved could be read again: refuse instead.
        raise _unavailable('no_key')
    # Development only: a key kept beside the local data, made once (two first requests never make two keys).
    try:
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(KEY_FILE, 'x', encoding='utf-8') as file:
                file.write(base64.b64encode(AESGCM.generate_key(bit_length=256)).decode())
            os.chmod(KEY_FILE, 0o600)
        except FileExistsError:
            pass
        return _decode_key(KEY_FILE.read_text(encoding='utf-8').strip())
    except OSError:
        raise _unavailable('key_file') from None


def seal(text, user_id):
    if not text:
        return None
    nonce = secrets.token_bytes(12)
    # The owner's id is bound in, so a sealed text cannot be moved to another user's record and read there.
    sealed = AESGCM(_key()).encrypt(nonce, text.encode(), str(user_id).encode())
    return base64.b64encode(nonce + sealed).decode()


def unseal(value, user_id):
    if not value:
        return ''
    try:
        raw = base64.b64decode(value)
        return AESGCM(_key()).decrypt(raw[:12], raw[12:], str(user_id).encode()).decode()
    except (InvalidTag, binascii.Error, ValueError):
        # A changed or lost key: say so plainly instead of failing with a server error.
        raise _unavailable('cannot_decrypt') from None


# Tracking links (FR-44) ---------------------------------------------------------------------------------------------

def _official_hosts():
    hosts = {}
    for channel in kb_routing.CHANNELS.values():
        host = urlsplit(channel.get('url') or '').hostname
        if host:
            hosts.setdefault(channel['authority_id'], set()).add(host)
    return hosts


def load_tracking(path=TRACKING_FILE):
    """{'service:<id>' or 'authority:<id>': link}, only verified links on the authority's own official host."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    hosts, found = _official_hosts(), {}
    for item in data.get('links', []):
        service = kb_routing.SERVICES.get(item.get('service_id') or '')
        authority_id = service['authority_id'] if service else item.get('authority_id')
        parts = urlsplit(item.get('url') or '')
        if (item.get('verification_state') != 'VERIFIED_OFFICIAL' or parts.scheme != 'https' or parts.username
                or authority_id not in kb_routing.AUTHORITIES or parts.hostname not in hosts.get(authority_id, set())
                or not item.get('label_ar') or not item.get('label_en') or not item.get('verified_on')):
            continue
        key = f"service:{service['id']}" if service else f'authority:{authority_id}'
        found[key] = {'url': item['url'], 'label_ar': item['label_ar'], 'label_en': item['label_en'],
                      'verified_on': item['verified_on']}
    return found


TRACKING = load_tracking()


def tracking_for(service_id, authority_id):
    return TRACKING.get(f'service:{service_id}') or TRACKING.get(f'authority:{authority_id}')


# Records ------------------------------------------------------------------------------------------------------------

async def _collection(db):
    global _indexed
    if not _indexed:
        await db.saved_complaints.create_index([('user_id', 1), ('saved_at', -1)])
        _indexed = True
    return db.saved_complaints


def use_new_database():
    """Tests switch databases; the index is made again on the next one."""
    global _indexed
    _indexed = False


def _summary(record):
    return {'id': str(record['_id']), 'authority': record['authority'], 'service': record['service'],
            'saved_at': record['saved_at'], 'status': record['status'], 'status_updated_at': record.get('status_updated_at')}


def _full(record, user_id):
    summary = _summary(record)
    summary.update({
        'description': unseal(record.get('description'), user_id),
        'draft': unseal(record.get('draft'), user_id),
        'submitted_on': record.get('submitted_on'),
        'reference': record.get('reference'),
        'tracking': tracking_for(record['service_id'], record['authority_id']),
    })
    return summary


async def _own(db, user, record_id):
    try:
        object_id = ObjectId(record_id)
    except (InvalidId, TypeError):
        raise ServiceError('RECORD_NOT_FOUND', 404, 'لم نجد هذه الشكوى المحفوظة.') from None
    collection = await _collection(db)
    # Always scoped to the signed-in user: another user's id answers exactly like a missing one.
    record = await collection.find_one({'_id': object_id, 'user_id': user['_id']})
    if not record:
        raise ServiceError('RECORD_NOT_FOUND', 404, 'لم نجد هذه الشكوى المحفوظة.')
    return collection, record


@router.post('/complaints', status_code=201)
async def save_complaint(request: SaveRequest, authorization: str | None = Header(default=None)):
    db, user, _ = await current_user(authorization)
    try:
        service, authority, _ = kb_routing.validate_service(request.service_id)
    except ValueError:
        raise invalid_details({'service_id': 'INVALID_SERVICE'}) from None
    description = request.description.strip()
    if not description:
        raise invalid_details({'description': 'REQUIRED'})
    collection = await _collection(db)
    if await collection.count_documents({'user_id': user['_id']}) >= MAX_RECORDS:
        raise ServiceError('TOO_MANY_RECORDS', 409, 'وصلت للحد الأعلى من الشكاوى المحفوظة. احذف ما لا تحتاجه.')
    now = int(time.time())
    record = {
        'user_id': user['_id'], 'service_id': service['id'], 'authority_id': authority['id'],
        'authority': {'ar': authority.get('name_ar') or '', 'en': authority.get('name_en') or ''},
        'service': {'ar': (service.get('name_ar') or '').split(' / ')[0], 'en': (service.get('name_en') or '').split(' / ')[0]},
        'description': seal(description, user['_id']),
        'draft': seal((request.draft or '').strip(), user['_id']),
        'saved_at': now, 'status': 'not_submitted', 'status_updated_at': now,
        'submitted_on': None, 'reference': None,
    }
    record['_id'] = (await collection.insert_one(record)).inserted_id
    return _full(record, user['_id'])


@router.get('/complaints')
async def list_complaints(authorization: str | None = Header(default=None)):
    db, user, _ = await current_user(authorization)
    collection = await _collection(db)
    records = await collection.find({'user_id': user['_id']}, {'description': 0, 'draft': 0}).sort('saved_at', -1).to_list(MAX_RECORDS)
    return {'complaints': [_summary(record) for record in records]}


@router.get('/complaints/{record_id}')
async def get_complaint(record_id: str, authorization: str | None = Header(default=None)):
    db, user, _ = await current_user(authorization)
    _, record = await _own(db, user, record_id)
    return _full(record, user['_id'])


def _submitted_on(value):
    try:
        day = date.fromisoformat(value or '')
    except ValueError:
        return None
    # Not in the future (a day of slack for time zones), not before the service existed in any form.
    return day.isoformat() if date(2020, 1, 1) <= day <= date.today() + timedelta(days=1) else None


@router.patch('/complaints/{record_id}')
async def update_complaint(record_id: str, request: UpdateRequest, authorization: str | None = Header(default=None)):
    db, user, _ = await current_user(authorization)
    collection, record = await _own(db, user, record_id)
    changes = {'status': request.status, 'status_updated_at': int(time.time())}
    if request.status == 'not_submitted':
        changes.update({'submitted_on': None, 'reference': None})
    else:
        errors = {}
        submitted_on = _submitted_on(request.submitted_on)
        if not submitted_on:
            errors['submitted_on'] = 'INVALID_DATE'
        reference = ' '.join((request.reference or '').split())
        if reference and not REFERENCE.fullmatch(reference):
            errors['reference'] = 'INVALID_REFERENCE'
        if errors:
            raise invalid_details(errors)
        changes.update({'submitted_on': submitted_on, 'reference': reference or None})
    await collection.update_one({'_id': record['_id'], 'user_id': user['_id']}, {'$set': changes})
    return _full({**record, **changes}, user['_id'])


@router.delete('/complaints/{record_id}')
async def delete_complaint(record_id: str, authorization: str | None = Header(default=None)):
    db, user, _ = await current_user(authorization)
    collection, record = await _own(db, user, record_id)
    await collection.delete_one({'_id': record['_id'], 'user_id': user['_id']})
    return {'deleted': True}


async def delete_all(db, user_id):
    """With the account (FR-7): nothing the user saved outlives it."""
    collection = await _collection(db)
    await collection.delete_many({'user_id': user_id})
