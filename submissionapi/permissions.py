from django.core.exceptions import ObjectDoesNotExist
from rest_framework import permissions

from accounts.models import DEQARProfile, get_allowed_agencies
from reports.models import ReportFile


class HasSubmissionRights(permissions.BasePermission):
    """
    Only allow users who may submit for at least one agency.
    """
    message = "You do not have permission to submit data to DEQAR."

    def has_permission(self, request, view):
        return get_allowed_agencies(request.user).exists()


class CanSubmitToAgency(permissions.BasePermission):
    """
    Object-level permission to only allow users who are allowed to submit for a particular agency.
    """

    def has_permission(self, request, view):
        try:
            deqar_profile = DEQARProfile.objects.get(user=request.user)
        except ObjectDoesNotExist:
            return False

        try:
            report_file = ReportFile.objects.get(pk=view.kwargs['pk'])
            return deqar_profile.submitting_agency.agency_allowed(report_file.report.agency)
        except ObjectDoesNotExist:
            return False
