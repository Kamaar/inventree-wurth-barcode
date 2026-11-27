"""Parser of the Würth Elektronik label barcodes (no InvenTree needed)."""

import json
import pathlib

import pytest

from wurth_barcode import parser

SAMPLES = json.loads(
    (pathlib.Path(__file__).resolve().parent.parent / 'docs' / 'samples' / 'barcodes.json').read_text(encoding='utf-8')
)


def test_label_datamatrix_samples():
    assert parser.parse(SAMPLES['IMG20261127082800']['datamatrix']) == {
        '1P': '60900213421',
        'Q': '10',
        '1T': '298010012537000',
        '16D': '20250908',
    }
    assert parser.parse(SAMPLES['IMG20261127083011']['datamatrix']) == {
        '1P': '94518200',
        'Q': '20',
        '1T': '300010032430000',
        '16D': '20240724',
    }


def test_control_pictures_are_accepted():
    # Some apps show / send the Unicode control pictures instead of the control characters
    data = '[)>␞06␝1P94518200␝Q20␝1T300010032430000␝16D20240724␞␄'
    assert parser.parse(data)['1P'] == '94518200'


def test_without_trailer():
    assert parser.parse('[)>\x1e06\x1d1P94518200\x1dQ20')['Q'] == '20'


@pytest.mark.parametrize('data', ['1P94518200', '1P609 002 134 21', ' 1P60900213421 '])
def test_single_part_number_barcode(data):
    assert parser.parse(data) == {'1P': parser.compact_code(data.strip()[2:])}


@pytest.mark.parametrize(
    'data',
    [
        '',
        'Q20',
        '1T300010032430000',
        '1PSN74HC00N',
        # DigiKey: customer part 'P', DigiKey number '30P'
        '[)>\x1e06\x1dP296-1234-ND\x1d1P60900213421\x1d30P732-5315-ND\x1dQ10\x1e\x04',
        # Mouser: packing list '11K'
        '[)>\x1e06\x1dK123\x1d14K001\x1d1P60900213421\x1dQ10\x1d11K0123456\x1e\x04',
        # Not a numeric order code
        '[)>\x1e06\x1d1PGRM155R71H104KE14D\x1dQ10000\x1e\x04',
        # Another barcode format
        '{"part": 12}',
    ],
)
def test_not_a_wurth_label(data):
    assert parser.parse(data) is None


def test_identifiers_are_not_confused():
    fields = parser.split_fields('[)>\x1e06\x1d16D20240724\x1d1T123\x1d1P94518200\x1dQ5\x1e\x04')
    assert fields == {'16D': '20240724', '1T': '123', '1P': '94518200', 'Q': '5'}


def test_order_and_country_fields():
    fields = parser.parse('[)>\x1e06\x1dK4500012345\x1d1K987654\x1d1P94518200\x1dQ20\x1d4LDE\x1e\x04')
    assert fields['K'] == '4500012345' and fields['1K'] == '987654' and fields['4L'] == 'DE'


@pytest.mark.parametrize(('value', 'expected'), [('20250908', '2025-09-08'), ('2025', ''), ('', '')])
def test_production_date(value, expected):
    assert parser.production_date(value) == expected
