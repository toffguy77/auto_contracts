"""auto_contracts — read a vehicle sale contract and fill WA DoT form MR9B.

The MR9B (Vehicle Transfer - Vehicle Dealers) is a fillable AcroForm PDF. This
package extracts structured data from a sale contract and sets the form's fields,
emitting the filled PDF plus a report of what was filled / skipped / uncertain.

See :mod:`autocontracts.pipeline` for the entry point and the README for the
design overview.
"""

__version__ = "0.1.0"
