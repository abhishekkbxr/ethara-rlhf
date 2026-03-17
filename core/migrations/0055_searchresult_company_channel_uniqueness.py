from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0054_companysignuprequest'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='searchresult',
            name='unique_channel_id',
        ),
        migrations.AddConstraint(
            model_name='searchresult',
            constraint=models.UniqueConstraint(
                condition=models.Q(company__isnull=True),
                fields=('channel_id',),
                name='unique_legacy_channel_id',
            ),
        ),
        migrations.AddConstraint(
            model_name='searchresult',
            constraint=models.UniqueConstraint(
                condition=models.Q(company__isnull=False),
                fields=('company', 'channel_id'),
                name='unique_company_channel_id',
            ),
        ),
    ]
