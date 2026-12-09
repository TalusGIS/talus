"""Making a layer from an XLSForm (forms-and-tasks ft6).

An XLSForm is a spreadsheet that describes a form: one row per question on a `survey` sheet, the answers a question
offers on a `choices` sheet, and a few settings. `reader` reads the cell values out of the `.xlsx` file and nothing
else; `expr` reads a form's expressions into a small tree, once; `convert` turns the rows into what a publisher would
otherwise set up by hand (fields, pick lists, the form document, calculations, a table for each repeat) and a report of
every row it could not convert. Nothing the importer reads is evaluated, fetched or stored as an expression.
"""
