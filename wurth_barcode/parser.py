"""Würth Elektronik label barcodes (no Django: unit tested on its own).

The labels carry ANSI MH10.8.2 data identifiers:

- DataMatrix, ISO/IEC 15434 format 06:
  '[)>␞06␝1P60900213421␝Q10␝1T298010012537000␝16D20250908␞␄'
- one Code 128 barcode per field: '1P60900213421', 'Q10', '1T298010012537000'

1P is the Würth order code, which is also the manufacturer part number (printed with
spaces: '609 002 134 21'). The label names no supplier, so it is recognised by its
content: a numeric 1P and none of the fields which distributors add to their own
labels (DigiKey 'P' / '30P', Mouser and DigiKey '11K' packing list).
"""

import re

HEADER = '[)>\x1e06\x1d'
TRAILER = '\x1e\x04'
GROUP_SEPARATOR = '\x1d'

# Some scanners and apps send the Unicode "control pictures" instead of the control characters
CONTROL_PICTURES = {'␞': '\x1e', '␝': '\x1d', '␄': '\x04'}

# Data identifiers, longest first: '16D' must not be read as '1' + '6D'
IDENTIFIERS = ('16D', '30P', '11K', '1P', '1T', '1K', '4L', '9D', '10D', 'P', 'Q', 'K', '1V')

# Fields of distributor labels: a label with one of them is not a Würth label
DISTRIBUTOR_IDENTIFIERS = {'P', '30P', '11K'}

# Würth Elektronik order codes are numbers (744031100, 60900213421, 94518200)
ORDER_CODE = re.compile(r'^\d{6,14}$')
SINGLE_PART_NUMBER = re.compile(r'^1P(\d{6,14})$')


def normalize(data: str) -> str:
    """Raw scanner text, with the control pictures replaced by the control characters."""
    text = str(data or '').strip()

    for picture, char in CONTROL_PICTURES.items():
        text = text.replace(picture, char)

    return text


def compact_code(code: str) -> str:
    """'609 002 134 21' -> '60900213421'."""
    return re.sub(r'\s+', '', str(code or ''))


def split_fields(data: str) -> dict[str, str]:
    """Data identifier -> value of an ISO/IEC 15434 format 06 barcode ({} if it is not one)."""
    text = normalize(data)

    if not text.startswith(HEADER):
        return {}

    text = text[len(HEADER):].removesuffix(TRAILER).rstrip('\x1e\x04')
    fields = {}

    for field in text.split(GROUP_SEPARATOR):
        for identifier in IDENTIFIERS:
            if field.startswith(identifier):
                fields.setdefault(identifier, field[len(identifier):].strip())
                break

    return fields


def parse(data: str) -> dict[str, str] | None:
    """The fields of a Würth Elektronik label, or None if the barcode is not one.

    Returns the data identifiers found ('1P', 'Q', '1T', '16D', and 'K' / '1K' / '4L'
    when present), with '1P' without spaces.
    """
    text = normalize(data)

    # A single Code 128 barcode of the label: only the part number identifies the product
    if match := SINGLE_PART_NUMBER.match(compact_code(text)):
        return {'1P': match.group(1)}

    fields = split_fields(text)

    if not fields or DISTRIBUTOR_IDENTIFIERS & fields.keys():
        return None

    code = compact_code(fields.get('1P', ''))

    if not ORDER_CODE.match(code):
        return None

    fields['1P'] = code
    return fields


def production_date(value: str) -> str:
    """'20250908' -> '2025-09-08' ('' if the value is not a date)."""
    value = str(value or '').strip()

    if re.match(r'^\d{8}$', value):
        return f'{value[:4]}-{value[4:6]}-{value[6:]}'

    return ''
