"""FR-41 to FR-45: saving, listing, tracking and deleting complaints, against an in-memory database."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import base64
from datetime import date, timedelta
import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import mongomock
from fastapi.testclient import TestClient

import accounts
import saved_complaints
from main import app
from test_accounts import USER

KEY = base64.b64encode(b'k' * 32).decode()
TEXT = 'معلم في مدرسة ولدي الحكومية ضربه في الفصل.'
DRAFT = 'سعادة مدير إدارة التعليم، أتقدم بشكوى على معلم في مدرسة ولدي...'
OTHER = {**USER, 'name': 'Sara Ahmed', 'email': 'sara@example.com', 'phone': '0507654321'}


class AsyncCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def sort(self, *args, **kwargs):
        self.cursor = self.cursor.sort(*args, **kwargs)
        return self

    async def to_list(self, length=None):
        return list(self.cursor)[:length]


class AsyncCollection:
    """Like pymongo's async collection: methods are awaited, but find() hands back a cursor."""
    def __init__(self, collection):
        self.collection = collection

    def find(self, *args, **kwargs):
        return AsyncCursor(self.collection.find(*args, **kwargs))

    def __getattr__(self, name):
        method = getattr(self.collection, name)

        async def call(*args, **kwargs):
            return method(*args, **kwargs)
        return call


class AsyncDatabase:
    def __init__(self):
        self.db = mongomock.MongoClient().wajhah

    def __getattr__(self, name):
        return AsyncCollection(self.db[name])


