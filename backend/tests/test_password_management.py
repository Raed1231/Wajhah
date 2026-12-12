"""FR-39 (password reset by e-mail code) and FR-40 (change password), against an in-memory database."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import accounts
import password_management
from main import app
from test_accounts import USER, AsyncDatabase

REAL_SEND_RESET = password_management.send_reset_code  # kept before the tests replace it


class PasswordTests(unittest.TestCase):
    def setUp(self):
        self.db = AsyncDatabase()
        accounts.use_database(self.db)
        self.addCleanup(accounts.use_database, None)
        self.codes, self.reset_codes = [], []
        for target, name, store in ((accounts, 'send_code', self.codes), (password_management, 'send_reset_code', self.reset_codes)):
            sender = patch.object(target, name, side_effect=lambda email, code, language, store=store: store.append(code))
            sender.start()
            self.addCleanup(sender.stop)
        self.client = TestClient(app)

    def account(self, verify=True):
        self.client.post('/auth/register', json=USER)
        if verify:
            self.client.post('/auth/verify', json={'email': USER['email'], 'code': self.codes[-1]})

    def sign_in(self, password=USER['password']):
        response = self.client.post('/auth/login', json={'email': USER['email'], 'password': password})
        return {'Authorization': f"Bearer {response.json()['token']}"} if response.status_code == 200 else response

    def user(self):
        return self.db.db.users.find_one({'email': USER['email'].lower()})

    def request_reset(self, email=USER['email']):
        return self.client.post('/auth/password-reset/request', json={'email': email, 'language': 'ar'})

    def confirm(self, code, password='newpass456', email=USER['email']):
        return self.client.post('/auth/password-reset/confirm', json={'email': email, 'code': code, 'new_password': password})

    # FR-39 -----------------------------------------------------------------------------------------------------------

    def test_fr39_reset_sets_the_new_password_and_ends_every_session(self):
        self.account()
        first, second = self.sign_in(), self.sign_in()
        self.assertEqual(self.request_reset().json(), {'code_sent': True})
        self.assertEqual(len(self.reset_codes), 1)
        self.assertRegex(self.reset_codes[0], r'^\d{6}$')
        stored = self.user()
        self.assertNotIn(self.reset_codes[0], str(stored))  # only a hash is kept (NFR-6)
        self.assertEqual(self.confirm(self.reset_codes[0]).json(), {'reset': True})
        for headers in (first, second):
            self.assertEqual(self.client.get('/profile', headers=headers).status_code, 401)
        self.assertEqual(self.sign_in().status_code, 401)  # the old password no longer works
        self.assertIsInstance(self.sign_in('newpass456'), dict)
        self.assertFalse({'reset_code_hash', 'reset_expires_at', 'reset_attempts'} & set(self.user()))

    def test_fr39_the_code_works_once(self):
        self.account()
        self.request_reset()
        code = self.reset_codes[-1]
        self.assertEqual(self.confirm(code).status_code, 200)
        again = self.confirm(code, 'another789')
        self.assertEqual((again.status_code, again.json()['detail']['code']), (400, 'INVALID_CODE'))
        self.assertIsInstance(self.sign_in('newpass456'), dict)

    def test_fr39_nfr6_five_wrong_tries_then_a_new_code_is_needed(self):
        self.account()
        self.request_reset()
        code = self.reset_codes[-1]
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            self.assertEqual(self.confirm(wrong).json()['detail']['code'], 'INVALID_CODE')
        locked = self.confirm(code)
        self.assertEqual((locked.status_code, locked.json()['detail']['code']), (429, 'TOO_MANY_ATTEMPTS'))
        self.assertIsInstance(self.sign_in(), dict)  # the password is unchanged

    def test_fr39_nfr6_the_code_expires_after_ten_minutes(self):
        self.account()
        self.request_reset()
        self.db.db.users.update_one({'email': USER['email'].lower()}, {'$set': {'reset_expires_at': int(time.time()) - 1}})
        expired = self.confirm(self.reset_codes[-1])
        self.assertEqual((expired.status_code, expired.json()['detail']['code']), (400, 'CODE_EXPIRED'))
        self.assertEqual(password_management.CODE_SECONDS, 600)
        self.assertEqual(password_management.MAX_CODE_ATTEMPTS, 5)

    def test_fr39_new_password_follows_fr1_rules_and_is_checked_before_the_code(self):
        self.account()
        self.request_reset()
        for weak in ('short1', 'onlyletters', '12345678'):
            response = self.confirm(self.reset_codes[-1], weak)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()['detail']['fields'], {'new_password': 'WEAK_PASSWORD'})
        self.assertEqual(self.user()['reset_attempts'], 0)  # a weak password does not use up a try
        self.assertEqual(self.confirm(self.reset_codes[-1]).status_code, 200)

    def test_fr39_an_unknown_email_gets_the_same_answer_and_nothing_is_sent(self):
        self.assertEqual(self.request_reset('nobody@example.com').json(), {'code_sent': True})
        self.assertEqual(self.reset_codes, [])
        self.assertEqual(self.confirm('123456', email='nobody@example.com').json()['detail']['code'], 'INVALID_CODE')

    def test_fr39_a_second_request_within_a_minute_sends_nothing_and_says_the_same(self):
        self.account()
        self.request_reset()
        self.assertEqual(self.request_reset().json(), {'code_sent': True})
        self.assertEqual(len(self.reset_codes), 1)
        self.db.db.users.update_one({'email': USER['email'].lower()}, {'$set': {'reset_sent_at': int(time.time()) - 61}})
        self.request_reset()
        self.assertEqual(len(self.reset_codes), 2)
        self.assertEqual(self.confirm(self.reset_codes[0]).json()['detail']['code'], 'INVALID_CODE')  # the old one is replaced
        self.assertEqual(self.confirm(self.reset_codes[1]).status_code, 200)

    def test_fr39_reset_and_verification_codes_never_stand_for_each_other(self):
        self.account(verify=False)
        verification = self.codes[-1]
        self.request_reset()
        # The verification code does not reset the password, and the pending verification survives the request.
        self.assertEqual(self.confirm(verification).json()['detail']['code'], 'INVALID_CODE')
        self.assertTrue(self.user().get('code_hash'))
        # A reset code proves the e-mail, so it also activates the account (FR-4).
        self.assertEqual(self.confirm(self.reset_codes[-1]).status_code, 200)
        self.assertTrue(self.user()['verified'])
        self.assertIsInstance(self.sign_in('newpass456'), dict)

    def test_fr39_email_text_says_ten_minutes_and_single_use(self):
        sent = []

        class Smtp:
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def starttls(self): pass
            def login(self, *args): pass
            def send_message(self, message): sent.append(message)
        with patch.dict('os.environ', {'SMTP_HOST': 'smtp.example.test', 'SMTP_FROM': 'noreply@example.test'}), \
                patch.object(password_management.smtplib, 'SMTP', Smtp):
            REAL_SEND_RESET('a@example.test', '123456', 'ar')
            REAL_SEND_RESET('a@example.test', '123456', 'en')
        self.assertIn('123456', sent[0].get_content())
        self.assertIn('10', sent[0].get_content())
        self.assertIn('expires in 10 minutes and works once', sent[1].get_content())

    # FR-40 -----------------------------------------------------------------------------------------------------------

    def change(self, headers, current, new):
        return self.client.post('/auth/change-password', headers=headers, json={'current_password': current, 'new_password': new})

    def test_fr40_change_needs_the_current_password_and_keeps_only_this_session(self):
        self.account()
        here, elsewhere = self.sign_in(), self.sign_in()
        wrong = self.change(here, 'wrongpass1', 'newpass456')
        self.assertEqual((wrong.status_code, wrong.json()['detail']['fields']), (401, {'current_password': 'WRONG_PASSWORD'}))
        self.assertEqual(self.change(here, USER['password'], 'newpass456').json(), {'changed': True})
        self.assertEqual(self.client.get('/profile', headers=here).status_code, 200)
        self.assertEqual(self.client.get('/profile', headers=elsewhere).status_code, 401)
        self.assertEqual(self.sign_in().status_code, 401)
        self.assertIsInstance(self.sign_in('newpass456'), dict)
        self.assertNotIn('newpass456', str(self.user()))  # NFR-6: never stored readable

    def test_fr40_new_password_follows_fr1_and_differs_from_the_current(self):
        self.account()
        here = self.sign_in()
        self.assertEqual(self.change(here, USER['password'], 'weak').json()['detail']['fields'], {'new_password': 'WEAK_PASSWORD'})
        self.assertEqual(self.change(here, USER['password'], USER['password']).json()['detail']['fields'], {'new_password': 'SAME_PASSWORD'})
        self.assertIsInstance(self.sign_in(), dict)  # nothing changed

    def test_fr40_needs_a_session(self):
        self.account()
        self.assertEqual(self.change({}, USER['password'], 'newpass456').status_code, 401)
        self.assertEqual(self.change({'Authorization': 'Bearer nonsense'}, USER['password'], 'newpass456').status_code, 401)

    def test_fr40_a_change_cancels_a_pending_reset_code(self):
        self.account()
        self.request_reset()
        here = self.sign_in()
        self.change(here, USER['password'], 'newpass456')
        self.assertEqual(self.confirm(self.reset_codes[-1], 'third789x').json()['detail']['code'], 'INVALID_CODE')

    # Hard cases -----------------------------------------------------------------------------------------------------

    def test_the_email_is_matched_in_any_case_and_spaces_around_the_code_are_ignored(self):
        self.account()
        self.request_reset('  KHALED@example.COM ')
        self.assertEqual(len(self.reset_codes), 1)
        self.assertEqual(self.confirm(f' {self.reset_codes[-1]} ', email='khaled@EXAMPLE.com').status_code, 200)

    def test_a_code_that_is_not_six_digits_counts_as_a_wrong_try(self):
        self.account()
        self.request_reset()
        for bad in ('abcdef', '12345', '1234567', '', '١٢٣٤٥٦'):
            self.assertEqual(self.confirm(bad).json()['detail']['code'], 'INVALID_CODE', bad)
        self.assertEqual(self.confirm(self.reset_codes[-1]).json()['detail']['code'], 'TOO_MANY_ATTEMPTS')

    def test_a_new_code_after_the_limit_starts_again(self):
        self.account()
        self.request_reset()
        for _ in range(5):
            self.confirm('000000' if self.reset_codes[-1] != '000000' else '111111')
        self.db.db.users.update_one({'email': USER['email'].lower()}, {'$set': {'reset_sent_at': int(time.time()) - 61}})
        self.request_reset()
        self.assertEqual(self.confirm(self.reset_codes[-1]).status_code, 200)

    def test_one_users_reset_does_not_touch_another_user(self):
        self.account()
        other = {**USER, 'name': 'Sara Ahmed', 'email': 'sara@example.com', 'phone': '0507654321'}
        self.client.post('/auth/register', json=other)
        self.client.post('/auth/verify', json={'email': other['email'], 'code': self.codes[-1]})
        theirs = self.client.post('/auth/login', json={'email': other['email'], 'password': other['password']}).json()['token']
        self.request_reset()
        self.assertEqual(self.confirm(self.reset_codes[-1]).status_code, 200)
        self.assertEqual(self.client.get('/profile', headers={'Authorization': f'Bearer {theirs}'}).status_code, 200)
        self.assertIsNotNone(self.client.post('/auth/login', json={'email': other['email'], 'password': other['password']}).json().get('token'))

    def test_a_code_for_one_email_does_not_reset_another(self):
        self.account()
        other = {**USER, 'name': 'Sara Ahmed', 'email': 'sara@example.com', 'phone': '0507654321'}
        self.client.post('/auth/register', json=other)
        self.client.post('/auth/verify', json={'email': other['email'], 'code': self.codes[-1]})
        self.request_reset()          # code for Khaled
        self.request_reset(other['email'])
        self.assertEqual(self.confirm(self.reset_codes[0], email=other['email']).json()['detail']['code'], 'INVALID_CODE')

    def test_an_email_that_fails_to_send_still_answers_the_same(self):
        self.account()
        with patch.object(password_management, 'send_reset_code', side_effect=OSError('smtp down')):
            response = self.request_reset()
        self.assertEqual((response.status_code, response.json()), (200, {'code_sent': True}))

    def test_requests_with_unexpected_fields_are_refused(self):
        self.account()
        self.assertEqual(self.client.post('/auth/password-reset/request', json={'email': USER['email'], 'admin': True}).status_code, 422)
        self.assertEqual(self.client.post('/auth/password-reset/confirm', json={'email': USER['email'], 'code': '1', 'new_password': 'x1x1x1x1', 'verified': True}).status_code, 422)
        here = self.sign_in()
        self.assertEqual(self.client.post('/auth/change-password', headers=here, json={'current_password': USER['password'], 'new_password': 'newpass456', 'email': 'x@y.z'}).status_code, 422)
        self.assertEqual(self.client.post('/auth/password-reset/request', json={'email': {'$ne': None}}).status_code, 422)


if __name__ == '__main__':
    unittest.main()
