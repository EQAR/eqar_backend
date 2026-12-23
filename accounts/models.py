from django.contrib.auth.models import User
from django.db import models

from agencies.models import Agency


class DEQARProfile(models.Model):
    """
    Links a user to the agency they submit for. Optional: a user without a profile has no submission rights.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    submitting_agency = models.ForeignKey('agencies.SubmittingAgency', on_delete=models.CASCADE)

    def __str__(self):
        return str(self.user)

    class Meta:
        ordering = [ 'user__username' ]


def get_submitting_agency(user):
    """
    The user's submitting agency, or None if the user has no DEQARProfile.
    """
    profile = getattr(user, 'deqarprofile', None)
    return profile.submitting_agency if profile else None


def get_allowed_agencies(user):
    """
    Agencies the user may currently submit for - none if the user has no DEQARProfile.
    """
    submitting_agency = get_submitting_agency(user)
    return submitting_agency.allowed_agencies() if submitting_agency else Agency.objects.none()
