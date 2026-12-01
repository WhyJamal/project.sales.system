"""
Uzum Bank Merchant API (https://developer.uzumbank.uz/merchant).

Uzum Bank calls five webhooks on OUR server (POST, JSON, HTTP Basic auth):
    check -> create -> confirm        (reverse / status may come at any time)

Mapping to this project:
    params.order_id (or account / user_id) == PendingPayment.id of a wallet top-up
    (created by the site through POST payments/click/create/ with wallet_topup=true)
    amount is in TIYIN (1 UZS = 100 tiyin)
    /confirm credits the organization's wallet; /reverse takes the money back.

Errors: HTTP 400 + {"status": "FAILED", "errorCode": "<str>"}.
"""
import base64
import hmac
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from wallet.views import get_or_create_wallet

from .models import ClickTransaction, PendingPayment, UzumTransaction

logger = logging.getLogger(__name__)

ACCESS_DENIED = '10001'
BAD_JSON = '10002'
BAD_METHOD = '10003'
MISSING_PARAMS = '10005'
BAD_SERVICE = '10006'
ACCOUNT_NOT_FOUND = '10007'
ALREADY_PAID = '10008'
PAYMENT_CANCELLED = '10009'
TRANS_EXISTS = '10010'
BAD_AMOUNT = '10011'
TRANS_NOT_FOUND = '10014'
TRANS_CANCELLED = '10015'
ALREADY_CONFIRMED = '10016'
CANNOT_CANCEL = '10017'
ALREADY_CANCELLED = '10018'
INTERNAL = '99999'

# which time field an error response of each operation carries
TIME_FIELD = {'check': 'timestamp', 'create': 'transTime', 'confirm': 'confirmTime', 'reverse': 'reverseTime', 'status': 'transTime'}


class UzumError(Exception):
    def __init__(self, code):
        self.code = code


def _ms(dt=None):
    return int((dt or timezone.now()).timestamp() * 1000)


def _tiyin(amount) -> int:
    return int((amount * 100).to_integral_value())


def _data(pending) -> dict:
    return {
        'account': {'value': str(pending.id)},
        'fio': {'value': pending.organization.name},
    }


def _authorized(request) -> bool:
    login, password = settings.UZUM_LOGIN, settings.UZUM_PASSWORD
    if not login or not password:
        return False  # not configured -> nobody gets in
    header = request.META.get('HTTP_AUTHORIZATION', '')
    scheme, _, token = header.partition(' ')
    if scheme.lower() != 'basic' or not token:
        return False
    try:
        given = base64.b64decode(token.strip()).decode('utf-8')
    except Exception:
        return False
    expected = f'{login}:{password}'
    return hmac.compare_digest(given.encode('utf-8'), expected.encode('utf-8'))


def _fail(op, code, service_id=None, trans_id=None):
    body = {
        'serviceId': service_id if service_id is not None else settings.UZUM_SERVICE_ID,
        'status': 'FAILED',
        'errorCode': code,
        TIME_FIELD[op]: _ms(),
    }
    if trans_id:
        body['transId'] = trans_id
    return JsonResponse(body, status=400)


def _is_expired(tx) -> bool:
    return timezone.now() - tx.created_at > timedelta(minutes=settings.UZUM_TRANSACTION_TTL_MINUTES)


def _expire_if_needed(tx):
    """A transaction not confirmed within 30 minutes is failed on our side (per Uzum docs)."""
    if tx.status == UzumTransaction.STATUS_CREATED and _is_expired(tx):
        tx.status = UzumTransaction.STATUS_FAILED
        tx.save(update_fields=['status', 'updated_at'])


def _find_pending(params, lock=False):
    raw = None
    for key in settings.UZUM_ACCOUNT_KEYS:
        value = params.get(key)
        if value not in (None, ''):
            raw = value
            break
    if raw is None:
        raise UzumError(MISSING_PARAMS)
    try:
        pk = int(str(raw).strip())
    except ValueError:
        raise UzumError(ACCOUNT_NOT_FOUND)
    qs = PendingPayment.objects.select_related('organization').filter(pk=pk, wallet_topup=True)
    if lock:
        qs = qs.select_for_update(of=('self',))
    pending = qs.first()
    if pending is None:
        raise UzumError(ACCOUNT_NOT_FOUND)
    return pending


