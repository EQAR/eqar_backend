from djoser.views import UserViewSet as DjoserUserViewSet
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import MethodNotAllowed
from rest_framework.generics import CreateAPIView
from rest_framework.response import Response

# Create your views here.
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.status import HTTP_401_UNAUTHORIZED, HTTP_400_BAD_REQUEST
from accounts.serializers import ChangeEmailSerializer


class UserViewSet(DjoserUserViewSet):
    """
    djoser's user endpoints, without public registration: users are created in Django Admin only.
    """
    def create(self, request, *args, **kwargs):
        raise MethodNotAllowed(request.method)


class GetAuthToken(ObtainAuthToken):
    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data,
                                           context={'request': request})
        if serializer.is_valid():
            user = serializer.validated_data['user']
            token, created = Token.objects.get_or_create(user=user)
            return Response({
                'state': 'success',
                'token': token.key,
                'account': user.username
            })
        else:
            return Response({
                'state': 'error',
                'errorMessage': "Unable to log in with provided credentials."
            }, status=HTTP_401_UNAUTHORIZED)


class GetNewAuthToken(ObtainAuthToken):
    def post(self, request, *args, **kwargs):
        user = self.request.user
        Token.objects.filter(user=user).delete()
        token = Token.objects.get_or_create(user=user)
        return Response({
            'state': 'success',
            'token': token[0].key,
        })


class ChangeEmailView(CreateAPIView):
    serializer_class = ChangeEmailSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data)
        if serializer.is_valid():
            user = self.request.user
            user.email = serializer.validated_data['new_email']
            user.save()
            return Response({
                'email': user.email
            })
        else:
            return Response({
                'error': serializer.errors
            }, status=HTTP_400_BAD_REQUEST)
