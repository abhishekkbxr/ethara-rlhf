import factory
from django.contrib.auth.models import User

from core.models import Campaign, Company, CompanyMembership, KeywordGroup


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda o: f"{o.username}@example.com")
    is_active = True
    is_staff = False
    is_superuser = False
    @factory.post_generation
    def set_password(self, create, extracted, **kwargs):
        password = extracted or "pass1234"
        self.set_password(password)
        if create:
            self.save(update_fields=["password"])


class CompanyFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Company

    name = factory.Sequence(lambda n: f"Company {n}")
    slug = factory.Sequence(lambda n: f"company-{n}")
    status = Company.STATUS_PENDING
    is_active = True
    created_by = factory.SubFactory(UserFactory)


class CompanyMembershipFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CompanyMembership

    company = factory.SubFactory(CompanyFactory)
    user = factory.SubFactory(UserFactory)
    role = CompanyMembership.ROLE_MEMBER
    is_active = True


class CampaignFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Campaign

    name = factory.Sequence(lambda n: f"Campaign {n}")
    description = factory.Faker("sentence")
    instantly_campaign_id = factory.Sequence(lambda n: f"inst-{n}")
    owner = factory.SubFactory(UserFactory)
    company = factory.SubFactory(CompanyFactory)
class KeywordGroupFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = KeywordGroup

    name = factory.Sequence(lambda n: f"Group {n}")
    description = factory.Faker("sentence")
    owner = factory.SubFactory(UserFactory)
    company = factory.SubFactory(CompanyFactory)
