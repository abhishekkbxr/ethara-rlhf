# youtube_channel_finder/domain_verifier.py
from django import forms
from allauth.account.adapter import DefaultAccountAdapter

#todo: Replace single-domain restriction with company signup + admin approval workflow.
ALLOWED_DOMAIN = "clipwise.ai" # Define the allowed domain

class EmailDomainVerifier(DefaultAccountAdapter):

    def clean_email(self, email):
        """
        Validates that the email address belongs to the allowed domain.
        """
        email = super().clean_email(email) # Perform default cleaning first
        try:
            domain = email.split('@')[1]
            if domain.lower() != ALLOWED_DOMAIN:
                raise forms.ValidationError(f"Registration is only allowed for emails from the '{ALLOWED_DOMAIN}' domain.")
        except IndexError:
             # Handle cases where email might not have '@' after initial cleaning
             raise forms.ValidationError("Invalid email format.")
        return email

    # is_open_for_signup is not needed for this validation and can be removed
    # or left to inherit the default behavior (return True).
