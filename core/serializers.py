"""Djoser serializers (API signup at /auth/users/). The DJOSER setting pointed
at this module but it did not exist, so the API signup crashed."""
from django.core.exceptions import ValidationError as DjangoValidationError
from djoser.serializers import UserCreateSerializer as BaseUserCreateSerializer
from djoser.serializers import UserSerializer as BaseUserSerializer
from rest_framework import serializers

from .email_validation import validate_deliverable_email


class UserCreateSerializer(BaseUserCreateSerializer):
    email = serializers.EmailField(required=True)

    class Meta(BaseUserCreateSerializer.Meta):
        fields = ('id', 'username', 'email', 'password')

    def validate_email(self, value):
        value = value.strip().lower()
        if self.Meta.model.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        try:
            validate_deliverable_email(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        return value


class UserSerializer(BaseUserSerializer):
    class Meta(BaseUserSerializer.Meta):
        fields = ('id', 'username', 'email')
        read_only_fields = ('email',)
