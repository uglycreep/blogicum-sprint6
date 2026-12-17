from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.db.models import Count, Q, TextField
from django.db.models.functions import Cast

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


@admin.register(User, site=blog_admin)
class UserAdmin(BaseUserAdmin):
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


@admin.register(Post, site=blog_admin)
class PostAdmin(admin.ModelAdmin):
    search_fields = ('text', )
    list_display = ('id', 'title', 'author', 'text', 'category',
                    'pub_date', 'location', 'is_published', 'created_at')
    list_display_links = ('title',)
    list_editable = ('category', 'is_published', 'location')
    list_filter = ('created_at', )
    empty_value_display = '-пусто-'

    def get_queryset(self, request):
        return super().get_queryset(request).filter(publication_conditions())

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


@admin.register(Category, site=blog_admin)
class CategoryAdmin(admin.ModelAdmin):
    search_fields = ('title', )
    list_display = ('pk', 'title', 'description',
                    'is_published', 'created_at')
    list_editable = ('is_published',)
    list_filter = ('created_at', )
    empty_value_display = '-пусто-'


@admin.register(Location, site=blog_admin)
class LocationAdmin(admin.ModelAdmin):
    search_fields = ('name', )
    list_display = ('pk', 'name', 'is_published', 'created_at')
    list_editable = ('is_published', )
    list_filter = ('created_at', )
    empty_value_display = '-пусто-'


@admin.register(Comment, site=blog_admin)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('id', 'post', 'author', 'text', 'created_at')
    search_fields = ('text', 'author__username')
    list_select_related = ('post', 'author')

    def get_queryset(self, request):
        return super().get_queryset(request).filter(post__in=published_posts())

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'post':
            kwargs['queryset'] = published_posts()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
