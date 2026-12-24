from django.urls import path
from . import views

app_name = "ai_parser"

urlpatterns = [
    path("", views.manpower_list, name="manpower_list"),
    path("loading/", views.loading, name="loading"),
    path("loading/<int:pk>/", views.loading_slot_update, name="loading_slot_update"),
    path("upload/", views.upload_document, name="upload_document"),
    path("preview/", views.preview_import, name="preview_import"),
    path("confirm/", views.confirm_import, name="confirm_import"),
    path("<int:pk>/assignment/", views.update_assignment, name="update_assignment"),
    path("<int:pk>/", views.manpower_profile, name="manpower_profile"),
]
