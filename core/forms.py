from django import forms
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email # Import validate_email
# Use absolute import from the app name 'core'
from core.services.youtube_service import validate_api_key
from allauth.account.forms import LoginForm # Import allauth LoginForm

from .models import (
    Settings, Campaign, CampaignChannel, Deal, VideoDelivery,
    WhitelistedUser, YouTubeApiKey, SearchResult,
    Keyword, KeywordGroup, Payment # Added Payment model
)


class SearchForm(forms.Form):
    """Form for YouTube channel search."""
    LANGUAGE_REGION_MAPPING = {
        'en': [
            ('', 'None'),
            ('US', 'United States'),
            ('CA', 'Canada'),
            ('GB', 'United Kingdom'),
            ('AU', 'Australia')
        ],
        'es': [
            ('', 'None'),
            ('MX', 'Mexico'),
            ('ES', 'Spain'),
            ('AR', 'Argentina'),
            ('CL', 'Chile'),
            ('CO', 'Colombia'),
            ('PE', 'Peru'),
            ('EC', 'Ecuador'),
            ('VE', 'Venezuela')
        ],
        'fr': [
            ('', 'None'),
            ('FR', 'France'),
            ('CA', 'Canada - Quebec'),
            ('BE', 'Belgium'),
            ('CH', 'Switzerland')
        ],
        'de': [
            ('', 'None'),
            ('DE', 'Germany'),
            ('AT', 'Austria'),
            ('CH', 'Switzerland')
        ],
        'pt': [
            ('', 'None'),
            ('BR', 'Brazil'),
            ('PT', 'Portugal'),
            ('AO', 'Angola'),
            ('MZ', 'Mozambique')
        ],
        'ta': [
            ('', 'None'),
            ('IN', 'India')
        ],
        'te': [
            ('', 'None'),
            ('IN', 'India')
        ],
        'ml': [
            ('', 'None'),
            ('IN', 'India')
        ],
        'kn': [
            ('', 'None'),
            ('IN', 'India')
        ]
    }

    DEFAULT_REGION_CHOICES = [
        ('', 'All Regions'),
        ('US', 'United States'),
        ('GB', 'United Kingdom'),
        ('CA', 'Canada'),
        ('AU', 'Australia'),
        ('IN', 'India'),
        ('DE', 'Germany'),
        ('FR', 'France'),
        ('ES', 'Spain'),
        ('IT', 'Italy'),
        ('JP', 'Japan'),
        ('BR', 'Brazil'),
        ('MX', 'Mexico'),
        ('RU', 'Russia'),
        ('KR', 'South Korea'),
        ('PH', 'Philippines'),
        ('AR', 'Argentina'),
        ('CL', 'Chile'),
        ('CO', 'Colombia'),
        ('PE', 'Peru'),
        ('EC', 'Ecuador'),
        ('VE', 'Venezuela'),
        ('NL', 'Netherlands'),
        ('BE', 'Belgium'),
        ('CH', 'Switzerland'),
        ('AT', 'Austria'),
        ('PL', 'Poland'),
        ('SE', 'Sweden'),
        ('PT', 'Portugal'),
        ('AO', 'Angola'),
        ('MZ', 'Mozambique')
    ]
    
    LANGUAGE_CHOICES = [
        ('', 'All Languages'),
        ('en', 'English'),
        ('es', 'Spanish'),
        ('fr', 'French'),
        ('de', 'German'),
        ('it', 'Italian'),
        ('pt', 'Portuguese'),
        ('ru', 'Russian'),
        ('ja', 'Japanese'),
        ('ko', 'Korean'),
        ('hi', 'Hindi'),
        ('ta', 'Tamil'),
        ('te', 'Telugu'),
        ('ml', 'Malayalam'),
        ('kn', 'Kannada'),
        ('ar', 'Arabic'),
    ]
    
    DAYS_CHOICES = [
        (30, 'Last 30 days'),
        (60, 'Last 60 days'),
        (90, 'Last 90 days'),
        (180, 'Last 6 months'),
        (365, 'Last year'),
    ]
    
    # Keep the constant for backward compatibility
    MAX_RESULTS_CHOICES = [
        (50, '50 results'),
        (100, '100 results'),
        (200, '200 results'),
        (500, '500 results'),
    ]
    
    # Add platform choices
    PLATFORM_CHOICES = [
        ('youtube', 'YouTube'),
        ('tiktok', 'TikTok'),
    ]
    
    # Add platform field
    platform = forms.ChoiceField(
        choices=PLATFORM_CHOICES,
        required=True,
        initial='youtube',
        widget=forms.Select(attrs={
            'class': 'form-select',
            'id': 'platform'
        })
    )
    
    keyword = forms.CharField(
        max_length=255,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter search keyword'})
    )
    
    region = forms.MultipleChoiceField(
        choices=DEFAULT_REGION_CHOICES,
        required=False,
        widget=forms.SelectMultiple(attrs={
            'class': 'form-select h-[120px]',
            'data-placeholder': 'Select regions...'
        })
    )
    
    language = forms.ChoiceField(
        choices=LANGUAGE_CHOICES,
        required=False,
        widget=forms.Select(attrs={
            'class': 'form-select',
            'data-placeholder': 'Select language...'
        })
    )
    
    days_before = forms.MultipleChoiceField(
        choices=DAYS_CHOICES,
        required=True,
        initial=['90'],
        widget=forms.SelectMultiple(attrs={
            'class': 'form-select h-[120px]',
            'data-placeholder': 'Select days...'
        })
    )
    
    max_results = forms.IntegerField(
        required=True,
        initial=50,
        min_value=1,
        max_value=500,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '500'})
    )
    
    def clean_days_before(self):
        """Convert days_before to integer, handling multiple values."""
        days = self.cleaned_data['days_before']
        
        # Handle case where field is technically submitted but empty
        if days == [] and 'days_before' in self.data:
            return [90]
            
        if not days:
            raise forms.ValidationError("This field is required.")
            
        if isinstance(days, list):
            return [int(d) for d in days]
        return [int(days)]
    
    def clean_max_results(self):
        """Convert max_results to integer."""
        return int(self.cleaned_data['max_results'])


