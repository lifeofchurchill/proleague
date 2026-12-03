from django.urls import path

from . import control_views, crest_views, views

app_name = "league"

urlpatterns = [
    # Public pages, current season
    path("", views.home, name="home"),
    path("table/", views.table, name="table"),
    path("fixtures/", views.fixtures, name="fixtures"),
    path("stats/", views.stats, name="stats"),
    path("cups/", views.cups, name="cups"),
    path("seasons/", views.seasons, name="seasons"),
    path("search/", views.search, name="search"),
    # Public pages, any season (old seasons stay browsable)
    path("season/<int:number>/", views.home, name="season_home"),
    path("season/<int:number>/table/", views.table, name="season_table"),
    path("season/<int:number>/fixtures/", views.fixtures, name="season_fixtures"),
    path("season/<int:number>/stats/", views.stats, name="season_stats"),
    path("season/<int:number>/cups/", views.cups, name="season_cups"),
    path("season/<int:number>/cup/<int:cup_id>/", views.cup, name="cup"),
    path("season/<int:number>/club/<int:club_id>/", views.club, name="club"),
    path("match/<int:pk>/", views.match_detail, name="match"),
    # Club logos (stored in the database)
    path("crest/<int:club_id>/<slug:version>.png", crest_views.club_crest, name="club_crest"),
    # Staff control room
    path("control/", control_views.dashboard, name="control"),
    path("control/fixtures/draw/", control_views.generate, name="control_generate"),
    path("control/fixture/<int:pk>/", control_views.fixture_tools, name="control_fixture"),
    path("control/integrity/", control_views.integrity, name="control_integrity"),
    path("control/find-club/", control_views.find_club, name="control_find_club"),
    path("control/new-season/", control_views.new_season, name="control_new_season"),
    path("control/cron-import/", control_views.cron_import, name="cron_import"),
]
