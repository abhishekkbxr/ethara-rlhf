from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0055_searchresult_company_channel_uniqueness"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="searchresult",
            index=models.Index(
                fields=["company", "-updated_at", "-id"],
                name="sr_company_upd_id_idx",
            ),
        ),
        AddIndexConcurrently(
            model_name="searchresult",
            index=models.Index(
                fields=["company", "data_refreshed_at", "id"],
                name="sr_company_refresh_idx",
            ),
        ),
    ]
