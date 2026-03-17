from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0049_settings_platform_alter_settings_unique_together'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='searchresult',
            index=models.Index(fields=['updated_at'], name='searchresult_updated_at_idx'),
        ),
        migrations.AddIndex(
            model_name='searchresult',
            index=models.Index(
                fields=['is_eligible', 'channel_language', 'median_views'],
                name='searchresult_filter_idx',
            ),
        ),
        migrations.AddIndex(
            model_name='searchresult',
            index=models.Index(fields=['subscriber_count'], name='searchresult_subscriber_idx'),
        ),
    ]
