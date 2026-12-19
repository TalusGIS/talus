"""Who may call each route of the API.

One line for each route: its method and path under /api/v1, and a word.

    open                 anyone, on purpose (each one is explained in OPEN_BY_DESIGN below)
    sign-in              any signed-in account; what comes back is the caller's own, or is meant
                         for the whole organization
    role:administrator   the administrator role
    role:publisher       the publisher role (administrators hold it too)
    item                 a sign-in, and the caller's standing on the item itself: able to view it,
                         edit it, manage it, or being its owner, as the route requires
    item-or-public       as "item"; and a caller who is not signed in is let in only when the item
                         has been shared with the public

When you add, remove or rename a route, change its line here. `test_route_inventory.py` asks FastAPI
for the routes it has really registered and fails on a route with no line, on a line with no route,
and on a word that disagrees with the route's dependencies.

The desktop protocols (OGC API Features, GeoServices, WMTS, WCS) are each listed twice: once at the
path anyone may try, and once at a `...-auth` path that challenges a caller who sent no credential.
Every route is also answered, for now, at the unversioned root; that copy is the same handler behind
the same dependencies and is not listed separately.

A role, or a sign-in, says who may use a route. It does not say on whose things. So a route listed with
one of those words that takes an id is also named in ASKS_WHOSE_IT_IS or in SAME_FOR_EVERYONE below.
"""

