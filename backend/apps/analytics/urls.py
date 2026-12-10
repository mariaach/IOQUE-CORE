from django.urls import path

from .views import VisitorStatsView

urlpatterns = [
    path(
        "analytics/visitors/",
        VisitorStatsView.as_view(),
        name="analytics-visitors",
    ),
]
