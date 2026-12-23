from django.core.exceptions import ObjectDoesNotExist
from rest_framework import permissions
from rest_framework.generics import get_object_or_404

from accounts.models import get_allowed_agencies
from reports.models import Report


class CanEditReport(permissions.BasePermission):
    """
    Object-level permission to only allow users to who are able to submit for an agency.
    """

    def has_permission(self, request, view):
        if not request.user.is_anonymous:
            if request.method == 'GET':
                return True
            else:
                try:
                    report = get_object_or_404(Report, pk=view.kwargs['pk'])
                    return get_allowed_agencies(request.user).filter(pk=report.agency_id).exists()
                except ObjectDoesNotExist:
                    return False
        else:
            return False


class CanAccessAgency(permissions.BasePermission):
    """
    Object-level permission to only allow agencies to edit the appropriate data.
    """

    def has_permission(self, request, view):
        if not request.user.is_anonymous:
            return get_allowed_agencies(request.user).filter(pk=view.kwargs.get('pk', 0)).exists()
        else:
            return False


class CanOperateFromDEQAROnly(permissions.BasePermission):
    """
    Object-level permission to only allow requests from deqar.eu
    """

    def has_permission(self, request, view):
        pass