ROUTES: dict[str, str] = {
    # routers/tiles.py
    "GET /tiles/{slot}/{z}/{x}/{y}.pbf": "item-or-public",
    # routers/tiles_dyn.py
    "GET /tiles-dyn/{layer_id}/{z}/{x}/{y}.pbf": "item-or-public",
    # routers/custom_domains.py
    "GET /custom-domains": "sign-in",
    "GET /custom-domains/{domain_id}/usage": "sign-in",  # lists only the layers the caller can view
    "GET /custom-domains/{domain_id}": "sign-in",  # a pick-list is readable by every account; the layers that use it are not
    "POST /custom-domains": "role:publisher",
    "PATCH /custom-domains/{domain_id}": "item",
    "DELETE /custom-domains/{domain_id}": "item",
    "POST /custom-domains/{domain_id}/values": "item",
    "PATCH /custom-domains/{domain_id}/values/{value_id}": "item",
    "DELETE /custom-domains/{domain_id}/values/{value_id}": "item",
    # routers/me.py
    "GET /me/layers": "sign-in",
    "PUT /me/favorites/{item_type}/{item_id}": "item",
    "DELETE /me/favorites/{item_type}/{item_id}": "sign-in",
    "POST /me/password": "sign-in",
    # routers/home.py
    "GET /public/config": "open",
    "GET /home/featured": "item-or-public",
    # routers/groups.py
    "GET /me/groups": "sign-in",  # includes the names of groups the caller could ask to join
    "GET /groups/{group_id}": "item",
    "POST /groups": "role:publisher",
    "PATCH /groups/{group_id}": "item",
    "DELETE /groups/{group_id}": "item",
    "POST /groups/{group_id}/members": "item",
    "DELETE /groups/{group_id}/members/{user_id}": "item",
    "POST /groups/{group_id}/transfer": "item",
    "POST /groups/{group_id}/items": "item",
    "DELETE /groups/{group_id}/items/{item_type}/{item_id}": "item",
    # routers/publisher.py
    "POST /layers": "role:publisher",
    "POST /layers/templates/tasks": "role:publisher",  # forms-and-tasks ft5: a task layer in one step
    "POST /layers/from-xlsform": "role:publisher",  # routers/form_import.py, forms-and-tasks ft6: from an XLSForm
    "GET /spatial-refs": "sign-in",
    "GET /transform-point": "sign-in",
    "DELETE /layers/{layer_id}": "item",
    # routers/service_accounts.py
    "GET /groups": "role:administrator",
    "GET /service-accounts": "role:administrator",
    "POST /service-accounts": "role:administrator",
    "POST /service-accounts/{client_id}/rotate-secret": "role:administrator",
    "POST /service-accounts/{client_id}/disable": "role:administrator",
    # routers/org_settings.py
    "GET /org-settings": "sign-in",
    "PUT /org-settings": "role:administrator",
    "PUT /org-settings/advertised-base-url": "role:administrator",
    "PUT /org-settings/home": "role:administrator",
    "PUT /org-settings/default-extent": "role:administrator",
    "PUT /org-settings/default-units": "role:administrator",
    "GET /org-settings/public-sharing": "role:administrator",
    "PUT /org-settings/public-sharing": "role:administrator",
    # routers/basemap.py
    "GET /basemap": "open",
    "GET /basemap/archive": "open",
    "GET /admin/basemap": "role:administrator",
    "PUT /admin/basemap/default": "role:administrator",
    "PUT /admin/basemap/streamed": "role:administrator",
    "POST /admin/basemap/fetch": "role:administrator",
    "POST /admin/basemap/upload": "role:administrator",
    # routers/ownership.py
    "GET /me/transfer-targets": "sign-in",  # names only, for the picker that hands an item to another person
    "POST /catalog/{item_type}/{item_id}/transfer": "item",
    # routers/users.py
    "GET /admin/users": "role:administrator",
    "POST /admin/users": "role:administrator",
    "POST /admin/users/import": "role:administrator",
    "POST /admin/users/{user_id}/disable": "role:administrator",
    "POST /admin/users/{user_id}/enable": "role:administrator",
    "POST /admin/users/{user_id}/reset-password": "role:administrator",
    "PUT /admin/users/{user_id}/role": "role:administrator",
    "PUT /admin/users/{user_id}/groups": "role:administrator",
    "GET /admin/users/{user_id}/owned-content": "role:administrator",
    "DELETE /admin/users/{user_id}": "role:administrator",
    "POST /admin/users/{user_id}/reassign-content": "role:administrator",
    # routers/reports.py
    "GET /admin/reports/content": "role:administrator",
    "GET /admin/reports/public-content": "role:administrator",
    "GET /admin/reports/activity": "role:administrator",
    "GET /admin/reports/storage": "role:administrator",
    "GET /admin/reports/groups": "role:administrator",
    "GET /admin/reports/service-accounts": "role:administrator",
    "GET /admin/reports/members": "role:administrator",
    # routers/search.py
    "GET /search": "sign-in",  # searches only the layers the caller can view
    # routers/maintenance.py
    "GET /admin/maintenance/runs": "role:administrator",
    # routers/backups.py
    "GET /admin/backups": "role:administrator",
    "PUT /admin/backups/settings": "role:administrator",
    "PUT /admin/backups/destination": "role:administrator",
    "DELETE /admin/backups/destination": "role:administrator",
    "POST /admin/backups/destination/test": "role:administrator",
    "POST /admin/backups/run": "role:administrator",
    "GET /admin/backups/{backup_id}/download": "role:administrator",
    # routers/export_jobs.py
    "GET /admin/export-jobs": "role:administrator",
    "POST /admin/export-jobs": "role:administrator",
    "POST /admin/export-jobs/{job_id}/cancel": "role:administrator",
    "DELETE /admin/export-jobs/{job_id}": "role:administrator",
    "GET /admin/export-jobs/{job_id}/download": "role:administrator",
    "POST /admin/export-jobs/{job_id}/download-link": "role:administrator",
    "GET /export-download/{ticket}": "open",  # a link that works once; made only for a signed-in administrator
    # routers/web_maps.py
    "GET /me/web-maps": "sign-in",
    "GET /me/shareable-groups": "sign-in",
    "POST /web-maps": "role:publisher",
    "GET /web-maps/{map_id}": "item-or-public",
    "PATCH /web-maps/{map_id}": "item",
    "DELETE /web-maps/{map_id}": "item",
    "GET /web-maps/{map_id}/shares": "item",
    "PUT /web-maps/{map_id}/shares": "item",
    "GET /web-maps/{map_id}/public-layer-review": "item",
    "GET /web-maps/{map_id}/delete-protection": "item",
    "PUT /web-maps/{map_id}/delete-protection": "item",
    # routers/rasters.py
    "POST /rasters": "role:publisher",
    "GET /rasters/{raster_id}": "item",
    "GET /rasters/{raster_id}/tilejson.json": "item-or-public",
    "GET /rasters/{raster_id}/tiles/{z}/{x}/{y}.png": "item-or-public",
    "GET /rasters/{raster_id}/info": "item-or-public",
    "GET /rasters/{raster_id}/point": "item-or-public",
    "GET /rasters/export/formats": "sign-in",
    "GET /rasters/{raster_id}/export": "item-or-public",
    "GET /rasters/{raster_id}/thumbnail.png": "item-or-public",
    "GET /me/rasters": "sign-in",
    "DELETE /rasters/{raster_id}": "item",
    "GET /rasters/{raster_id}/settings": "item",
    "PUT /rasters/{raster_id}/settings": "item",
    "GET /rasters/{raster_id}/delete-protection": "item",
    "PUT /rasters/{raster_id}/delete-protection": "item",
    "GET /rasters/{raster_id}/public-share": "item",
    "PUT /rasters/{raster_id}/public-share": "item",
    "GET /rasters/{raster_id}/shares": "item",
    "PUT /rasters/{raster_id}/shares": "item",
    # routers/layer_features.py
    "POST /layers/{layer_id}/features": "item",
    "POST /layers/{layer_id}/features/import": "item",
    "POST /layers/{layer_id}/features/calc": "item",
    "GET /layers/{layer_id}/features/{fid}": "item",
    "PATCH /layers/{layer_id}/features/{fid}": "item",
    "DELETE /layers/{layer_id}/features/{fid}": "item",
    # routers/layer_fields.py
    "GET /layers/{layer_id}/custom-fields": "item",
    "POST /layers/{layer_id}/custom-fields": "item",
    "PATCH /layers/{layer_id}/custom-fields/{field_id}": "item",
    "DELETE /layers/{layer_id}/custom-fields/{field_id}": "item",
    "PUT /layers/{layer_id}/custom-fields/{field_id}/calc": "item",  # manage: an administrator or the layer's owner
    "POST /layers/{layer_id}/recalculate": "item",  # manage: an administrator or the layer's owner (inv67)
    "POST /layers/{layer_id}/custom-fields/{field_id}/violations": "item",
    "POST /layers/{layer_id}/custom-fields/{field_id}/contingency-violations": "item",
    "POST /layers/{layer_id}/custom-fields/import": "item",
    "POST /layers/{layer_id}/custom-fields/import-geopackage": "item",
    "POST /layers/{layer_id}/custom-fields/import-esri-xml": "item",
    "POST /custom-fields/preview-import": "role:publisher",
    "GET /layers/{layer_id}/custom-fields/export.csv": "item",
    "GET /layers/{layer_id}/custom-fields/export.gpkg": "item",
    # routers/layer_query.py
    "GET /layers/{layer_id}/columns": "item-or-public",
    "GET /layers/{layer_id}/features": "item-or-public",
    "GET /layers/{layer_id}/stats": "item-or-public",
    "GET /layers/{layer_id}/export": "item-or-public",
    "GET /layers/{layer_id}/extent": "item-or-public",
    "GET /layers/{layer_id}/features/{fid}/history": "item",
    "GET /layers/{layer_id}/changes": "item-or-public",
    # routers/attachments.py
    "GET /layers/{layer_id}/features/{feature_id}/attachments": "item-or-public",
    "GET /layers/{layer_id}/has-attachments": "item-or-public",
    "GET /layers/{layer_id}/attachments": "item",
    "POST /layers/{layer_id}/features/{feature_id}/attachments": "item",
    "GET /layers/{layer_id}/attachments/{attachment_id}": "item-or-public",
    "GET /layers/{layer_id}/attachments/{attachment_id}/thumbnail": "item-or-public",
    "DELETE /layers/{layer_id}/attachments/{attachment_id}": "item",
    # routers/layer_shares.py
    "GET /layers/{layer_id}/public-share": "item",
    "PUT /layers/{layer_id}/public-share": "item",
    "GET /layers/{layer_id}/shares": "item",
    "PUT /layers/{layer_id}/shares": "item",
    "GET /layers/{layer_id}/delete-protection": "item",
    "PUT /layers/{layer_id}/delete-protection": "item",
    "GET /layers/{layer_id}/editing": "item",
    "PUT /layers/{layer_id}/editing": "item",
    "GET /layers/{layer_id}/attachments-enabled": "item",
    "PUT /layers/{layer_id}/attachments-enabled": "item",
    "GET /layers/{layer_id}/display-field": "item",
    "PUT /layers/{layer_id}/display-field": "item",
    # routers/layer_views.py
    "GET /layer-views/sources/{source_id}/columns": "item",
    "GET /layer-views/join-tables/{table_id}/columns": "item",
    "POST /layer-views": "item",
    "PUT /layer-views/{view_id}": "item",
    "DELETE /layer-views/{view_id}": "item",
    # routers/relates.py
    "GET /layers/{layer_id}/relates": "item",
    "POST /layers/{layer_id}/relates": "item",
    "PATCH /layers/{layer_id}/relates/{relate_id}": "item",
    "DELETE /layers/{layer_id}/relates/{relate_id}": "item",
    # routers/symbology.py
    "GET /layers/{layer_id}/fields": "item",
    "GET /layers/{layer_id}/field-values/{field}": "item",
    "GET /layers/{layer_id}/number-ranges/{field}": "item",
    "PATCH /layers/{layer_id}/renderer": "item",
    "DELETE /layers/{layer_id}/renderer": "item",
    # routers/layer_forms.py
    "GET /layers/{layer_id}/form": "item",
    "PUT /layers/{layer_id}/form": "item",
    "DELETE /layers/{layer_id}/form": "item",
    # routers/metadata.py
    "GET /items/{item_type}/{item_id}/metadata": "item",
    "PUT /items/{item_type}/{item_id}/metadata": "item",
    "GET /items/{item_type}/{item_id}/metadata/download": "item-or-public",
    # routers/geocode.py
    "GET /geocode/locators": "sign-in",
    "GET /geocode/suggest": "sign-in",
    "GET /geocode/search": "sign-in",
    "GET /geocode/reverse": "sign-in",
    # routers/geocode_batch.py
    "POST /geocode/batch/preflight": "sign-in",
    "POST /geocode/batch/kml/rows": "role:publisher",
    "POST /geocode/batch/run": "role:publisher",
    "GET /geocode/batch/jobs/{job_id}": "item",
    "POST /geocode/batch/jobs/{job_id}/cancel": "item",
    "POST /geocode/batch/{layer_id}/rematch": "item",
    # routers/import_jobs.py
    "POST /import-jobs": "role:publisher",
    "GET /import-jobs/{job_id}": "item",
    "POST /import-jobs/{job_id}/cancel": "item",
    # routers/geocoders.py
    "GET /geocoders": "role:administrator",
    "POST /geocoders": "role:administrator",
    "GET /geocoders/eligible-layers": "role:administrator",
    "GET /geocoders/eligible-layers/{layer_id}/fields": "role:administrator",
    "PUT /geocoders/reorder": "role:administrator",
    "POST /geocoders/test": "role:administrator",
    "PUT /geocoders/{gid}": "role:administrator",
    "DELETE /geocoders/{gid}": "role:administrator",
    # routers/open_data.py
    "GET /open-data/layers/{layer_id}/curation": "item",
    "POST /open-data/layers/{layer_id}/curate": "item",
    "DELETE /open-data/layers/{layer_id}/curate": "item",
    "GET /open-data/rasters/{raster_id}/curation": "item",
    "POST /open-data/rasters/{raster_id}/curate": "item",
    "DELETE /open-data/rasters/{raster_id}/curate": "item",
    "GET /open-data/datasets": "item-or-public",
    "GET /open-data/datasets/{layer_id}": "item-or-public",
    "GET /open-data/rasters/{raster_id}": "item-or-public",
    "GET /open-data/dcat": "open",
    # routers/entitlement_admin.py
    "GET /admin/entitlement": "role:administrator",
    "PUT /admin/entitlement/licence": "role:administrator",
    # routers/external_refs.py
    "POST /external-refs": "role:publisher",
    "GET /me/external-refs": "sign-in",
    "GET /external-refs/{ref_id}": "item",
    "PUT /external-refs/{ref_id}": "item",
    "DELETE /external-refs/{ref_id}": "item",
    "GET /external-refs/{ref_id}/shares": "item",
    "PUT /external-refs/{ref_id}/shares": "item",
    # routers/field_projects.py
    "POST /field-projects": "role:publisher",
    "PUT /field-projects/{project_id}/archive": "item",
    "PATCH /field-projects/{project_id}": "item",
    "DELETE /field-projects/{project_id}": "item",
    "POST /web-maps/{map_id}/field-project": "role:publisher",
    "POST /field-projects/{project_id}/regenerate": "item",
    "GET /field-projects/{project_id}": "item",
    "GET /me/field-projects": "sign-in",
    "GET /field-projects/{project_id}/archive": "item",
    "GET /field-projects/{project_id}/shares": "item",
    "PUT /field-projects/{project_id}/shares": "item",
    "GET /field-projects/{project_id}/delete-protection": "item",
    "PUT /field-projects/{project_id}/delete-protection": "item",
    # routers/usage.py
    "GET /layers/{layer_id}/usage": "item",
    "GET /rasters/{raster_id}/usage": "item",
    "GET /external-refs/{ref_id}/usage": "item",
    "GET /admin/reports/usage": "role:administrator",
    # routers/system_health.py
    "GET /admin/system-health": "role:administrator",
    # routers/release_check.py
    "GET /admin/release-check": "role:administrator",
    "PUT /admin/release-check": "role:administrator",
    # routers/ogc.py
    "GET /ogc": "open",
    "GET /ogc/api": "open",
    "GET /ogc/conformance": "open",
    "GET /ogc/collections": "item-or-public",
    "GET /ogc/collections/{layer_id}": "item-or-public",
    "GET /ogc/collections/{layer_id}/items": "item-or-public",
    "GET /ogc/collections/{layer_id}/items/{feature_id}": "item-or-public",
    "GET /ogc-auth": "sign-in",
    "GET /ogc-auth/api": "sign-in",
    "GET /ogc-auth/conformance": "sign-in",
    "GET /ogc-auth/collections": "item",
    "GET /ogc-auth/collections/{layer_id}": "item",
    "GET /ogc-auth/collections/{layer_id}/items": "item",
    "GET /ogc-auth/collections/{layer_id}/items/{feature_id}": "item",
    # routers/geoservices.py
    "GET|POST /esri/rest/info": "open",
    "GET|POST /esri/rest/services": "item-or-public",
    "GET|POST /esri/rest/services/": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer/": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer/layers": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer/0": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer/0/": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer/0/query": "item-or-public",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/applyEdits": "item",
    "POST /esri/rest/services/{layer_id}/FeatureServer/applyEdits": "item",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/addFeatures": "item",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/updateFeatures": "item",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/deleteFeatures": "item",
    "PUT /esri/layers/{layer_id}/attachments/{objectid}/{filename}": "item",
    "GET /esri/layers/{layer_id}/attachments/{objectid}/{filename}": "item-or-public",
    "GET|POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/attachments": "item-or-public",
    "GET /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/attachments/{attachment_id}": "item-or-public",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/addAttachment": "item",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/updateAttachment": "item",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/deleteAttachments": "item",
    "GET|POST /esri-auth/rest/info": "open",
    "GET|POST /esri-auth/rest/services": "item",
    "GET|POST /esri-auth/rest/services/": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer/": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer/layers": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer/0": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/query": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/applyEdits": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/applyEdits": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/addFeatures": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/updateFeatures": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/deleteFeatures": "item",
    "PUT /esri-auth/layers/{layer_id}/attachments/{objectid}/{filename}": "item",
    "GET /esri-auth/layers/{layer_id}/attachments/{objectid}/{filename}": "item",
    "GET|POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/{objectid}/attachments": "item",
    "GET /esri-auth/rest/services/{layer_id}/FeatureServer/0/{objectid}/attachments/{attachment_id}": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/{objectid}/addAttachment": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/{objectid}/updateAttachment": "item",
    "POST /esri-auth/rest/services/{layer_id}/FeatureServer/0/{objectid}/deleteAttachments": "item",
    # routers/wmts.py
    "GET /wmts/1.0.0/WMTSCapabilities.xml": "item-or-public",
    "GET /wmts": "item-or-public",
    "GET /wmts/1.0.0/{raster_id}/default/GoogleMapsCompatible/{z}/{y}/{x}.png": "item-or-public",
    "GET /wmts-auth/1.0.0/WMTSCapabilities.xml": "item",
    "GET /wmts-auth": "item",
    "GET /wmts-auth/1.0.0/{raster_id}/default/GoogleMapsCompatible/{z}/{y}/{x}.png": "item",
    # routers/wcs.py
    "GET /wcs": "item-or-public",
    "GET /wcs-auth": "item",
    # routers/pats.py
    "POST /me/tokens": "sign-in",
    "GET /me/tokens": "sign-in",
    "DELETE /me/tokens/{token_id}": "sign-in",
    # routers/sql_sources.py
    "GET /sql-connections/dialects": "role:publisher",
    "GET /sql-connections/all": "role:administrator",
    "GET /sql-connections": "role:publisher",
    "POST /sql-connections": "role:publisher",
    "PUT /sql-connections/{cid}": "role:publisher",
    "DELETE /sql-connections/{cid}": "role:publisher",
    "POST /sql-connections/{cid}/test": "role:publisher",
    "GET /sql-connections/{cid}/catalog": "role:publisher",
    "GET /sql-connections/{cid}/catalog/{schema}/{table}": "role:publisher",
    "GET /sql-pulls/all": "role:administrator",
    "GET /sql-pulls": "role:publisher",
    "POST /sql-pulls": "role:publisher",
    "GET /sql-pulls/{pid}": "role:publisher",
    "DELETE /sql-pulls/{pid}": "role:publisher",
    "PUT /sql-pulls/{pid}/schedule": "role:publisher",
    "POST /sql-pulls/{pid}/run": "role:publisher",
    "GET /sql-pull-runs/{rid}": "role:publisher",
    "POST /sql-pull-runs/{rid}/cancel": "role:publisher",
    # routers/web_sources.py
    "GET /admin/web-sources/settings": "role:administrator",
    "PUT /admin/web-sources/settings": "role:administrator",
    "GET /admin/web-source-hosts": "role:administrator",
    "POST /admin/web-source-hosts": "role:administrator",
    "DELETE /admin/web-source-hosts/{host_id}": "role:administrator",
    "GET /admin/web-sources": "role:administrator",
    "POST /web-sources/check": "role:publisher",
    "GET /web-sources": "role:publisher",
    "POST /web-sources": "role:publisher",
    "GET /web-sources/{source_id}": "role:publisher",  # the caller's own; another person's is not found
    "DELETE /web-sources/{source_id}": "role:publisher",  # the owner, or an administrator
    "PUT /web-sources/{source_id}/schedule": "role:publisher",
    "POST /web-sources/{source_id}/run": "role:publisher",
    "GET /web-source-runs/{run_id}": "role:publisher",
    "POST /web-source-runs/{run_id}/cancel": "role:publisher",
    # routers/health.py
    "GET /health": "open",
}

