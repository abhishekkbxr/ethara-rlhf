from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0057_searchresult_sr_company_idx"),
    ]

    operations = [
        migrations.DeleteModel(
            name="CompanySignupRequest",
        ),
    ]
