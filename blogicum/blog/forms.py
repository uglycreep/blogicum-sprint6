from django import forms
from django.db.models import Q
from django.utils import timezone

from .models import Category, Comment, Location, Post, User


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = (
            'title', 'text', 'pub_date', 'image', 'location', 'category',
            'is_published',
        )
        help_texts = {
            'is_published': 'Снимите галочку, чтобы сохранить черновик.',
        }
        widgets = {
            'pub_date': forms.DateTimeInput(
                format='%Y-%m-%dT%H:%M',
                attrs={'type': 'datetime-local'},
            ),
        }

    opened_at = forms.DateTimeField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        post = self.instance
        if not post.pk:
            now = timezone.localtime().replace(second=0, microsecond=0)
            self.initial.setdefault('pub_date', now)
            self.initial['opened_at'] = now

        # у старой записи можно оставить ранее выбранную категорию и место
        self.fields['category'].queryset = Category.objects.filter(
            Q(is_published=True) | Q(pk=post.category_id)
        )
        self.fields['location'].queryset = Location.objects.filter(
            Q(is_published=True) | Q(pk=post.location_id)
        )

    def clean(self):
        data = super().clean()
        opened_at = data.pop('opened_at', None)
        date = data.get('pub_date')
        if date is None:
            return data

        old = self.instance.pub_date
        now = timezone.now()
        minute = date.replace(second=0, microsecond=0)
        if old and minute == old.replace(second=0, microsecond=0):
            # браузер показывает только минуты, сохраняем исходные секунды
            data['pub_date'] = old
        elif not self.instance.pk and date == opened_at and date <= now:
            # пока автор писал текст, время открытия формы уже прошло
            data['pub_date'] = now
        return data


class AdminPostForm(PostForm):
    class Meta(PostForm.Meta):
        fields = '__all__'
        widgets = {}  # в админке дата и время вводятся отдельно


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ('text',)
        widgets = {'text': forms.Textarea(attrs={'rows': 3})}


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'username', 'email')
