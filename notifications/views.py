from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView

class InboxView(LoginRequiredMixin, TemplateView):
    template_name = "notifications/inbox.html"
    extra_context = {"active_nav": "notifications"}