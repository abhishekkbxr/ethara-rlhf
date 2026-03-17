from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0050_add_searchresult_indexes'),
    ]

    operations = [
        migrations.AddField(
            model_name='youtubeapikey',
            name='meta',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