# The routes anyone may call, and why each is meant to be. A route listed as "open" above must be
# here, and nothing else may be: opening a route to everyone takes a line in both places.
OPEN_BY_DESIGN: dict[str, str] = {
    "GET /export-download/{ticket}": "the one-use link to an export's archive. A browser cannot send the "
                                     "portal's sign-in with an ordinary download, so a signed-in administrator "
                                     "is handed a random link that works once, for a minute; anything else "
                                     "gets 404",
    "GET /health": "liveness for the container's own health check; answers ok or 503 and nothing else",
    "GET /public/config": "what the sign-in page needs before anyone has signed in: whether the "
                          "organization offers a public face, and its home text",
    "GET /basemap": "whether a basemap is installed and the organization's map defaults; a signed-out "
                    "viewer of a public map draws a basemap too",
    "GET /basemap/archive": "the one basemap file, the same for every viewer",
    "GET /open-data/dcat": "the catalog feed for harvesters; lists only datasets that are both "
                           "published as open data and shared with the public",
    "GET /ogc": "the protocol's fixed landing document",
    "GET /ogc/api": "the fixed description of this door's own routes, which the landing document names",
    "GET /ogc/conformance": "the protocol's fixed conformance document",
    "GET|POST /esri/rest/info": "the protocol's fixed server-information document",
    "GET|POST /esri-auth/rest/info": "the same document on the sign-in path: a desktop client reads it "
                                     "before it knows how to sign in, so it cannot be challenged",
}