def _assert_payable(pending, ignore_trans_id=None):
    """10008 if already paid (Uzum or Click), 10009 if the payment was cancelled."""
    txs = pending.uzum_transactions.all()
    if ignore_trans_id:
        txs = txs.exclude(trans_id=ignore_trans_id)
    for tx in txs:
        _expire_if_needed(tx)
    statuses = set(txs.values_list('status', flat=True))
    if UzumTransaction.STATUS_CONFIRMED in statuses:
        raise UzumError(ALREADY_PAID)
    if ClickTransaction.objects.filter(merchant_trans_id=str(pending.id), status='completed').exists():
        raise UzumError(ALREADY_PAID)
    if UzumTransaction.STATUS_REVERSED in statuses:
        raise UzumError(PAYMENT_CANCELLED)


# ---------------------------------------------------------------- handlers

def _check(body, service_id):
    pending = _find_pending(body['params'])
    _assert_payable(pending)
    return {'serviceId': service_id, 'timestamp': _ms(), 'status': 'OK', 'data': _data(pending)}


def _create(body, service_id):
    trans_id = str(body['transId'])
    amount = body['amount']
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise UzumError(BAD_AMOUNT)

    with transaction.atomic():
        pending = _find_pending(body['params'], lock=True)

        if UzumTransaction.objects.filter(trans_id=trans_id).exists():
            raise UzumError(TRANS_EXISTS)
        _assert_payable(pending)
        if amount != _tiyin(pending.amount):
            raise UzumError(BAD_AMOUNT)

        tx = UzumTransaction.objects.create(
            trans_id=trans_id, service_id=service_id, pending=pending, amount=amount,
        )

    return {
        'serviceId': service_id, 'transId': trans_id, 'status': 'CREATED',
        'transTime': _ms(tx.created_at), 'data': _data(pending), 'amount': tx.amount,
    }


def _locked_tx(trans_id):
    tx = UzumTransaction.objects.select_for_update(of=('self',)).filter(trans_id=str(trans_id)).first()
    if tx is None:
        raise UzumError(TRANS_NOT_FOUND)
    return tx


def _confirm(body, service_id):
    trans_id = str(body['transId'])
    with transaction.atomic():
        tx = _locked_tx(trans_id)
        pending = PendingPayment.objects.select_related('organization').select_for_update(of=('self',)).get(pk=tx.pending_id)

        if tx.status == UzumTransaction.STATUS_CONFIRMED:
            raise UzumError(ALREADY_CONFIRMED)
        if tx.status in (UzumTransaction.STATUS_REVERSED, UzumTransaction.STATUS_FAILED):
            raise UzumError(TRANS_CANCELLED)
        if _is_expired(tx):
            tx.status = UzumTransaction.STATUS_FAILED
            tx.save(update_fields=['status', 'updated_at'])
            return None  # committed above, answered below
        if ClickTransaction.objects.filter(merchant_trans_id=str(pending.id), status='completed').exists():
            raise UzumError(ALREADY_PAID)
        if pending.uzum_transactions.filter(status=UzumTransaction.STATUS_CONFIRMED).exists():
            raise UzumError(ALREADY_PAID)  # the same payment number was paid through another transId

        wallet = get_or_create_wallet(pending.organization)
        wallet.deposit(pending.amount, description=f'Uzum Bank #{pending.id}')

        tx.status = UzumTransaction.STATUS_CONFIRMED
        tx.confirmed_at = timezone.now()
        tx.payment_source = str(body.get('paymentSource') or '')[:40]
        tx.phone = str(body.get('phone') or '')[:20]
        tx.save()
        logger.info('Uzum confirmed: org=%s amount=%s trans=%s', pending.organization.name, pending.amount, trans_id)

    return {
        'serviceId': service_id, 'transId': trans_id, 'status': 'CONFIRMED',
        'confirmTime': _ms(tx.confirmed_at), 'data': _data(pending), 'amount': tx.amount,
    }


