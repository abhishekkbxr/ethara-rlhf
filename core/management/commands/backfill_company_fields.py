from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.company_context import get_or_create_clipwise_company
from core.models import Campaign, Company, Keyword, KeywordGroup, SearchResult, YouTubeApiKey


MODEL_MAP = {
    "campaign": Campaign,
    "keyword": Keyword,
    "keywordgroup": KeywordGroup,
    "searchresult": SearchResult,
    "youtubeapikey": YouTubeApiKey,
}


class Command(BaseCommand):
    help = "Backfill null company fields in batches for tenantized models."

    def add_arguments(self, parser):
        parser.add_argument(
            "--company-slug",
            default="clipwise",
            help="Company slug to assign to rows with null company (default: clipwise).",
        )
        parser.add_argument(
            "--models",
            default="campaign,keyword,keywordgroup,searchresult,youtubeapikey",
            help="Comma-separated model keys to backfill.",
        )
        parser.add_argument("--batch-size", type=int, default=5000)
        parser.add_argument("--start-id", type=int, default=0)
        parser.add_argument(
            "--max-batches",
            type=int,
            default=0,
            help="Optional batch cap for controlled runs. 0 means no cap.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only report rows that would be updated.",
        )

    def handle(self, *args, **options):
        company_slug = options["company_slug"].strip()
        if company_slug == "clipwise":
            company = get_or_create_clipwise_company()
        else:
            company = Company.objects.filter(slug=company_slug, is_active=True).first()
            if not company:
                raise CommandError(f"Active company not found for slug '{company_slug}'")

        model_keys = [m.strip().lower() for m in options["models"].split(",") if m.strip()]
        invalid = [m for m in model_keys if m not in MODEL_MAP]
        if invalid:
            raise CommandError(f"Invalid model keys: {', '.join(invalid)}")

        for model_key in model_keys:
            model = MODEL_MAP[model_key]
            self._backfill_model(
                model=model,
                company=company,
                batch_size=options["batch_size"],
                start_id=options["start_id"],
                max_batches=options["max_batches"],
                dry_run=options["dry_run"],
            )

    def _backfill_model(self, model, company, batch_size, start_id, max_batches, dry_run):
        model_label = model.__name__
        last_id = start_id
        batches = 0
        total_updated = 0

        self.stdout.write(
            self.style.NOTICE(
                f"[{model_label}] Starting backfill from id>{last_id}, batch_size={batch_size}, dry_run={dry_run}"
            )
        )

        while True:
            batch_ids = list(
                model.objects.filter(company__isnull=True, pk__gt=last_id)
                .order_by("pk")
                .values_list("pk", flat=True)[:batch_size]
            )

            if not batch_ids:
                break

            last_id = batch_ids[-1]
            if dry_run:
                updated = len(batch_ids)
            else:
                with transaction.atomic():
                    updated = model.objects.filter(pk__in=batch_ids, company__isnull=True).update(company=company)

            total_updated += updated
            batches += 1
            self.stdout.write(
                f"[{model_label}] batch={batches} updated={updated} total={total_updated} next_start_id={last_id}"
            )

            if max_batches and batches >= max_batches:
                self.stdout.write(self.style.WARNING(f"[{model_label}] stopped at max_batches={max_batches}"))
                break

        self.stdout.write(self.style.SUCCESS(f"[{model_label}] completed: total_updated={total_updated}"))
