from django.core.management.base import BaseCommand, CommandError

from core.models import Campaign, Keyword, KeywordGroup, SearchResult, YouTubeApiKey


MODEL_MAP = {
    "campaign": Campaign,
    "keyword": Keyword,
    "keywordgroup": KeywordGroup,
    "searchresult": SearchResult,
    "youtubeapikey": YouTubeApiKey,
}


class Command(BaseCommand):
    help = "Report company null coverage for tenantized models and optionally fail when nulls remain."

    def add_arguments(self, parser):
        parser.add_argument(
            "--models",
            default="campaign,keyword,keywordgroup,searchresult,youtubeapikey",
            help="Comma-separated model keys to check.",
        )
        parser.add_argument(
            "--fail-on-null",
            action="store_true",
            help="Exit with error if any checked model still has rows with company IS NULL.",
        )

    def handle(self, *args, **options):
        model_keys = [m.strip().lower() for m in options["models"].split(",") if m.strip()]
        invalid = [m for m in model_keys if m not in MODEL_MAP]
        if invalid:
            raise CommandError(f"Invalid model keys: {', '.join(invalid)}")

        has_nulls = False
        for model_key in model_keys:
            model = MODEL_MAP[model_key]
            total = model.objects.count()
            null_count = model.objects.filter(company__isnull=True).count()
            non_null = total - null_count
            self.stdout.write(
                f"[{model.__name__}] total={total} with_company={non_null} null_company={null_count}"
            )
            if null_count > 0:
                has_nulls = True

        if options["fail_on_null"] and has_nulls:
            raise CommandError("Backfill incomplete: one or more models still have rows with company IS NULL.")