class ChannelFilterForm(forms.Form):
    """Form for filtering channels."""
    keyword = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Search by keyword, channel name, or ID'})
    )
    
    min_subscribers = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Min subscribers'})
    )
    
    max_subscribers = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Max subscribers'})
    )
    
    min_views = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Min views'})
    )
    
    max_views = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Max views'})
    )
    
    is_eligible = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    
    RELEVANCE_CHOICES = [
        ('', 'All'),
        ('relevant', 'Relevant Only'),
        ('not_relevant', 'Not Relevant Only'),
        ('not_evaluated', 'Not Evaluated Only')
    ]
    
    is_relevant = forms.ChoiceField(
        choices=RELEVANCE_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )

    IS_RELEVANT_TEXT_CHOICES = [
        ('', 'All Statuses'),
        ('Relevant', 'Relevant'),
        ('Not relevant', 'Not relevant'),
        ('Not specified', 'Not specified'),
        ('Relevant verified', 'Relevant verified'),
        ('Not relevant verified', 'Not relevant verified'),
    ]

    is_relevent_text = forms.ChoiceField(
        choices=IS_RELEVANT_TEXT_CHOICES,
        required=False,
        label='Relevance Status',
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    
    has_email = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    
    LANGUAGE_CHOICES = [
        ('en', 'English'),
        ('es', 'Spanish'),
        ('fr', 'French'),
        ('de', 'German'),
        ('it', 'Italian'),
        ('pt', 'Portuguese'),
        ('ru', 'Russian'),
        ('ja', 'Japanese'),
        ('ko', 'Korean'),
        ('hi', 'Hindi'),
        ('ta', 'Tamil'),
        ('te', 'Telugu'),
        ('ml', 'Malayalam'),
        ('kn', 'Kannada'),
        ('ar', 'Arabic'),
    ]

    REGION_LANGUAGE_MAPPING = {
        'US': ['en', 'es'],
        'GB': ['en'],
        'CA': ['en', 'fr'],
        'AU': ['en'],
        'IN': ['en', 'hi', 'ta', 'te', 'ml', 'kn'],
        'DE': ['de'],
        'FR': ['fr'],
        'ES': ['es'],
        'IT': ['it'],
        'JP': ['ja'],
        'BR': ['pt'],
        'MX': ['es'],
        'RU': ['ru'],
        'KR': ['ko'],
    }
    
    language = forms.MultipleChoiceField(
        choices=LANGUAGE_CHOICES,
        required=False,
        widget=forms.SelectMultiple(attrs={
            'class': 'form-select',
            'data-placeholder': 'Select languages...'
        })
    )
    
    COUNTRY_CHOICES = [
        ('', 'All Countries'),
        ('US', 'United States'),
        ('GB', 'United Kingdom'),
        ('CA', 'Canada'),
        ('AU', 'Australia'),
        ('IN', 'India'),
        ('DE', 'Germany'),
        ('FR', 'France'),
        ('ES', 'Spain'),
        ('IT', 'Italy'),
        ('JP', 'Japan'),
        ('BR', 'Brazil'),
        ('MX', 'Mexico'),
        ('RU', 'Russia'),
        ('KR', 'South Korea'),
    ]
    
    country = forms.ChoiceField(
        choices=COUNTRY_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    
    campaign = forms.ModelChoiceField(
        queryset=Campaign.objects.all(),
        required=False,
        empty_label="All Campaigns",
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    
    # Add platform filter
    PLATFORM_CHOICES = [
        ('', 'All Platforms'),
        ('youtube', 'YouTube'),
        ('tiktok', 'TikTok'),
    ]
    
    platform = forms.ChoiceField(
        choices=PLATFORM_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    
    def __init__(self, *args, **kwargs):
        """Initialize form with user-specific campaigns."""
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        
        if user:
            self.fields['campaign'].queryset = Campaign.objects.filter(owner=user)


class SettingsForm(forms.ModelForm):
    """Form for application settings."""
    class Meta:
        model = Settings
        fields = [
            'min_subscriber_count',
            'min_median_views',
            'min_comments_views_ratio',
            'min_videos_last_month',
            'banned_countries',
            'stats_months_lookback',
        ]
        widgets = {
            'min_subscriber_count': forms.NumberInput(attrs={'class': 'form-control'}),
            'min_median_views': forms.NumberInput(attrs={'class': 'form-control'}),
            'min_comments_views_ratio': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'min_videos_last_month': forms.NumberInput(attrs={'class': 'form-control'}),
            'banned_countries': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Enter comma-separated country codes, e.g., US,GB,CA'}),
            'stats_months_lookback': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 12}),
        }


class CampaignForm(forms.ModelForm):
    """Form for creating and editing campaigns."""
    owner = forms.ModelChoiceField(
        queryset=User.objects.filter(is_active=True),
        widget=forms.Select(attrs={'class': 'form-select'}),
        required=True
    )

    class Meta:
        model = Campaign
        fields = ['name', 'description', 'instantly_campaign_id', 'owner']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'instantly_campaign_id': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Optional'}),
        }

    #todo: This class defines __init__ twice; consolidate into a single initializer to avoid dead code.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['owner'].initial = self.instance.owner

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        
        self.fields['owner'] = forms.ModelChoiceField(
            queryset=User.objects.filter(is_active=True),
            required=True,
            widget=forms.Select(attrs={'class': 'form-select'}),
            initial=self.user
        )


class CampaignChannelForm(forms.ModelForm):
    """Form for updating campaign channel stage."""
    class Meta:
        model = CampaignChannel
        fields = ['stage', 'notes']
        widgets = {
            'stage': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }


class VideoDeliveryForm(forms.ModelForm):
    """Form for video delivery requirements."""
    class Meta:
        model = VideoDelivery
        fields = ['delivery_type', 'duration_seconds', 'talking_points', 'requirements', 'video_performance_remarks']
        widgets = {
            'delivery_type': forms.Select(attrs={'class': 'form-select'}),
            'duration_seconds': forms.NumberInput(attrs={'class': 'form-control', 'min': 10, 'max': 3600}),
            'talking_points': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'requirements': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'video_performance_remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }


class DealForm(forms.ModelForm):
    """Form for creating and editing deals."""
    class Meta:
        model = Deal
        fields = [
            'deal_type',
            'guaranteed_amount',
            'slab_structure',
            'affiliate_commission',
            'status',
            'deal_stage',
            'meta'
        ]
        widgets = {
            'deal_type': forms.Select(attrs={'class': 'form-select'}),
            'guaranteed_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'slab_structure': forms.Textarea(attrs={
                'class': 'form-control', 
                'rows': 3, 
                'placeholder': 'Enter JSON structure for slab-based deals'
            }),
            'affiliate_commission': forms.NumberInput(attrs={
                'class': 'form-control', 
                'step': '0.01',
                'placeholder': 'Enter affiliate commission percentage'
            }),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'deal_stage': forms.Select(attrs={'class': 'form-select'}),
            'meta': forms.Textarea(attrs={
                'class': 'form-control', 
                'rows': 3, 
                'placeholder': 'Additional JSON metadata'
            }),
        }
    
    def clean_meta(self):
        """Validate and convert meta field to JSON."""
        meta = self.cleaned_data.get('meta')
        if not meta:
            return {}
        
        if isinstance(meta, str):
            try:
                import json
                return json.loads(meta)
            except json.JSONDecodeError:
                raise forms.ValidationError("Meta field must be valid JSON")
        
        return meta

    def clean_slab_structure(self):
        """Validate and convert slab structure to JSON."""
        slab = self.cleaned_data.get('slab_structure')
        if not slab:
            return None
        
        if isinstance(slab, str):
            try:
                import json
                return json.loads(slab)
            except json.JSONDecodeError:
                raise forms.ValidationError("Slab structure must be valid JSON")
        
        return slab


