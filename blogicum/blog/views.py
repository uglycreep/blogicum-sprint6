from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.constants import POSTS_BY_PAGE
from .forms import CommentForm, PostForm, ProfileForm
from .models import Category, Comment, Post, User


def publication_conditions():
    # время проверяем при каждом запросе
    return Q(
        is_published=True,
        category__is_published=True,
        pub_date__lte=timezone.now(),
    )


def get_posts(posts, *, published_only=True):
    if published_only:
        posts = posts.filter(publication_conditions())
    return (
        posts.select_related('author', 'category', 'location')
        .annotate(comment_count=Count('comments'))
        .order_by('-pub_date', '-id')
    )


def paginate(request, posts):
    paginator = Paginator(posts, POSTS_BY_PAGE)
    return paginator.get_page(request.GET.get('page'))


def index(request):
    posts = get_posts(Post.objects.all())
    return render(request, 'blog/index.html', {
        'page_obj': paginate(request, posts),
    })


def category_posts(request, category_id):
    category = get_object_or_404(
        Category, pk=category_id, is_published=True
    )
    posts = get_posts(category.posts.all())
    return render(request, 'blog/category.html', {
        'category': category,
        'page_obj': paginate(request, posts),
    })


def profile(request, username):
    author = get_object_or_404(User, username=username)
    # только хозяин профиля видит свои скрытые и будущие записи
    posts = get_posts(
        author.posts.all(), published_only=request.user != author
    )
    return render(request, 'blog/profile.html', {
        'profile': author,
        'page_obj': paginate(request, posts),
    })


@login_required
def edit_profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if form.is_valid():
        user = form.save()
        return redirect('blog:profile', username=user.username)
    return render(request, 'blog/user.html', {'form': form})


def show_post(request, post, form):
    return render(request, 'blog/detail.html', {
        'post': post,
        'form': form,
        'comments': post.comments.select_related('author'),
    })


def post_detail(request, post_id):
    posts = Post.objects.select_related('author', 'category', 'location')
    post = get_object_or_404(
        posts.annotate(is_public=publication_conditions()), pk=post_id
    )
    if request.user != post.author and not post.is_public:
        raise Http404
    return show_post(request, post, CommentForm())


@login_required
def create_post(request):
    form = PostForm(request.POST or None, request.FILES or None)
    if form.is_valid():
        # автора берём из текущей сессии
        post = form.save(commit=False)
        post.author = request.user
        post.save()
        return redirect('blog:profile', username=request.user.username)
    return render(request, 'blog/create.html', {'form': form})


@login_required
def edit_post(request, post_id):
    post = get_object_or_404(Post, pk=post_id)
    if request.user != post.author:
        return redirect('blog:post_detail', post_id=post_id)
    form = PostForm(request.POST or None, request.FILES or None, instance=post)
    if form.is_valid():
        form.save()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/create.html', {'form': form})


@login_required
def delete_post(request, post_id):
    post = get_object_or_404(Post, pk=post_id, author=request.user)
    # при обычном открытии страницы показываем подтверждение
    if request.method == 'POST':
        post.delete()
        return redirect('blog:profile', username=request.user.username)
    form = PostForm(instance=post)
    return render(request, 'blog/create.html', {'form': form})


@login_required
@require_POST
def add_comment(request, post_id):
    post = get_object_or_404(
        Post, publication_conditions() | Q(author=request.user), pk=post_id
    )
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.post = post
        comment.author = request.user
        comment.save()
        return redirect('blog:post_detail', post_id=post_id)
    return show_post(request, post, form)


def own_comment(request, post_id, comment_id):
    # проверяем оба номера из адреса и автора
    return get_object_or_404(
        Comment, pk=comment_id, post_id=post_id, author=request.user
    )


@login_required
def edit_comment(request, post_id, comment_id):
    comment = own_comment(request, post_id, comment_id)
    form = CommentForm(request.POST or None, instance=comment)
    if form.is_valid():
        form.save()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/comment.html', {
        'form': form, 'comment': comment,
    })


@login_required
def delete_comment(request, post_id, comment_id):
    comment = own_comment(request, post_id, comment_id)
    if request.method == 'POST':
        comment.delete()
        return redirect('blog:post_detail', post_id=post_id)
    return render(request, 'blog/comment.html', {'comment': comment})
