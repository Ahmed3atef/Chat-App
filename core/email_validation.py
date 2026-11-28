"""Reject email addresses whose domain cannot receive mail.

This catches typos and made-up domains ("user@gmial.con", "x@asdf-qwe.com")
and domains that explicitly publish "no mail" (a null MX record, like
example.com). It cannot prove the *mailbox* exists (gg@gg.com has a real mail
server), which is why accounts must also confirm their email address
(ACCOUNT_EMAIL_VERIFICATION = "mandatory").

If DNS itself is unavailable or slow, the address is accepted: a DNS hiccup
must never block signups.
"""
import logging

from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)

DNS_TIMEOUT_SECONDS = 4
MESSAGE = "This email domain can't receive email. Please check the address."


def domain_accepts_mail(domain):
    """True / False when DNS gives a clear answer, None when it can't tell."""
    try:
        import dns.exception
        import dns.resolver
    except ImportError:  # pragma: no cover
        return None

    resolver = dns.resolver.Resolver()
    resolver.lifetime = DNS_TIMEOUT_SECONDS
    try:
        answers = resolver.resolve(domain, 'MX')
        exchanges = [str(r.exchange).rstrip('.') for r in answers]
        # RFC 7505 "null MX": the domain says it accepts no mail.
        return any(exchanges)
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        # No MX record: mail falls back to the domain's address (A/AAAA).
        for rtype in ('A', 'AAAA'):
            try:
                resolver.resolve(domain, rtype)
                return True
            except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
                continue
            except dns.exception.DNSException:
                return None
        return False
    except dns.exception.DNSException as exc:  # timeout, no nameservers, ...
        logger.warning('Could not check email domain %s: %r', domain, exc)
        return None


def validate_deliverable_email(email):
    domain = (email or '').rsplit('@', 1)[-1].strip().lower()
    if domain and domain_accepts_mail(domain) is False:
        raise ValidationError(MESSAGE, code='undeliverable')
    return email
