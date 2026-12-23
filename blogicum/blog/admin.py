from hashlib import sha256
from uuid import uuid4

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, TextField
from django.db.models.functions import Cast
from django.shortcuts import redirect
from django.utils import timezone

from core.constants import POSTS_BY_PAGE
from .forms import AdminPostForm
from .models import (
    Category, Comment, Location, Post, User, publication_conditions,
)


def published_posts():
    return Post.objects.filter(publication_conditions())


class BlogAdminSite(admin.AdminSite):
    def get_log_entries(self, request):
        # в «Моих действиях» Django хранит заголовки даже после снятия поста
        entries = super().get_log_entries(request)
        hidden = Post.objects.exclude(publication_conditions())
        comments = Comment.objects.filter(post__in=hidden)
        for objects in (hidden, comments):
            entries = entries.exclude(
                content_type__app_label='blog',
                content_type__model=objects.model._meta.model_name,
                object_id__in=objects.values_list(Cast('pk', TextField())),
            )
        return entries


blog_admin = BlogAdminSite()


@admin.register(Group, site=blog_admin)
class GroupAdmin(BaseGroupAdmin):
    list_per_page = POSTS_BY_PAGE


@admin.register(User, site=blog_admin)
class UserAdmin(BaseUserAdmin):
    list_per_page = POSTS_BY_PAGE
    list_display = ('id', 'username', 'email', 'first_name',
                    'last_name', 'posts_count')
    search_fields = ('username', 'email')
    list_filter = ('username', 'email')
    list_display_links = ('username', 'id')
    fieldsets = (
        (None, {'fields': ('username', 'email', 'password')}),
        ('Личная информация', {'fields': ('first_name', 'last_name')})
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            public_count=Count('posts', filter=Q(posts__in=published_posts()))
        )

    @admin.display(description='Опубликовано постов')
    def posts_count(self, obj):
        return obj.public_count

    def get_deleted_objects(self, objs, request):
        deleted, counts, perms, protected = super().get_deleted_objects(
            objs, request
        )
        # при удалении автора Django перечисляет даже его черновики
        hidden = Post.objects.exclude(publication_conditions())
        related = Q(author__in=objs) | Q(comments__author__in=objs)
        if hidden.filter(related).exists():
            deleted = [str(user) for user in objs]
            deleted.append('Связанные записи будут удалены, включая скрытые.')
        return deleted, counts, perms, protected


def post_version(post):
    # сверяем содержимое перед возвратом, сам текст в сеанс не записываем
    data = (post.title, post.text, post.image.name, post.pub_date,
            post.author_id, post.category_id, post.location_id,
            post.created_at)
    return sha256(repr(data).encode()).hexdigest()


@admin.register(Post, site=blog_admin)
class PostAdmin(admin.ModelAdmin):
    form = AdminPostForm
    list_per_page = POSTS_BY_PAGE
    search_fields = ('text', 'title', 'author__username',
                     'author__first_name', 'author__last_name')
    actions = ('unpublish',)
    change_list_template = 'admin/post_list.html'
    list_display = ('id', 'title', 'author', 'text', 'category',
                    'pub_date', 'location', 'is_published', 'created_at')
    list_display_links = ('title',)
    list_editable = ('category', 'is_published', 'location')
    list_filter = ('created_at', )
    empty_value_display = '-пусто-'

    def get_queryset(self, request):
        return super().get_queryset(request).filter(publication_conditions())

    @admin.action(permissions=['change'], description='Снять с публикации')
    @transaction.atomic
    def unpublish(self, request, queryset):
        posts = queryset.select_for_update()
        versions = {str(p.pk): post_version(p) for p in posts}
        if not versions:
            return
        queryset.filter(pk__in=versions).update(is_published=False)
        batches = request.session.get('post_batches', {})
        batches[uuid4().hex] = {
            'time': timezone.localtime().strftime('%d.%m.%Y %H:%M:%S'),
            'versions': versions,
        }
        request.session['post_batches'] = batches
        self.message_user(request, f'Снято с публикации: {len(versions)}.')

    @transaction.atomic
    def republish(self, request, batches):
        batch = batches.pop(request.POST['restore_batch'], None)
        if not batch:
            self.message_user(request, 'Выберите группу публикаций.')
            return
        versions = batch['versions']
        # чужие черновики и изменённые после снятия записи не затрагиваем
        posts = Post.objects.select_for_update().filter(
            pk__in=versions, is_published=False,
            pub_date__lte=timezone.now(), category__is_published=True,
        )
        ids = [p.pk for p in posts if post_version(p) == versions[str(p.pk)]]
        count = posts.filter(pk__in=ids).update(is_published=True)
        request.session['post_batches'] = batches
        message = f'Опубликовано: {count} из {len(versions)}.'
        self.message_user(request, message)

    def changelist_view(self, request, extra_context=None):
        batches = request.session.get('post_batches', {})
        can_change = self.has_change_permission(request)
        if request.method == 'POST' and 'restore_batch' in request.POST:
            if not can_change:
                raise PermissionDenied
            self.republish(request, batches)
            return redirect(request.path)
        context = dict(extra_context or {})
        if can_change:
            context['post_batches'] = batches
        return super().changelist_view(request, context)

    def hidden_post_response(self, request, obj):
        # не показываем заголовок и ссылку на скрытый пост после сохранения
        self.message_user(request, 'Пост сохранён и скрыт из списка.')
        return self.response_post_save_change(request, obj)

    def response_add(self, request, obj, post_url_continue=None):
        if not published_posts().filter(pk=obj.pk).exists():
            return self.hidden_post_response(request, obj)
        return super().response_add(request, obj, post_url_continue)

    def response_change(self, request, obj):
        if not published_posts().filter(pk=obj.pk).exists():
            return self.hidden_post_response(request, obj)
        return super().response_change(request, obj)


class PublicationAdmin(admin.ModelAdmin):
    list_per_page = POSTS_BY_PAGE
    actions = ('publish', 'unpublish')

    @admin.action(permissions=['change'], description='Опубликовать выбранные')
    def publish(self, request, queryset):
        count = queryset.filter(is_published=False).update(is_published=True)
        self.message_user(request, f'Опубликовано: {count}.')

    @admin.action(permissions=['change'], description='Снять с публикации')
    def unpublish(self, request, queryset):
        count = queryset.filter(is_published=True).update(is_published=False)
        self.message_user(request, f'Снято с публикации: {count}.')


@admin.register(Category, site=blog_admin)
class CategoryAdmin(PublicationAdmin):
    search_fields = ('title', )
    list_display = ('pk', 'title', 'description',
                    'is_published', 'created_at')
    list_editable = ('is_published',)
    list_filter = ('created_at', )
    empty_value_display = '-пусто-'


@admin.register(Location, site=blog_admin)
class LocationAdmin(PublicationAdmin):
    search_fields = ('name', )
    list_display = ('pk', 'name', 'is_published', 'created_at')
    list_editable = ('is_published', )
    list_filter = ('created_at', )
    empty_value_display = '-пусто-'


@admin.register(Comment, site=blog_admin)
class CommentAdmin(admin.ModelAdmin):
    list_per_page = POSTS_BY_PAGE
    list_display = ('id', 'post', 'author', 'text', 'created_at')
    search_fields = ('text', 'author__username')
    list_select_related = ('post', 'author')

    def get_queryset(self, request):
        return super().get_queryset(request).filter(post__in=published_posts())

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'post':
            kwargs['queryset'] = published_posts()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
