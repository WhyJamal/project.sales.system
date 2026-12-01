from django.urls import re_path

from . import uzum

# Base URL to give Uzum Bank:  https://<api-domain>/api/payments/uzum/webhook
# They append /check, /create, /confirm, /reverse, /status (with or without a trailing slash).
urlpatterns = [
    re_path(r'^webhook/(?P<op>check|create|confirm|reverse|status)/?$', uzum.webhook, name='uzum-webhook'),
]
