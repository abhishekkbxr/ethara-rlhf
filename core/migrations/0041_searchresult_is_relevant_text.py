from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ('core', '0040_alter_campaignchannel_stage'),
    ]

    operations = [
        migrations.AddField(
            model_name='searchresult',
            name='is_relevant_text',
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        # Removed migrations.RunPython(populate_is_relevant_text)
    ]