def _reverse(body, service_id):
    trans_id = str(body['transId'])
    with transaction.atomic():
        tx = _locked_tx(trans_id)
        pending = PendingPayment.objects.select_related('organization').get(pk=tx.pending_id)

        if tx.status == UzumTransaction.STATUS_REVERSED:
            raise UzumError(ALREADY_CANCELLED)
        if tx.status == UzumTransaction.STATUS_FAILED:
            raise UzumError(CANNOT_CANCEL)

        if tx.status == UzumTransaction.STATUS_CONFIRMED:
            wallet = get_or_create_wallet(pending.organization)
            try:
                wallet.withdraw(pending.amount, description=f'Возврат Uzum Bank #{pending.id}')
            except ValueError:
                raise UzumError(CANNOT_CANCEL)  # the money is already spent

        tx.status = UzumTransaction.STATUS_REVERSED
        tx.reversed_at = timezone.now()
        tx.save(update_fields=['status', 'reversed_at', 'updated_at'])
        logger.info('Uzum reversed: org=%s trans=%s', pending.organization.name, trans_id)

    return {
        'serviceId': service_id, 'transId': trans_id, 'status': 'REVERSED',
        'reverseTime': _ms(tx.reversed_at), 'data': _data(pending), 'amount': tx.amount,
    }


def _status(body, service_id):
    trans_id = str(body['transId'])
    tx = UzumTransaction.objects.select_related('pending__organization').filter(trans_id=trans_id).first()
    if tx is None:
        raise UzumError(TRANS_NOT_FOUND)
    _expire_if_needed(tx)

    if tx.status == UzumTransaction.STATUS_FAILED:
        raise UzumError(TRANS_CANCELLED)

    return {
        'serviceId': service_id, 'transId': trans_id,
        'status': tx.status.upper(),  # CREATED | CONFIRMED | REVERSED
        'transTime': _ms(tx.created_at),
        'confirmTime': _ms(tx.confirmed_at) if tx.confirmed_at else None,
        'reverseTime': _ms(tx.reversed_at) if tx.reversed_at else None,
        'data': _data(tx.pending), 'amount': tx.amount,
    }


HANDLERS = {'check': _check, 'create': _create, 'confirm': _confirm, 'reverse': _reverse, 'status': _status}
REQUIRED = {
    'check': ('serviceId', 'timestamp', 'params'),
    'create': ('serviceId', 'timestamp', 'transId', 'params', 'amount'),
    'confirm': ('serviceId', 'timestamp', 'transId'),
    'reverse': ('serviceId', 'timestamp', 'transId'),
    'status': ('serviceId', 'timestamp', 'transId'),
}


@csrf_exempt
def webhook(request, op):
    if request.method != 'POST':
        return _fail(op, BAD_METHOD)
    if not _authorized(request):
        return _fail(op, ACCESS_DENIED)

    try:
        body = json.loads(request.body.decode('utf-8'))
        if not isinstance(body, dict):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return _fail(op, BAD_JSON)

    logger.info('Uzum %s received: %s', op, body)
    trans_id = str(body['transId']) if body.get('transId') else None

    for field in REQUIRED[op]:
        if body.get(field) in (None, '') or (field == 'params' and not isinstance(body[field], dict)):
            return _fail(op, MISSING_PARAMS, trans_id=trans_id)

    try:
        service_id = int(body['serviceId'])
    except (TypeError, ValueError):
        return _fail(op, BAD_SERVICE, trans_id=trans_id)
    if op in ('check', 'create') and service_id != settings.UZUM_SERVICE_ID:
        return _fail(op, BAD_SERVICE, trans_id=trans_id)

    try:
        result = HANDLERS[op](body, service_id)
        if result is None:  # /confirm of an expired transaction
            raise UzumError(TRANS_CANCELLED)
        return JsonResponse(result)
    except UzumError as e:
        return _fail(op, e.code, service_id=service_id, trans_id=trans_id)
    except Exception:
        logger.exception('Uzum %s failed', op)
        return _fail(op, INTERNAL, service_id=service_id, trans_id=trans_id)
