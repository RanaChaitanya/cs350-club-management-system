import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory
from django.views import View

from core.models import User
from core.permissions import ManagerRequiredMixin, manager_required


@manager_required
def manager_view(request):
    return HttpResponse("ok")


class ManagerView(ManagerRequiredMixin, View):
    def get(self, request):
        return HttpResponse("ok")


def make_request(user):
    request = RequestFactory().get("/manage/")
    request.user = user
    return request


def make_user(is_manager=None):
    user = User(username="someone")
    if is_manager is not None:
        user.is_manager = is_manager
    return user


VIEWS = [manager_view, ManagerView.as_view()]


@pytest.mark.parametrize("view", VIEWS)
def test_anonymous_user_is_redirected_to_login(view):
    response = view(make_request(AnonymousUser()))

    assert response.status_code == 302
    assert "/accounts/login/" in response.url


@pytest.mark.parametrize("view", VIEWS)
def test_member_is_forbidden(view):
    with pytest.raises(PermissionDenied):
        view(make_request(make_user(is_manager=False)))


@pytest.mark.parametrize("view", VIEWS)
def test_user_without_is_manager_attribute_is_forbidden(view):
    with pytest.raises(PermissionDenied):
        view(make_request(make_user()))


@pytest.mark.parametrize("view", VIEWS)
def test_manager_is_allowed(view):
    response = view(make_request(make_user(is_manager=True)))

    assert response.status_code == 200
