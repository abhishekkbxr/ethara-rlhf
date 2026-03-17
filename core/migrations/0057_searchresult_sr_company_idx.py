from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0056_add_searchresult_company_ordering_indexes"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="searchresult",
            index=models.Index(
                fields=["company"],
                name="sr_company_idx",
            ),
        ),
    ]
