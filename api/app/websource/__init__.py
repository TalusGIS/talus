"""Scheduled web sources: a layer kept up to date from a public web address.

A publisher gives the address of an ArcGIS feature layer or a GeoJSON document; the server fetches it
on a schedule and brings the layer up to date. Every fetch goes through `app.netfetch`, which judges
the address first. This package supplies what that module cannot know: whether the feature is switched
on, which hosts inside the organization's network an administrator has approved, and which names and
addresses belong to this deployment.
"""
