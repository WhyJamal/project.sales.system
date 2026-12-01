import base64
import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from organizations.models import Organization
from payments.models import PendingPayment, UzumTransaction
from wallet.views import get_or_create_wallet

SID = 101202
AUTH = 'Basic ' + base64.b64encode(b'login:pass').decode()
TID = '5c398d7e-76b6-11ee-96da-f3a095c6289d'


@override_settings(UZUM_SERVICE_ID=SID, UZUM_LOGIN='login', UZUM_PASSWORD='pass')
class UzumWebhookTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', inn='123456789')
        self.pending = PendingPayment.objects.create(organization=self.org, amount=Decimal('50000'), wallet_topup=True)
        self.params = {'order_id': str(self.pending.id)}

    def call(self, op, body=None, auth=AUTH, raw=None):
        body = {'serviceId': SID, 'timestamp': 1, **(body or {})}
        return self.client.post(f'/api/payments/uzum/webhook/{op}', raw if raw is not None else json.dumps(body),
                                content_type='application/json', HTTP_AUTHORIZATION=auth)

    def create(self, **kw):
        return self.call('create', {'transId': TID, 'params': self.params, 'amount': 5_000_000, **kw})

    def test_auth_and_format_errors(self):
        self.assertEqual(self.call('check', {'params': self.params}, auth='Basic AAAA').json()['errorCode'], '10001')
        self.assertEqual(self.client.get('/api/payments/uzum/webhook/check').json()['errorCode'], '10003')
        self.assertEqual(self.call('check', raw='{bad').json()['errorCode'], '10002')
        self.assertEqual(self.call('check', {'params': None}).json()['errorCode'], '10005')
        self.assertEqual(self.call('check', {'params': self.params, 'serviceId': 1}).json()['errorCode'], '10006')

    def test_check(self):
        r = self.call('check', {'params': self.params})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['status'], 'OK')
        self.assertEqual(r.json()['data']['fio']['value'], 'Acme')
        self.assertEqual(self.call('check', {'params': {'order_id': '999999'}}).json()['errorCode'], '10007')
        self.assertEqual(self.call('check', {'params': {'order_id': 'abc'}}).json()['errorCode'], '10007')

    def test_full_flow_credits_wallet_once(self):
        r = self.create()
        self.assertEqual((r.status_code, r.json()['status'], r.json()['amount']), (200, 'CREATED', 5_000_000))
        self.assertEqual(self.create().json()['errorCode'], '10010')
        self.assertEqual(self.call('status', {'transId': TID}).json()['status'], 'CREATED')

        r = self.call('confirm', {'transId': TID, 'paymentSource': 'HUMO', 'phone': '998901234567'})
        self.assertEqual(r.json()['status'], 'CONFIRMED')
        self.assertEqual(get_or_create_wallet(self.org).balance, Decimal('50000'))

        self.assertEqual(self.call('confirm', {'transId': TID}).json()['errorCode'], '10016')
        self.assertEqual(get_or_create_wallet(self.org).balance, Decimal('50000'))
        self.assertEqual(self.call('check', {'params': self.params}).json()['errorCode'], '10008')
        self.assertEqual(self.call('status', {'transId': TID}).json()['status'], 'CONFIRMED')

    def test_wrong_amount(self):
        self.assertEqual(self.create(amount=4_000_000).json()['errorCode'], '10011')

    def test_reverse_confirmed(self):
        self.create()
        self.call('confirm', {'transId': TID})
        r = self.call('reverse', {'transId': TID})
        self.assertEqual(r.json()['status'], 'REVERSED')
        self.assertEqual(get_or_create_wallet(self.org).balance, Decimal('0'))
        self.assertEqual(self.call('reverse', {'transId': TID}).json()['errorCode'], '10018')
        self.assertEqual(self.call('confirm', {'transId': TID}).json()['errorCode'], '10015')
        self.assertEqual(self.call('status', {'transId': TID}).json()['status'], 'REVERSED')

    def test_reverse_refused_when_money_spent(self):
        self.create()
        self.call('confirm', {'transId': TID})
        get_or_create_wallet(self.org).withdraw(Decimal('30000'))
        self.assertEqual(self.call('reverse', {'transId': TID}).json()['errorCode'], '10017')

    def test_reverse_before_confirm(self):
        self.create()
        self.assertEqual(self.call('reverse', {'transId': TID}).json()['status'], 'REVERSED')
        self.assertEqual(get_or_create_wallet(self.org).balance, Decimal('0'))

    def test_unknown_transaction(self):
        for op in ('confirm', 'reverse', 'status'):
            self.assertEqual(self.call(op, {'transId': TID}).json()['errorCode'], '10014')

    def test_expired_after_30_minutes(self):
        self.create()
        UzumTransaction.objects.update(created_at=timezone.now() - timedelta(minutes=31))
        self.assertEqual(self.call('confirm', {'transId': TID}).json()['errorCode'], '10015')
        self.assertEqual(UzumTransaction.objects.get().status, 'failed')
        self.assertEqual(get_or_create_wallet(self.org).balance, Decimal('0'))
