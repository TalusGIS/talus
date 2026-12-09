"""The export of everything: one archive of every layer, table and attachment, in files that open
without Talus.

`names`        turns a title or a file name a person typed into a name that is safe inside an archive
`gpkg_writer`  writes one layer or table into a GeoPackage file on disk, a batch of rows at a time
`layer_export` reads one layer from the database inside a single snapshot and hands it to the writer
"""
