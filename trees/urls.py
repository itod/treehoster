from django.urls import path, register_converter

from . import views, converters


register_converter(converters.IdConverter, 'id')
register_converter(converters.GenderConverter, 'gen')
register_converter(converters.LocationConverter, 'loc')
register_converter(converters.YearConverter, 'yyyy')

app_name = 'trees'

urlpatterns = [
    path('', views.home_view, name='home'),
    path('robots.txt', views.robots_txt_view, name='robots_txt'),
    path('sitemap.xml', views.sitemap_xml_view, name='sitemap_xml'),
    path('contact/', views.contact_view, name='contact'),
    path('search/', views.search_view, name='search'),
    
    # Showcase Pages & Site Management
    path('pages/'                                   , views.page_index_view       , name='page.index'),
    path('p/add/'                                   , views.page_add_view         , name='page.add'),
    path('p/<slug:page_slug>/'                      , views.page_detail_view      , name='page.detail'),
    path('p/<slug:page_slug>/change/'               , views.page_change_view      , name='page.change'),
    path('p/<slug:page_slug>/delete/'               , views.page_delete_view      , name='page.delete'),
    path('site/settings/'                           , views.site_settings_view    , name='site.settings'),
    path('site/menu/'                               , views.menu_manage_view      , name='site.menu'),
    path('site/images/'                             , views.page_image_index_view , name='page_image.index'),
    path('site/images/add/'                         , views.page_image_add_view   , name='page_image.add'),
    path('site/images/<id:image_id>/delete/'        , views.page_image_delete_view, name='page_image.delete'),
    
    path('tree/'                           , views.tree_index_view , name='tree.index'),
    path('tree/add/'                       , views.tree_add_view   , name='tree.add'),
    path('tree/<slug:tree_slug>/change/'   , views.tree_change_view, name='tree.change'),
    path('tree/<slug:tree_slug>/delete/'   , views.tree_delete_view, name='tree.delete'),
    path('tree/<slug:tree_slug>/access/'   , views.tree_access_view, name='tree.access'),
    path('tree/<slug:tree_slug>/'          , views.tree_detail_view, name='tree.detail'),
    path('tree/<slug:tree_slug>/fan/'          , views.tree_fan_view          , name='tree.fan'),
    path('tree/<slug:tree_slug>/hourglass/'    , views.tree_hourglass_view    , name='tree.hourglass'),
    path('tree/<slug:tree_slug>/descendants/'  , views.tree_descendants_view  , name='tree.descendants'),
    path('tree/<slug:tree_slug>/timeline/'     , views.tree_timeline_view     , name='tree.timeline'),
    path('tree/<slug:tree_slug>/time-machine/' , views.tree_time_machine_view , name='tree.time_machine'),
    path('tree/<slug:tree_slug>/stripes/'      , views.tree_stripes_view      , name='tree.stripes'),
    path('tree/<slug:tree_slug>/stripes/data/' , views.tree_stripes_data_view , name='tree.stripes_data'),
    path('tree/<slug:tree_slug>/completeness/' , views.tree_completeness_view , name='tree.completeness'),
    path('tree/<slug:tree_slug>/origin-flow/'  , views.tree_origin_flow_view  , name='tree.origin_flow'),
    path('tree/<slug:tree_slug>/evidence/'     , views.tree_evidence_view     , name='tree.evidence'),
    path('tree/<slug:tree_slug>/migrations/'   , views.tree_migrations_view   , name='tree.migrations'),
    path('tree/<slug:tree_slug>/map/'          , views.tree_map_view          , name='tree.map'),
    path('tree/<slug:tree_slug>/constellation/', views.tree_constellation_view, name='tree.constellation'),
    path('tree/<slug:tree_slug>/audit/'        , views.tree_audit_view        , name='tree.audit'),
    path('tree/<slug:tree_slug>/relation/'     , views.tree_relation_finder_view, name='tree.relation'),
    path('tree/<slug:tree_slug>/places/'       , views.place_index_view       , name='place.index'),
    path('tree/<slug:tree_slug>/place/<id:place_id>/change/', views.place_change_view, name='place.change'),
    path('tree/<slug:tree_slug>/search/'       , views.tree_search_view       , name='tree.search'),
    path('tree/<slug:tree_slug>/search/suggest/', views.tree_search_suggest_view, name='tree.search_suggest'),
    
    path('tree/<slug:tree_slug>/people/'                              , views.person_index_view          , name='person.index'),
    path('tree/<slug:tree_slug>/person/add/'                          , views.person_add_view          , name='person.add'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/change/'        , views.person_change_view       , name='person.change'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/delete/'        , views.person_delete_view       , name='person.delete'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/'               , views.person_detail_view       , name='person.detail'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/tafel/'         , views.person_tafel_view        , name='person.tafel'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/tree/'          , views.person_mini_tree_view    , name='person.mini_tree'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/fan/'           , views.person_fan_view          , name='person.fan'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/hourglass/'     , views.person_hourglass_view    , name='person.hourglass'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/descendants/'   , views.person_descendants_view  , name='person.descendants'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/timeline/'      , views.person_timeline_view     , name='person.timeline'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/time-machine/'  , views.person_time_machine_view , name='person.time_machine'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/stripes/'       , views.person_stripes_view      , name='person.stripes'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/stripes/data/'  , views.person_stripes_data_view , name='person.stripes_data'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/completeness/'  , views.person_completeness_view , name='person.completeness'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/origin-flow/'   , views.person_origin_flow_view  , name='person.origin_flow'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/evidence/'      , views.person_evidence_view     , name='person.evidence'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/migrations/'    , views.person_migrations_view   , name='person.migrations'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/map/'           , views.person_map_view          , name='person.map'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/constellation/' , views.person_constellation_view, name='person.constellation'),
    
    path('tree/<slug:tree_slug>/relation/<id:me_id>/<id:them_id>/'    , views.person_relation_view     , name='person.relation'),
    
    path('tree/<slug:tree_slug>/family/add/spouse/<id:parent_id>/'    , views.family_add_via_add_spouse_view   , name='family.add_via_add_spouse'),
    path('tree/<slug:tree_slug>/family/add/son/<id:parent_id>/'       , views.family_add_via_add_son_view      , name='family.add_via_add_son'),
    path('tree/<slug:tree_slug>/family/add/daughter/<id:parent_id>/'  , views.family_add_via_add_daughter_view , name='family.add_via_add_daughter'),
    path('tree/<slug:tree_slug>/family/<id:family_id>/'               , views.family_detail_view               , name='family.detail'),
    path('tree/<slug:tree_slug>/family/<id:family_id>/delete/'        , views.family_delete_view               , name='family.delete'),
    path('tree/<slug:tree_slug>/family/<id:family_id>/change/<id:child_id>/', views.family_change_view         , name='family.change'),
    
    path('tree/<slug:tree_slug>/person/<id:person_id>/event/add/'                        , views.person_event_add_select_view , name='event.add_select_for_person'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/event/add/<slug:event_type_code>/' , views.person_event_add_view        , name='event.add_for_person'),
    path('tree/<slug:tree_slug>/family/<id:family_id>/event/add/'                        , views.family_event_add_select_view , name='event.add_select_for_family'),
    path('tree/<slug:tree_slug>/family/<id:family_id>/event/add/<slug:event_type_code>/' , views.family_event_add_view        , name='event.add_for_family'),
    path('tree/<slug:tree_slug>/event/<id:event_id>/change/'                             , views.event_change_view            , name='event.change'),
    path('tree/<slug:tree_slug>/event/<id:event_id>/delete/'                             , views.event_delete_view            , name='event.delete'),
    path('tree/<slug:tree_slug>/event/<id:event_id>/'                                    , views.event_detail_view            , name='event.detail'),
    
    path('tree/<slug:tree_slug>/location/<loc:location_name>/'        , views.location_detail_view     , name='location.detail'),
    path('tree/<slug:tree_slug>/year/<yyyy:year>/'                    , views.year_detail_view         , name='year.detail'),
    
    path('tree/<slug:tree_slug>/tags/'                                , views.tag_index_view           , name='tag.index'),
    path('tree/<slug:tree_slug>/tag/<slug:tag_slug>/'                 , views.tag_detail_view          , name='tag.detail'),
    
    # Sources
    path('tree/<slug:tree_slug>/sources/'                             , views.source_index_view        , name='source.index'),
    path('tree/<slug:tree_slug>/source/add/'                          , views.source_add_view          , name='source.add'),
    path('tree/<slug:tree_slug>/source/<id:source_id>/'               , views.source_detail_view       , name='source.detail'),
    path('tree/<slug:tree_slug>/source/<id:source_id>/change/'        , views.source_change_view       , name='source.change'),
    path('tree/<slug:tree_slug>/source/<id:source_id>/delete/'        , views.source_delete_view       , name='source.delete'),
    
    # Citations
    path('tree/<slug:tree_slug>/citations/'                           , views.citation_index_view          , name='citation.index'),
    path('tree/<slug:tree_slug>/citation/add/'                        , views.citation_add_view            , name='citation.add'),
    path('tree/<slug:tree_slug>/citation/add/source/<id:source_id>/'  , views.citation_add_for_source_view , name='citation.add_for_source'),
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/'           , views.citation_detail_view         , name='citation.detail'),
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/change/'    , views.citation_change_view         , name='citation.change'),
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/delete/'    , views.citation_delete_view         , name='citation.delete'),
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/person/add/', views.citation_add_person_view     , name='citation.add_person'),
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/event/add/' , views.citation_add_event_view      , name='citation.add_event'),
    
    # Transcriptions & Citation Images
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/transcription/add/', views.transcription_add_view    , name='transcription.add'),
    path('tree/<slug:tree_slug>/transcription/<id:transcription_id>/change/' , views.transcription_change_view , name='transcription.change'),
    path('tree/<slug:tree_slug>/transcription/<id:transcription_id>/delete/' , views.transcription_delete_view , name='transcription.delete'),
    path('tree/<slug:tree_slug>/citation/<id:citation_id>/image/add/'        , views.citation_image_add_view   , name='citation_image.add'),
    path('tree/<slug:tree_slug>/citation/image/<id:image_id>/change/'        , views.citation_image_change_view, name='citation_image.change'),
    path('tree/<slug:tree_slug>/citation/image/<id:image_id>/delete/'        , views.citation_image_delete_view, name='citation_image.delete'),
    
    # Event & Person Citation Links
    path('tree/<slug:tree_slug>/event/<id:event_id>/citation/add/'           , views.event_citation_add_view    , name='event_citation.add'),
    path('tree/<slug:tree_slug>/event/citation/<id:link_id>/change/'         , views.event_citation_change_view , name='event_citation.change'),
    path('tree/<slug:tree_slug>/event/citation/<id:link_id>/delete/'         , views.event_citation_delete_view , name='event_citation.delete'),
    path('tree/<slug:tree_slug>/person/<id:person_id>/citation/add/'         , views.person_citation_add_view   , name='person_citation.add'),
    path('tree/<slug:tree_slug>/person/citation/<id:link_id>/change/'        , views.person_citation_change_view, name='person_citation.change'),
    path('tree/<slug:tree_slug>/person/citation/<id:link_id>/delete/'        , views.person_citation_delete_view, name='person_citation.delete'),
    
    path('tree/<slug:tree_slug>/script/<gen:gender_code>/person-auto.js'     , views.person_auto_script         , name='script.person_auto'),
]