class SavedComplaintTests(unittest.TestCase):
    def setUp(self):
        self.db = AsyncDatabase()
        accounts.use_database(self.db)
        saved_complaints.use_new_database()
        self.addCleanup(accounts.use_database, None)
        self.codes = []
        sender = patch.object(accounts, 'send_code', side_effect=lambda email, code, language: self.codes.append(code))
        sender.start()
        self.addCleanup(sender.stop)
        env = patch.dict(os.environ, {'WAJHAH_RECORDS_KEY': KEY})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app)

    def signed_in(self, user=USER):
        self.client.post('/auth/register', json=user)
        self.client.post('/auth/verify', json={'email': user['email'], 'code': self.codes[-1]})
        token = self.client.post('/auth/login', json={'email': user['email'], 'password': user['password']}).json()['token']
        return {'Authorization': f'Bearer {token}'}

    def save(self, headers, **changes):
        body = {'service_id': 'svc.education.complaint', 'description': TEXT, 'draft': DRAFT, **changes}
        return self.client.post('/complaints', headers=headers, json=body)

    # FR-41 -----------------------------------------------------------------------------------------------------------

    def test_fr41_save_keeps_what_the_user_saw_with_the_status_not_submitted(self):
        me = self.signed_in()
        response = self.save(me)
        self.assertEqual(response.status_code, 201)
        record = response.json()
        self.assertEqual(record['description'], TEXT)
        self.assertEqual(record['draft'], DRAFT)
        self.assertEqual(record['authority'], {'ar': 'وزارة التعليم', 'en': 'Ministry of Education'})
        self.assertEqual(record['service']['ar'], 'تقديم شكوى')
        self.assertEqual(record['status'], 'not_submitted')
        self.assertIsNone(record['submitted_on'])
        self.assertIsNone(record['reference'])
        self.assertIsInstance(record['saved_at'], int)

    def test_fr41_nfr7_no_stored_record_holds_readable_complaint_text(self):
        me = self.signed_in()
        self.save(me)
        stored = self.db.db.saved_complaints.find_one()
        dump = json.dumps(stored, default=str, ensure_ascii=False)
        self.assertNotIn('معلم', dump)
        self.assertNotIn('سعادة', dump)
        # A sealed text bound to one user cannot be read as another's.
        with self.assertRaises(Exception):
            saved_complaints.unseal(stored['description'], 'someone-else')

    def test_fr41_the_draft_is_optional_and_attachments_are_not_accepted(self):
        me = self.signed_in()
        record = self.save(me, draft=None).json()
        self.assertEqual(record['draft'], '')
        self.assertEqual(self.save(me, attachment='aGVsbG8=').status_code, 422)  # unknown field refused

    def test_fr41_authority_and_service_come_from_the_knowledge_base_not_the_request(self):
        me = self.signed_in()
        self.assertEqual(self.save(me, service_id='svc.fabricated').json()['detail']['fields'], {'service_id': 'INVALID_SERVICE'})
        self.assertEqual(self.save(me, authority='Fake').status_code, 422)
        self.assertEqual(self.save(me, description='   ').json()['detail']['fields'], {'description': 'REQUIRED'})
        self.assertEqual(self.save(me, description='x' * (saved_complaints.MAX_DESCRIPTION + 1)).status_code, 422)

    def test_fr41_needs_a_signed_in_user(self):
        self.assertEqual(self.save({}).status_code, 401)
        self.assertEqual(self.client.get('/complaints').status_code, 401)

    # FR-42 -----------------------------------------------------------------------------------------------------------

    def test_fr42_each_user_sees_only_their_own_records_newest_first(self):
        me, sara = self.signed_in(), self.signed_in(OTHER)
        first = self.save(me).json()
        self.db.db.saved_complaints.update_one({}, {'$set': {'saved_at': 1000}})
        second = self.save(me, service_id='svc.media.report').json()
        theirs = self.save(sara, service_id='svc.health.technical_access').json()
        listed = self.client.get('/complaints', headers=me).json()['complaints']
        self.assertEqual([item['id'] for item in listed], [second['id'], first['id']])
        self.assertEqual(set(listed[0]), {'id', 'authority', 'service', 'saved_at', 'status', 'status_updated_at'})  # no text in the list
        self.assertEqual([item['id'] for item in self.client.get('/complaints', headers=sara).json()['complaints']], [theirs['id']])
        # Another user's record answers like a missing one, for reading, changing and deleting.
        for call in (self.client.get, self.client.delete):
            self.assertEqual(call(f"/complaints/{theirs['id']}", headers=me).status_code, 404)
        self.assertEqual(self.client.patch(f"/complaints/{theirs['id']}", headers=me, json={'status': 'resolved', 'submitted_on': date.today().isoformat()}).status_code, 404)
        self.assertEqual(self.client.get('/complaints/not-an-id', headers=me).status_code, 404)

    def test_fr42_opening_a_record_shows_the_text_and_submission_details(self):
        me = self.signed_in()
        saved = self.save(me).json()
        opened = self.client.get(f"/complaints/{saved['id']}", headers=me).json()
        self.assertEqual((opened['description'], opened['draft']), (TEXT, DRAFT))
        self.assertIn('submitted_on', opened)
        self.assertIn('reference', opened)

    # FR-43 -----------------------------------------------------------------------------------------------------------

    def patch_record(self, headers, record_id, **body):
        return self.client.patch(f'/complaints/{record_id}', headers=headers, json=body)

    def test_fr43_mark_submitted_with_date_and_reference_then_follow_the_status(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        today = date.today().isoformat()
        updated = self.patch_record(me, record_id, status='submitted', submitted_on=today, reference='  TKT-2026 / 4471 ').json()
        self.assertEqual((updated['status'], updated['submitted_on'], updated['reference']), ('submitted', today, 'TKT-2026 / 4471'))
        for status in ('under_review', 'resolved', 'closed'):
            self.assertEqual(self.patch_record(me, record_id, status=status, submitted_on=today, reference='TKT-2026 / 4471').json()['status'], status)
        opened = self.client.get(f'/complaints/{record_id}', headers=me).json()
        self.assertEqual((opened['status'], opened['reference']), ('closed', 'TKT-2026 / 4471'))
        self.assertEqual(self.client.get('/complaints', headers=me).json()['complaints'][0]['status'], 'closed')

    def test_fr43_reference_is_optional_and_the_date_must_be_real_and_not_ahead(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        self.assertIsNone(self.patch_record(me, record_id, status='submitted', submitted_on=date.today().isoformat()).json()['reference'])
        future = (date.today() + timedelta(days=5)).isoformat()
        for bad in (None, '', '2026-02-30', future, '1999-01-01', 'yesterday'):
            response = self.patch_record(me, record_id, status='submitted', submitted_on=bad)
            self.assertEqual(response.json()['detail']['fields'], {'submitted_on': 'INVALID_DATE'}, bad)
        self.assertEqual(self.patch_record(me, record_id, status='submitted', submitted_on=date.today().isoformat(), reference='<script>').json()['detail']['fields'],
                         {'reference': 'INVALID_REFERENCE'})
        self.assertEqual(self.patch_record(me, record_id, status='done').status_code, 422)

    def test_fr43_back_to_not_submitted_clears_the_submission(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        self.patch_record(me, record_id, status='submitted', submitted_on=date.today().isoformat(), reference='A-1')
        cleared = self.patch_record(me, record_id, status='not_submitted').json()
        self.assertEqual((cleared['status'], cleared['submitted_on'], cleared['reference']), ('not_submitted', None, None))

    # FR-44 -----------------------------------------------------------------------------------------------------------

    def test_fr44_only_a_verified_official_link_on_the_authoritys_own_host_is_shown(self):
        links = {'links': [
            {'service_id': 'svc.health.technical_access', 'url': 'https://937.moh.gov.sa/tickets/', 'label_ar': 'متابعة البلاغات',
             'label_en': 'Track tickets', 'verification_state': 'VERIFIED_OFFICIAL', 'verified_on': '2026-12-06'},
            {'authority_id': 'auth.moe', 'url': 'https://tawasul.moe.gov.sa/', 'label_ar': 'تواصل', 'label_en': 'Tawasul',
             'verification_state': 'VERIFIED_OFFICIAL', 'verified_on': '2026-12-06'},
            {'service_id': 'svc.media.report', 'url': 'https://e.gmedia.gov.sa/', 'label_ar': 'x', 'label_en': 'x',
             'verification_state': 'REPORTED_OBSERVED_NOT_RECHECKED', 'verified_on': '2026-12-06'},   # not verified
            {'service_id': 'svc.investment.integrity', 'url': 'https://phish.example.com/track', 'label_ar': 'x', 'label_en': 'x',
             'verification_state': 'VERIFIED_OFFICIAL', 'verified_on': '2026-12-06'},                 # not the authority's host
            {'authority_id': 'auth.hrsd', 'url': 'http://selfservice.hrsd.gov.sa/', 'label_ar': 'x', 'label_en': 'x',
             'verification_state': 'VERIFIED_OFFICIAL', 'verified_on': '2026-12-06'},                 # not https
            {'authority_id': 'auth.gmedia', 'url': 'https://937.moh.gov.sa/tickets/', 'label_ar': 'x', 'label_en': 'x',
             'verification_state': 'VERIFIED_OFFICIAL', 'verified_on': '2026-12-06'},                 # another authority's host
        ]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'links.json'
            path.write_text(json.dumps(links), encoding='utf-8')
            found = saved_complaints.load_tracking(path)
        self.assertEqual(set(found), {'service:svc.health.technical_access', 'authority:auth.moe'})
        with patch.object(saved_complaints, 'TRACKING', found):
            me = self.signed_in()
            health = self.save(me, service_id='svc.health.technical_access').json()
            self.assertEqual(health['tracking']['url'], 'https://937.moh.gov.sa/tickets/')
            education = self.save(me).json()  # no link for the service: its authority's one
            self.assertEqual(education['tracking']['url'], 'https://tawasul.moe.gov.sa/')
            self.assertIsNone(self.save(me, service_id='svc.media.report').json()['tracking'])

    def test_fr44_the_shipped_links_all_pass_the_same_check(self):
        raw = json.loads(saved_complaints.TRACKING_FILE.read_text(encoding='utf-8')) if saved_complaints.TRACKING_FILE.exists() else {'links': []}
        self.assertEqual(len(saved_complaints.load_tracking()), len(raw['links']))
        for item in raw['links']:
            self.assertTrue(item.get('source_url', '').startswith('https://'), item)
            self.assertTrue(item.get('quote'), item)

    # FR-45 -----------------------------------------------------------------------------------------------------------

    def test_fr45_delete_removes_the_record_and_everything_in_it(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        self.patch_record(me, record_id, status='submitted', submitted_on=date.today().isoformat(), reference='A-1')
        self.assertEqual(self.client.delete(f'/complaints/{record_id}', headers=me).json(), {'deleted': True})
        self.assertEqual(self.client.get(f'/complaints/{record_id}', headers=me).status_code, 404)
        self.assertEqual(self.db.db.saved_complaints.count_documents({}), 0)

    def test_fr7_deleting_the_account_deletes_its_saved_complaints_only(self):
        me, sara = self.signed_in(), self.signed_in(OTHER)
        self.save(me)
        self.save(sara)
        self.client.request('DELETE', '/profile', headers=me, json={'password': USER['password']})
        self.assertEqual(self.db.db.saved_complaints.count_documents({}), 1)
        self.assertEqual(len(self.client.get('/complaints', headers=sara).json()['complaints']), 1)

    # Limits ----------------------------------------------------------------------------------------------------------

    def test_request_size_and_record_count_are_bounded(self):
        me = self.signed_in()
        big = self.client.post('/complaints', headers=me, json={'service_id': 'svc.media.report', 'description': 'x' * 600000})
        self.assertEqual(big.status_code, 413)
        with patch.object(saved_complaints, 'MAX_RECORDS', 2):
            self.save(me)
            self.save(me)
            self.assertEqual(self.save(me).json()['detail']['code'], 'TOO_MANY_RECORDS')

    def test_records_key_must_be_32_bytes(self):
        with patch.dict(os.environ, {'WAJHAH_RECORDS_KEY': base64.b64encode(b'short').decode()}):
            me = self.signed_in()
            self.assertEqual(self.save(me).status_code, 503)

    def test_production_needs_a_records_key_with_accounts(self):
        import production
        env = {'MONGODB_URI': 'mongodb+srv://cluster.example.net', 'SMTP_HOST': 'smtp.example.net'}
        self.assertTrue(any('WAJHAH_RECORDS_KEY' in problem for problem in production.problems(env)))
        self.assertFalse(any('WAJHAH_RECORDS_KEY' in problem for problem in production.problems({**env, 'WAJHAH_RECORDS_KEY': KEY})))

    # Hard cases -----------------------------------------------------------------------------------------------------

    def test_anything_the_site_can_hand_over_can_be_saved(self):
        """The description holds every turn of one conversation; the draft is as long as complaint_drafts allows."""
        import complaint_drafts
        from contracts import MAX_HISTORY_TOTAL
        self.assertGreaterEqual(saved_complaints.MAX_DESCRIPTION, MAX_HISTORY_TOTAL)
        self.assertEqual(saved_complaints.MAX_DRAFT, complaint_drafts.MAX_DRAFT_TEXT)
        me = self.signed_in()
        long_text, long_draft = 'ش' * saved_complaints.MAX_DESCRIPTION, 'م' * saved_complaints.MAX_DRAFT
        saved = self.save(me, description=long_text, draft=long_draft)
        self.assertEqual(saved.status_code, 201)
        opened = self.client.get(f"/complaints/{saved.json()['id']}", headers=me).json()
        self.assertEqual((len(opened['description']), len(opened['draft'])), (len(long_text), len(long_draft)))

    def test_text_comes_back_exactly_as_written(self):
        me = self.signed_in()
        text = 'سطر أول\n\nسطر «ثانٍ» — مع رقم ١٢٣ و emoji 🙂 و <b>وسم</b> و "اقتباس"\tوتبويب'
        record = self.save(me, description=text, draft=text[::-1]).json()
        opened = self.client.get(f"/complaints/{record['id']}", headers=me).json()
        self.assertEqual((opened['description'], opened['draft']), (text, text[::-1]))

    def test_a_changed_key_gives_a_clear_error_not_a_crash_and_the_list_still_works(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        other_key = base64.b64encode(b'z' * 32).decode()
        with patch.dict(os.environ, {'WAJHAH_RECORDS_KEY': other_key}):
            opened = self.client.get(f'/complaints/{record_id}', headers=me)
            self.assertEqual((opened.status_code, opened.json()['detail']['code']), (503, 'RECORDS_UNAVAILABLE'))
            self.assertEqual(len(self.client.get('/complaints', headers=me).json()['complaints']), 1)
            self.assertEqual(self.client.delete(f'/complaints/{record_id}', headers=me).status_code, 200)  # still deletable

    def test_a_malformed_key_gives_a_clear_error(self):
        for bad in ('not base64 at all!!', base64.b64encode(b'short').decode()):
            with self.subTest(key=bad), patch.dict(os.environ, {'WAJHAH_RECORDS_KEY': bad}):
                me = self.signed_in({**OTHER, 'email': f'{len(bad)}@example.com', 'phone': f'05000000{len(bad):02d}'})
                response = self.save(me)
                self.assertEqual((response.status_code, response.json()['detail']['code']), (503, 'RECORDS_UNAVAILABLE'))

    def test_without_a_key_vercel_and_production_refuse_instead_of_making_one(self):
        me = self.signed_in()
        with tempfile.TemporaryDirectory() as folder, patch.object(saved_complaints, 'KEY_FILE', Path(folder) / 'records.key'):
            for env in ({'VERCEL': '1'}, {'WAJHAH_ENV': 'production'}):
                with self.subTest(env=env), patch.dict(os.environ, env):
                    os.environ.pop('WAJHAH_RECORDS_KEY', None)
                    response = self.save(me)
                    self.assertEqual((response.status_code, response.json()['detail']['code']), (503, 'RECORDS_UNAVAILABLE'))
                    self.assertFalse((Path(folder) / 'records.key').exists())

    def test_in_development_one_key_file_is_made_once_and_kept_private(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(saved_complaints, 'KEY_FILE', Path(folder) / 'data' / 'records.key'):
            os.environ.pop('WAJHAH_RECORDS_KEY', None)
            first = saved_complaints.seal('نص', 'u1')
            key_file = Path(folder) / 'data' / 'records.key'
            self.assertTrue(key_file.exists())
            self.assertEqual(oct(key_file.stat().st_mode & 0o777), '0o600')
            created = key_file.read_text()
            second = saved_complaints.seal('نص آخر', 'u1')
            self.assertEqual(key_file.read_text(), created)  # not replaced
            self.assertEqual((saved_complaints.unseal(first, 'u1'), saved_complaints.unseal(second, 'u1')), ('نص', 'نص آخر'))

    def test_odd_ids_and_operator_shaped_values_are_refused(self):
        me = self.signed_in()
        for record_id in ('$where', '{"$ne":null}', '0' * 24, 'z' * 24, '..%2F..'):
            with self.subTest(record_id=record_id):
                self.assertEqual(self.client.get(f'/complaints/{record_id}', headers=me).status_code, 404)
        self.assertEqual(self.save(me, service_id={'$ne': None}).status_code, 422)
        self.assertEqual(self.save(me, description={'$gt': ''}).status_code, 422)
        record_id = self.save(me).json()['id']
        self.assertEqual(self.patch_record(me, record_id, status='submitted', submitted_on=date.today().isoformat(), user_id='x').status_code, 422)
        self.assertEqual(self.patch_record(me, record_id, status={'$ne': 1}).status_code, 422)

    def test_reference_numbers_in_arabic_digits_are_kept(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        updated = self.patch_record(me, record_id, status='submitted', submitted_on=date.today().isoformat(), reference='بلاغ-١٢٣٤')
        self.assertEqual(updated.json()['reference'], 'بلاغ-١٢٣٤')

    def test_an_ended_session_cannot_reach_saved_complaints(self):
        me = self.signed_in()
        record_id = self.save(me).json()['id']
        self.client.post('/auth/logout', headers=me)
        for call in (lambda: self.client.get('/complaints', headers=me), lambda: self.client.get(f'/complaints/{record_id}', headers=me),
                     lambda: self.save(me), lambda: self.client.delete(f'/complaints/{record_id}', headers=me)):
            self.assertEqual(call().status_code, 401)
        self.assertEqual(self.db.db.saved_complaints.count_documents({}), 1)  # nothing was deleted by the attempt


if __name__ == '__main__':
    unittest.main()