class PaymentForm(forms.ModelForm):
    """Form for creating and editing payments."""
    class Meta:
        model = Payment
        fields = [
            'payment_type',
            'amount',
            'currency',
            'status',
            'paid_date',
            'payment_reference',
            'payment_method',
            'notes',
            'extra_paid_amount',
            'extra_amount_paid_date',
            'extra_payment_remarks'
        ]
        widgets = {
            'payment_type': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'currency': forms.TextInput(attrs={'class': 'form-control', 'maxlength': 3}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'paid_date': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}),
            'payment_reference': forms.TextInput(attrs={'class': 'form-control'}),
            'payment_method': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'extra_paid_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'extra_amount_paid_date': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}),
            'extra_payment_remarks': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }


class WhitelistedUserForm(forms.ModelForm):
    """Form for creating and editing whitelisted users."""
    class Meta:
        model = WhitelistedUser
        fields = ['email', 'is_active']
        widgets = {
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class YouTubeApiKeyForm(forms.ModelForm):
    """Form for creating and editing YouTube API keys."""
    LANGUAGE_CHOICES = [
        ('en', 'English'),
        ('es', 'Spanish'),
        ('fr', 'French'),
        ('de', 'German'),
        ('it', 'Italian'),
        ('pt', 'Portuguese'),
        ('ru', 'Russian'),
        ('ja', 'Japanese'),
        ('ko', 'Korean'),
        ('hi', 'Hindi'),
        ('ta', 'Tamil'),
        ('te', 'Telugu'),
        ('ml', 'Malayalam'),
        ('kn', 'Kannada'),
        ('ar', 'Arabic'),
    ]

    # Removed identifier field definition

    class Meta:
        model = YouTubeApiKey
        # Remove 'identifier' from the fields list
        fields = ['key', 'language', 'is_active', 'is_available']
        widgets = {
            'key': forms.TextInput(attrs={'class': 'form-control'}),
            'language': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_available': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['language'].choices = self.LANGUAGE_CHOICES
        # Removed identifier field handling from __init__


    def clean_key(self):
        """Validate the YouTube API key before saving."""
        key = self.cleaned_data.get('key')
        
        if key:  # Only validate if key is provided
            is_valid, error_msg = validate_api_key(key)
            
            # Only raise validation error if key is fundamentally invalid
            # (not just quota exceeded)
            if not is_valid and "quota" not in error_msg.lower():
                raise ValidationError(
                    f"Invalid YouTube API key: {error_msg}. "
                    "Please check the key and try again."
                )
        
        return key


class EmailUpdateForm(forms.ModelForm):
    class Meta:
        model = SearchResult
        fields = ['channel_email']
        widgets = {
            'channel_email': forms.EmailInput(attrs={
                'class': 'form-control email-input', 
                'placeholder': 'Enter email address'
            })
        }

    def clean_channel_email(self):
        email = self.cleaned_data.get('channel_email')
        if email:
            validate_email(email)
        return email


class UploadForm(forms.Form):
    """Form for uploading channel data from CSV."""
    file = forms.FileField(
        label="CSV File",
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': '.csv',
            'id': 'fileInput',
            'required': True
        }),
        help_text="Upload a CSV file containing channel information"
    )
    
    refresh_data = forms.BooleanField(
        required=False,
        label="Refresh channel data from YouTube API",
        widget=forms.CheckboxInput(attrs={
            'class': 'form-check-input',
            'id': 'refreshData'
        }),
        help_text="If checked, will fetch fresh data for each channel from YouTube API. If unchecked, will only store the channel IDs."
    )

    def clean_file(self):
        """Validate the uploaded file is a CSV."""
        file = self.cleaned_data.get('file')
        if not file.name.endswith('.csv'):
            raise forms.ValidationError("File must be a CSV file")
        return file