# Routes that take an optional sign-in as a dependency and then refuse, in the handler, a caller who
# is not signed in. They are listed with a word that needs a sign-in; the test checks the handler
# really makes that refusal. (The `...-auth` paths do this through their shared guard and need no
# line here.)
SIGN_IN_CHECKED_IN_HANDLER: frozenset[str] = frozenset({
    "GET /field-projects/{project_id}/archive",  # answers 401 with a Basic challenge, which is how a desktop client is asked for its access token
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/applyEdits",
    "POST /esri/rest/services/{layer_id}/FeatureServer/applyEdits",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/addFeatures",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/updateFeatures",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/deleteFeatures",
    "PUT /esri/layers/{layer_id}/attachments/{objectid}/{filename}",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/addAttachment",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/updateAttachment",
    "POST /esri/rest/services/{layer_id}/FeatureServer/0/{objectid}/deleteAttachments",
})

# Routes that require a role by checking it in the handler instead of through the role dependency.
ROLE_CHECKED_IN_HANDLER: frozenset[str] = frozenset({
    "POST /custom-fields/preview-import",
    "POST /external-refs",
})

# Routes listed by a role or as "sign-in" whose answer depends on whose thing the id names: another
# person who may use the route is refused, or told there is no such thing. The word above does not say
# that, and a call with a made-up id does not show it, since everyone is told "not found" about that. So
# the test checks that the handler asks, and each needs a negative test that calls it on a real one as
# somebody else.
ASKS_WHOSE_IT_IS: frozenset[str] = frozenset({
    "PUT /sql-connections/{cid}",
    "DELETE /sql-connections/{cid}",  # its owner, or an administrator
    "POST /sql-connections/{cid}/test",
    "GET /sql-connections/{cid}/catalog",
    "GET /sql-connections/{cid}/catalog/{schema}/{table}",
    "GET /sql-pulls/{pid}",
    "DELETE /sql-pulls/{pid}",  # its owner, or an administrator
    "PUT /sql-pulls/{pid}/schedule",
    "POST /sql-pulls/{pid}/run",
    "GET /sql-pull-runs/{rid}",
    "POST /sql-pull-runs/{rid}/cancel",  # its owner, or an administrator
    "GET /web-sources/{source_id}",
    "DELETE /web-sources/{source_id}",  # its owner, or an administrator
    "PUT /web-sources/{source_id}/schedule",
    "POST /web-sources/{source_id}/run",
    "GET /web-source-runs/{run_id}",
    "POST /web-source-runs/{run_id}/cancel",
    "POST /web-maps/{map_id}/field-project",  # a map the caller may view
    "DELETE /me/tokens/{token_id}",
})

# Routes of the same kind that answer everyone the word admits alike, and why that is right.
SAME_FOR_EVERYONE: dict[str, str] = {
    "GET /custom-domains/{domain_id}": "a pick-list is readable by every account",
    "GET /custom-domains/{domain_id}/usage": "a pick-list is readable by every account; the answer names only "
                                             "the layers the caller can view",
    "DELETE /me/favorites/{item_type}/{item_id}": "takes away the caller's own star and touches nothing else",
}
