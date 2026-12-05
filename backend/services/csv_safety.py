"""Keep spreadsheet programs from reading exported text as a formula.

A cell that starts with one of these characters is evaluated by Excel, LibreOffice and
Google Sheets. A leading apostrophe makes it plain text. Only strings are changed, so
negative numbers in numeric columns stay numbers.
"""

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def escape_csv_cell(value):
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def escape_csv_row(row):
    """Escape every cell of a list row or a DictWriter row."""
    if isinstance(row, dict):
        return {key: escape_csv_cell(value) for key, value in row.items()}
    return [escape_csv_cell(value) for value in row]


def unescape_csv_cell(value):
    """Undo escape_csv_cell, so an exported file imports with its original values."""
    if isinstance(value, str) and value.startswith("'") and value[1:].startswith(FORMULA_PREFIXES):
        return value[1:]
    return value