# --- Authentication Forms ---

class CustomLoginForm(LoginForm):
    """
    Custom login form inheriting from allauth's LoginForm
    to remove the 'Remember Me' checkbox.
    """
    def __init__(self, *args, **kwargs):
        super(CustomLoginForm, self).__init__(*args, **kwargs)
        # Hide the 'remember' field (Remember Me checkbox) instead of deleting it
        if 'remember' in self.fields:
            self.fields['remember'].widget = forms.HiddenInput()


# --- Keyword Management Forms ---

class KeywordForm(forms.ModelForm):
    """Form for creating and editing Keywords."""
    # Use SelectMultiple for regions
    regions = forms.MultipleChoiceField(
        choices=SearchForm.DEFAULT_REGION_CHOICES, # Reuse choices from SearchForm
        required=False,
        widget=forms.SelectMultiple(attrs={
            'class': 'form-select h-[120px]', # Match styling
            'data-placeholder': 'Select regions...'
        })
    )
    language = forms.ChoiceField(
        choices=SearchForm.LANGUAGE_CHOICES, # Reuse choices
        required=True,
        initial='en',
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    days_before = forms.ChoiceField(
        choices=SearchForm.DAYS_CHOICES, # Reuse choices
        required=True,
        initial=90,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    max_results = forms.IntegerField(
        required=True,
        initial=50,
        min_value=1,
        max_value=500,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '500'})
    )

    class Meta:
        model = Keyword
        fields = [
            'phrase', 'group', 'use_case', 'status',
            'language', 'regions', 'max_results', 'days_before'
        ]
        widgets = {
            'phrase': forms.TextInput(attrs={'class': 'form-control'}),
            'group': forms.Select(attrs={'class': 'form-select'}),
            'use_case': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Optional use case description'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Populate group choices dynamically
        self.fields['group'].queryset = KeywordGroup.objects.all().order_by('name')
        self.fields['group'].required = False # Make group optional

    def clean_days_before(self):
        # Ensure days_before is stored as an integer
        return int(self.cleaned_data['days_before'])

    def clean_max_results(self):
        # Ensure max_results is stored as an integer
        return int(self.cleaned_data['max_results'])


class KeywordGroupForm(forms.ModelForm):
    """Form for creating and editing Keyword Groups."""
    class Meta:
        model = KeywordGroup
        fields = ['name', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }


class KeywordImportForm(forms.Form):
    """Form for uploading a CSV file of keywords."""
    csv_file = forms.FileField(
        label="CSV File",
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': '.csv',
            'required': True
        }),
        help_text="Upload a CSV file with columns: Usecase, Keyword Group, Keyword, Status, Language, Regions, Max Results, Days Before, Platform"
    )

    def clean_csv_file(self):
        """Validate the uploaded file is a CSV."""
        file = self.cleaned_data.get('csv_file')
        if file and not file.name.endswith('.csv'):
            raise forms.ValidationError("File must be a CSV file.")
        return file
