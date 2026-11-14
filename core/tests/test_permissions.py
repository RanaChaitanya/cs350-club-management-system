import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory
from django.views import View

from core.models import Member, RoleType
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


def make_member(role):
    return Member(user_id="someone", name="Someone", role=role)


VIEWS = [manager_view, ManagerView.as_view()]


@pytest.mark.parametrize("view", VIEWS)
def test_anonymous_user_is_redirected_to_login(view):
    response = view(make_request(AnonymousUser()))

    assert response.status_code == 302
    assert "/accounts/login/" in response.url


@pytest.mark.parametrize("view", VIEWS)
def test_member_is_forbidden(view):
    with pytest.raises(PermissionDenied):
        view(make_request(make_member(RoleType.MEMBER)))


@pytest.mark.parametrize("view", VIEWS)
def test_manager_is_allowed(view):
    response = view(make_request(make_member(RoleType.MANAGER)))

    assert response.status_code == 200
