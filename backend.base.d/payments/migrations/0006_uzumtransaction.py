import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('payments', '0005_invoicetopup_invoiceevent'),
    ]

    operations = [
        migrations.CreateModel(
            name='UzumTransaction',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('trans_id', models.CharField(max_length=64, unique=True)),
                ('service_id', models.BigIntegerField()),
                ('amount', models.BigIntegerField()),
                ('status', models.CharField(choices=[('created', 'Created'), ('confirmed', 'Confirmed'), ('reversed', 'Reversed'), ('failed', 'Failed')], db_index=True, default='created', max_length=20)),
                ('payment_source', models.CharField(blank=True, max_length=40)),
                ('phone', models.CharField(blank=True, max_length=20)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('confirmed_at', models.DateTimeField(blank=True, null=True)),
                ('reversed_at', models.DateTimeField(blank=True, null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('pending', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='uzum_transactions', to='payments.pendingpayment')),
            ],
            options={
                'verbose_name': 'Uzum Transaction',
                'verbose_name_plural': 'Uzum Transactions',
                'ordering': ['-created_at'],
            },
        ),
    ]
