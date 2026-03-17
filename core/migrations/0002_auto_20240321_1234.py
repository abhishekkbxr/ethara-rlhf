from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def migrate_payment_data(apps, schema_editor):
    """Migrate existing payment data from Deal to Payment model."""
    Deal = apps.get_model('core', 'Deal')
    Payment = apps.get_model('core', 'Payment')
    
    for deal in Deal.objects.all():
        if deal.amount and deal.currency:
            Payment.objects.create(
                deal=deal,
                payment_type='guaranteed',
                amount=deal.amount,
                currency=deal.currency,
                status='pending',
                due_date=deal.payment_date,
                created_at=deal.created_at,
                updated_at=deal.updated_at
            )


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0001_initial'),
    ]

    operations = [
        # Create Payment model
        migrations.CreateModel(
            name='Payment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('payment_type', models.CharField(choices=[('guaranteed', 'Guaranteed'), ('slab', 'Slab'), ('affiliate', 'Affiliate Commission')], max_length=20)),
                ('amount', models.DecimalField(decimal_places=2, max_digits=10)),
                ('currency', models.CharField(max_length=3)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('paid', 'Paid'), ('overdue', 'Overdue'), ('cancelled', 'Cancelled')], max_length=20)),
                ('due_date', models.DateField(null=True)),
                ('paid_date', models.DateField(null=True)),
                ('payment_reference', models.CharField(blank=True, max_length=100)),
                ('payment_method', models.CharField(blank=True, max_length=50)),
                ('notes', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('deal', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='payments', to='core.deal')),
            ],
        ),
        
        # Add new fields to Deal model
        migrations.AddField(
            model_name='deal',
            name='deal_type',
            field=models.CharField(choices=[('fixed', 'Fixed'), ('slab', 'Slab'), ('fixed_affiliate', 'Fixed + Affiliate Commission'), ('slab_affiliate', 'Slab + Affiliate Commission')], default='fixed', max_length=20),
        ),
        migrations.AddField(
            model_name='deal',
            name='guaranteed_amount',
            field=models.DecimalField(decimal_places=2, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name='deal',
            name='slab_structure',
            field=models.JSONField(null=True),
        ),
        migrations.AddField(
            model_name='deal',
            name='affiliate_commission',
            field=models.DecimalField(decimal_places=2, max_digits=5, null=True),
        ),
        
        # Migrate existing payment data
        migrations.RunPython(migrate_payment_data),
        
        # Remove old payment fields from Deal model
        migrations.RemoveField(
            model_name='deal',
            name='amount',
        ),
        migrations.RemoveField(
            model_name='deal',
            name='currency',
        ),
        migrations.RemoveField(
            model_name='deal',
            name='payment_date',
        ),
    ] 