import logging

from allauth.account.adapter import DefaultAccountAdapter
from django.contrib import messages

from .email_validation import validate_deliverable_email

logger = logging.getLogger(__name__)


class AccountAdapter(DefaultAccountAdapter):
    """- Reject email domains that can't receive mail (signup, email change).
    - Don't let a mail problem (SMTP not configured, provider down, wrong
      password) turn signup, login or email change into a 500 error."""

    def clean_email(self, email):
        email = super().clean_email(email)
        validate_deliverable_email(email)
        return email

    def send_mail(self, template_prefix, email, context):
        try:
            super().send_mail(template_prefix, email, context)
        except Exception:
            logger.exception('Could not send "%s" email to %s', template_prefix, email)
            request = context.get('request') or getattr(self, 'request', None)
            if request is not None:
                messages.warning(
                    request,
                    "We couldn't send the email right now. You can retry from your settings later.")
