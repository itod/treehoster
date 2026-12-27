"""treehoster URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, re_path, include
from django.conf import settings

from trees import views as trees_views


urlpatterns = [
    path('', include('trees.urls')),
    path('admin/', admin.site.urls, name='admin'),

    # LANGUAGE
    path('i18n/', include('django.conf.urls.i18n')),
]


if settings.ENABLE_LOGIN:
    urlpatterns += [
        path('', include('django.contrib.auth.urls')),
    ]
else:
    urlpatterns += [
        re_path(r'^login/$', trees_views.login_disabled_view, name='login'),
        re_path(r'^logout/$', trees_views.login_disabled_view, name='logout'),
    ]


if settings.SHOW_DEBUG_TOOLBAR:
    import debug_toolbar
    urlpatterns = [
        path('__debug__/', include(debug_toolbar.urls)),
    ] + urlpatterns

urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', trees_views.protected_media_view, name='protected_media'),
]
