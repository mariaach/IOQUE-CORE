from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.core.files.storage import default_storage
from django.shortcuts import render
from django.urls import path, include

STORY_VIDEO_KEYS = {
    "akita_inu": "videos/akita-inu.mp4",
    "bulldog_ingles": "videos/bulldog-ingles.mp4",
    "cane_corso": "videos/cane-corso.mp4",
}


def index(request):
    story_videos = {
        name: default_storage.url(key)
        for name, key in STORY_VIDEO_KEYS.items()
    }
    return render(request, "index.html", {"story_videos": story_videos})

urlpatterns = [
    path("", index, name="index"),
    path("admin/", admin.site.urls),
    path("api/", include("apps.api.urls")),
    path("api/", include("apps.payments.urls")),
    path("api/", include("apps.orders.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
