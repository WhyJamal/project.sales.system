from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from organizations.models import Organization
from payments.models import PendingPayment


class Command(BaseCommand):
    help = "Create (or reset) a wallet top-up payment with a fixed number, e.g. the test order_id Uzum Bank uses for testing."

    def add_arguments(self, parser):
        parser.add_argument('--id', type=int, required=True, help='payment number (the order_id Uzum will send)')
        parser.add_argument('--amount', type=int, required=True, help='amount in UZS (Uzum sends it in tiyin: x100)')
        parser.add_argument('--inn', help="organization INN (default: the first organization)")

    def handle(self, *args, **o):
        org = Organization.objects.filter(inn=o['inn']).first() if o['inn'] else Organization.objects.order_by('id').first()
        if org is None:
            raise CommandError('Organization not found')
        p, created = PendingPayment.objects.update_or_create(
            id=o['id'],
            defaults={'organization': org, 'amount': Decimal(o['amount']), 'wallet_topup': True,
                      'plan': None, 'product': None},
        )
        self.stdout.write(self.style.SUCCESS(
            f"{'Created' if created else 'Updated'} payment #{p.id}: {p.amount} UZS for {org.name} ({o['amount'] * 100} tiyin)"))
