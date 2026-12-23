from django.contrib import admin
from django.contrib.auth.models import User
from rest_framework.authtoken.admin import TokenAdmin
from rest_framework.authtoken.models import Token

from accounts.models import DEQARProfile, get_submitting_agency
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from eqar_backend.admin import admin_site


class DEQARProfileInline(admin.StackedInline):
    model = DEQARProfile
    can_delete = False
    verbose_name_plural = 'DEQAR Profile'

    def get_formset(self, request, obj=None, **kwargs):
        kwargs['help_texts'] = {
            'submitting_agency': 'Leave empty for users without submission rights (Web API only).',
        }
        return super().get_formset(request, obj, **kwargs)


class UserAdmin(BaseUserAdmin):
    inlines = (DEQARProfileInline, )
    list_display = BaseUserAdmin.list_display + ('submitting_agency',)
    list_select_related = ('deqarprofile__submitting_agency__agency',)

    @admin.display(description='Submitting agency', empty_value='- none -')
    def submitting_agency(self, obj):
        return get_submitting_agency(obj)


# Re-register UserAdmin
admin_site.register(User, UserAdmin)
admin_site.register(Token, TokenAdmin)
