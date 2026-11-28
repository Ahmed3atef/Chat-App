from django.forms import ModelForm
from django import forms
from django.contrib.auth import get_user_model
from . import models

User = get_user_model()

class ProfileForm(ModelForm):
    class Meta:
        model = models.Profile
        fields = ['image', 'displayname', 'info']
        widgets = {
            'image': forms.FileInput(),
            'displayname': forms.TextInput(attrs={'placeholder': 'Add display name'}),
            'info': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Add information'})
        }


class EmailForm(ModelForm):
    email = forms.EmailField(required=True)

    def clean_email(self):
        from core.email_validation import validate_deliverable_email
        email = self.cleaned_data['email'].strip().lower()
        validate_deliverable_email(email)
        return email

    class Meta:
        model = User
        fields = ['email']


class UsernameForm(ModelForm):
    class Meta:
        model = User
        fields = ['username']
