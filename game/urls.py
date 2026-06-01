from django.urls import path

from . import views
urlpatterns = [
    path('', views.game_room, name='game_room'),
    path('state/', views.game_state, name='game_state'),
    path('withdraw/', views.withdraw_points, name='withdraw_points'),
    path('withdraw-history/', views.withdrawal_history, name='withdraw_history'),
]
